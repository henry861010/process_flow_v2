from __future__ import annotations

import asyncio
import base64
import copy
import logging
from dataclasses import dataclass, field
from typing import Any, Mapping

from process_flow_geometry_generators import GeometryGeneratorRegistry
from process_flow_kernel import (
    ExecuteOptions,
    ExecutionPlan,
    FlowCompiler,
    GeometryKernel,
    GeometryArtifact,
    InMemoryGeometryCatalog,
    qualify_provenance,
    validate_flow_graph,
    validate_process_step_template as validate_step_contract,
)
from process_flow_kernel.application.flow_validation import upstream_step_ref_ids
from process_flow_kernel.application.step_cache import StepExecutionCache
from process_flow_kernel.domain.geometry import PolygonSnapshot

from .geometry_preview_exporter import export_geometry
from .geometry_resolver import StoreGeometryCatalog
from .flow_parameters import normalize_flow_parameter_values
from .identifiers import generated_flow_id
from .models import (
    GeometryPreviewRequest,
    ProcessFlowCreate,
    ProcessFlowUpdate,
    ProcessStepTemplate,
)
from .repository import NotFoundError, ResourceConflictError, SQLiteStore
from .step_template_transfer import locked_process_step_template as _locked_process_step_template


JsonObject = dict[str, Any]
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PreviewRequestContext:
    """Fully resolved, immutable input used to address and build a preview session."""

    definition: JsonObject
    step_templates: tuple[JsonObject, ...]
    configuration: JsonObject
    target: JsonObject
    source_label: str | None
    referenced_catalog_geometries: JsonObject


@dataclass(frozen=True, slots=True)
class PreviewFlowScope:
    """A target's structural upstream flow, separate from the full draft."""

    definition: JsonObject
    configuration: JsonObject
    step_templates: tuple[JsonObject, ...]


@dataclass(frozen=True, slots=True)
class PreparedPreviewExecution:
    """A compiled step timeline or one resolved flow-input geometry."""

    context: PreviewRequestContext
    execution_plan: ExecutionPlan | None = None
    flow_input_geometry: JsonObject | None = None
    flow_input_label: str | None = None
    flow_input_artifact: GeometryArtifact | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class PreviewSnapshotGeometry:
    source_kind: str
    step_ref_id: str | None
    label: str
    order: int
    target: JsonObject
    geometry_structure: JsonObject
    execution_warnings: tuple[JsonObject, ...] = ()
    provenance: Mapping[str, Any] = field(default_factory=dict)
    polygons: Mapping[str, PolygonSnapshot] | None = field(default=None, repr=False, compare=False)
    cursor_z: float | None = field(default=None, repr=False, compare=False)


def bootstrap_payload(store: SQLiteStore, *, actor: str | None = None) -> JsonObject:
    return {
        "processStepTemplates": store.list_process_step_templates(),
        "processFlows": store.list_process_flows(actor=actor),
        "geometries": store.list_geometries(),
    }


def require_item(item: JsonObject | None, id_: str) -> JsonObject:
    if item is None:
        raise NotFoundError(id_)
    return item


def require_enabled_template(template: JsonObject, *, kind: str, action: str) -> None:
    if template.get("status", "enabled") == "disabled":
        raise ResourceConflictError(
            f"{kind} template {template['id']} is disabled; cannot {action}"
        )


def validate_process_step_template(template: JsonObject) -> None:
    validate_step_contract(template)


def update_process_step_template(
    store: SQLiteStore,
    template_id: str,
    body: ProcessStepTemplate,
) -> JsonObject:
    payload = body.payload()
    if payload["id"] != template_id:
        raise ValueError("ProcessStepTemplate.id must match the route id")

    current = require_item(store.get_process_step_template(template_id), template_id)
    normalized_current = ProcessStepTemplate.model_validate(current).payload()
    if _locked_process_step_template(normalized_current) != _locked_process_step_template(payload):
        raise ResourceConflictError(
            "Only status, owner, category, program, inputPorts order, and parameter defaultValue fields can be updated"
        )

    validate_process_step_template(payload)
    updated = copy.deepcopy(current)
    if "status" in body.model_fields_set:
        updated["status"] = payload["status"]
    for field in ("owner", "category", "program"):
        updated[field] = payload[field]
    input_ports_by_id = {port["portId"]: port for port in updated["inputPorts"]}
    updated["inputPorts"] = [input_ports_by_id[port["portId"]] for port in payload["inputPorts"]]
    _apply_parameter_defaults(
        updated.get("parameterDefinitions", []),
        payload.get("parameterDefinitions", []),
    )
    return store.update_process_step_template(updated)


def _apply_parameter_defaults(target_definitions: Any, source_definitions: Any) -> None:
    if not isinstance(target_definitions, list) or not isinstance(source_definitions, list):
        return
    source_by_id = {
        definition.get("id"): definition
        for definition in source_definitions
        if isinstance(definition, Mapping)
    }
    for target in target_definitions:
        if not isinstance(target, dict):
            continue
        source = source_by_id.get(target.get("id"))
        if not isinstance(source, Mapping):
            continue
        if "defaultValue" in source:
            target["defaultValue"] = copy.deepcopy(source["defaultValue"])
        else:
            target.pop("defaultValue", None)
        target_repeat = target.get("repeatDefinition")
        source_repeat = source.get("repeatDefinition")
        if isinstance(target_repeat, Mapping) and isinstance(source_repeat, Mapping):
            _apply_parameter_defaults(
                target_repeat.get("itemParameterDefinitions", []),
                source_repeat.get("itemParameterDefinitions", []),
            )


def load_step_templates_for_definition(store: SQLiteStore, definition: JsonObject) -> list[JsonObject]:
    return [require_item(store.get_process_step_template(id_), id_)
            for id_ in dict.fromkeys(ref["processStepTemplateId"] for ref in definition["stepRefs"])]


def prepare_flow(store: SQLiteStore, body: ProcessFlowCreate, generators: GeometryGeneratorRegistry,
                 *, current: JsonObject | None = None) -> JsonObject:
    payload = body.payload()
    definition, configuration = payload["definition"], payload["configuration"]
    steps = load_step_templates_for_definition(store, definition)
    payload = normalize_flow_parameter_values(payload, steps)
    configuration = payload["configuration"]
    steps_by_id = {step["id"]: step for step in steps}
    existing_refs = {(ref["stepRefId"], ref["processStepTemplateId"])
                     for ref in (current or {}).get("definition", {}).get("stepRefs", [])}
    for ref in definition["stepRefs"]:
        if (ref["stepRefId"], ref["processStepTemplateId"]) not in existing_refs:
            require_enabled_template(steps_by_id[ref["processStepTemplateId"]], kind="Process step",
                                     action="add a new step reference")
    _compiler(store, generators).validate_authoring(definition, configuration, steps)
    # Resource identity checks never generate geometry or execute recipes at save time.
    for binding in configuration["inputBindings"].values():
        if binding["kind"] == "catalog":
            require_item(store.get_geometry(binding["geometryId"]), binding["geometryId"])
        else:
            try:
                generators.definition(binding["generatorId"], binding["generatorVersion"])
            except KeyError:
                raise ValueError(f"Unknown geometry generator {binding['generatorId']} v{binding['generatorVersion']}") from None
    payload.update(id=current["id"] if current else generated_flow_id(),
                   revision=current["revision"] + 1 if current else 1)
    if current is not None:
        if "family" not in body.model_fields_set and "family" in current:
            payload["family"] = current["family"]
        payload.pop("origin", None)
        if "origin" in current:
            payload["origin"] = copy.deepcopy(current["origin"])
    return payload


def create_flow(store: SQLiteStore, body: ProcessFlowCreate, generators: GeometryGeneratorRegistry,
                owner: dict[str, str]) -> JsonObject:
    flow = prepare_flow(store, body, generators)
    return store.insert_process_flow({**flow, **owner}, actor=owner.get("ownerUserId"), recipe_data_edits=body.recipeDataEdits)


def update_flow(store: SQLiteStore, flow_id: str, body: ProcessFlowUpdate,
                generators: GeometryGeneratorRegistry, actor: str | None = None) -> JsonObject:
    current = store._required_flow(flow_id, body.revision)
    return store.update_process_flow(prepare_flow(store, body, generators, current=current), body.revision, actor=actor,
                                     recipe_data_edits=body.recipeDataEdits)


def execute_flow(store: SQLiteStore, flow_id: str, generators: GeometryGeneratorRegistry) -> JsonObject:
    flow = require_item(store.get_process_flow(flow_id), flow_id)
    steps = load_step_templates_for_definition(store, flow["definition"])
    plan = _compiler(store, generators).compile(flow["definition"], flow["configuration"], steps)
    result = GeometryKernel().execute(plan)
    return {"geometryStructure": result.geometry(), "stepOutputs": result.step_outputs(),
            "terminalStepRefIds": result.terminal_step_ref_ids(),
            "executionWarnings": result.execution_warnings()}


def resolve_preview_request(
    store: SQLiteStore,
    body: GeometryPreviewRequest,
) -> PreviewRequestContext:
    """Resolve database-backed inputs without compiling or executing the flow."""

    flow = body.flow.payload() if body.flow is not None else require_item(store.get_process_flow(body.flowId), body.flowId)
    definition = flow["definition"]
    # A draft can contain unfinished downstream references. Only the requested
    # target's upstream scope requires every referenced template to exist.
    step_templates = tuple(
        template
        for template_id in dict.fromkeys(
            ref["processStepTemplateId"] for ref in definition["stepRefs"]
        )
        if (template := store.get_process_step_template(template_id)) is not None
    )
    configuration = normalize_flow_parameter_values(flow, step_templates)["configuration"]
    target = body.target.payload()
    referenced_catalog_geometries: JsonObject = {}
    for binding in configuration.get("inputBindings", {}).values():
        if binding.get("kind") != "catalog":
            continue
        geometry_id = binding.get("geometryId")
        if not isinstance(geometry_id, str) or geometry_id in referenced_catalog_geometries:
            continue
        geometry = store.get_geometry(geometry_id)
        referenced_catalog_geometries[geometry_id] = geometry or {"missingGeometryId": geometry_id}

    return PreviewRequestContext(
        definition=definition,
        step_templates=step_templates,
        configuration=configuration,
        target=target,
        source_label=body.sourceLabel,
        referenced_catalog_geometries=referenced_catalog_geometries,
    )


def preview_request_identity(context: PreviewRequestContext) -> JsonObject:
    """Return all semantic inputs that can affect a preview session."""

    return {
        "contractVersion": 3,
        "target": context.target,
        "sourceLabel": context.source_label,
        "definition": context.definition,
        "stepTemplates": list(context.step_templates),
        "configuration": context.configuration,
        "catalogGeometries": context.referenced_catalog_geometries,
    }


def project_preview_flow(
    context: PreviewRequestContext,
    target: JsonObject | None = None,
) -> PreviewFlowScope:
    """Select upstream topology without requiring the rest of the draft to work.

    This deliberately preserves structural auxiliary inputs, including the die
    input of a zero-placement PnP. The compiler still owns conditional execution
    dependencies and validates all topology inside the selected scope.
    """

    target = context.target if target is None else target
    definition = context.definition
    if target["type"] == "flowInput":
        flow_input_id = target["flowInputId"]
        inputs = [item for item in definition.get("flowInputs", [])
                  if item["flowInputId"] == flow_input_id]
        if len(inputs) != 1:
            raise ValueError(f"Flow input not found or duplicated: {flow_input_id}")
        refs, edges = [], []
    else:
        included = upstream_step_ref_ids(definition, target["stepRefId"])
        refs = [ref for ref in definition.get("stepRefs", [])
                if ref["stepRefId"] in included]
        edges = [edge for edge in definition.get("flowEdges", [])
                 if edge["target"]["stepRefId"] in included]
        input_ids = {edge["source"]["flowInputId"] for edge in edges
                     if edge["source"]["kind"] == "flowInput"}
        inputs = [item for item in definition.get("flowInputs", [])
                  if item["flowInputId"] in input_ids]

    ref_ids = {ref["stepRefId"] for ref in refs}
    input_ids = {item["flowInputId"] for item in inputs}
    template_ids = {ref["processStepTemplateId"] for ref in refs}
    return PreviewFlowScope(
        definition={"flowInputs": inputs, "stepRefs": refs, "flowEdges": edges},
        configuration={
            "inputBindings": {
                key: binding
                for key, binding in context.configuration.get("inputBindings", {}).items()
                if key in input_ids
            },
            "stepConfigurations": {
                key: config
                for key, config in context.configuration.get("stepConfigurations", {}).items()
                if key in ref_ids
            },
        },
        step_templates=tuple(template for template in context.step_templates
                             if template["id"] in template_ids),
    )


def preview_compiler(
    context: PreviewRequestContext,
    generators: GeometryGeneratorRegistry,
) -> FlowCompiler:
    """Build a compiler from resources captured in the request identity."""

    catalog_geometries = [
        geometry
        for geometry in context.referenced_catalog_geometries.values()
        if isinstance(geometry, dict) and isinstance(geometry.get("id"), str)
    ]
    return FlowCompiler(InMemoryGeometryCatalog(catalog_geometries), generators)


def validate_preview_step(
    context: PreviewRequestContext,
    generators: GeometryGeneratorRegistry,
    step_ref_id: str,
    *,
    compiler: FlowCompiler | None = None,
) -> None:
    """Validate a complete prefix without compiling, generating, or executing.

    Resource availability is checked separately through lazy, memoized calls to
    resolve_preview_flow_input, so overlapping future prefixes do not repeatedly
    generate the same source geometry.
    """

    scope = project_preview_flow(context, {"type": "stepOutput", "stepRefId": step_ref_id})
    (compiler or preview_compiler(context, generators)).validate_configuration(
        scope.definition,
        scope.configuration,
        scope.step_templates,
        require_complete=True,
        included_step_ref_ids={step_ref_id},
        resolve_resources=False,
    )


def resolve_preview_flow_input(
    context: PreviewRequestContext,
    generators: GeometryGeneratorRegistry,
    flow_input_id: str,
    *,
    compiler: FlowCompiler | None = None,
    as_artifact: bool = False,
) -> JsonObject | GeometryArtifact:
    """Resolve one input and its constraints independently of downstream wiring."""

    scope = project_preview_flow(context, {"type": "flowInput", "flowInputId": flow_input_id})
    binding = scope.configuration["inputBindings"].get(flow_input_id)
    if binding is None:
        raise ValueError(f"Missing input binding: {flow_input_id}")
    artifact = (compiler or preview_compiler(context, generators)).resolve_geometry_binding(
        flow_input_id, scope.definition["flowInputs"][0], binding,
    )
    return artifact if as_artifact else artifact.geometry()


def prepare_preview_execution(
    context: PreviewRequestContext,
    generators: GeometryGeneratorRegistry,
) -> PreparedPreviewExecution:
    """Compile at most once against resources captured by the request context."""

    compiler = preview_compiler(context, generators)
    target = context.target
    if target["type"] == "flowInput":
        artifact = resolve_preview_flow_input(
            context, generators, target["flowInputId"], compiler=compiler, as_artifact=True,
        )
        flow_input = next(item for item in context.definition["flowInputs"]
                          if item["flowInputId"] == target["flowInputId"])
        binding = context.configuration["inputBindings"][target["flowInputId"]]
        label = (flow_input.get("inputLabel") or "").strip()
        if not label and binding["kind"] == "generator":
            label = generators.definition(binding["generatorId"], binding["generatorVersion"])["label"]
        return PreparedPreviewExecution(
            context=context,
            flow_input_geometry=artifact.geometry(),
            flow_input_label=label or flow_input.get("name") or target["flowInputId"],
            flow_input_artifact=artifact,
        )

    if target.get("outputPortId") != "result_geometry":
        raise ValueError(
            "Preview currently supports only the result_geometry step output port"
        )
    output_step_ref_id = target["stepRefId"]
    scope = project_preview_flow(context)
    plan = compiler.compile(
        scope.definition,
        scope.configuration,
        scope.step_templates,
        output_step_ref_id=output_step_ref_id,
    )
    return PreparedPreviewExecution(context=context, execution_plan=plan)


async def materialize_preview_snapshots(
    prepared: PreparedPreviewExecution,
    *, step_cache: StepExecutionCache | None = None,
    cache_generation: int | None = None,
) -> tuple[PreviewSnapshotGeometry, ...]:
    """Execute one plan once and expose every ordered upstream step output."""

    context = prepared.context
    target = context.target
    if target["type"] == "flowInput":
        geometry_structure = prepared.flow_input_geometry
        if geometry_structure is None:
            raise RuntimeError("Resolved flow-input preview is missing geometry")
        artifact = prepared.flow_input_artifact or GeometryArtifact.from_structure(geometry_structure)
        geometry_structure = artifact.geometry()
        flow_input_id = target["flowInputId"]
        flow_input = next(
            (
                candidate
                for candidate in context.definition.get("flowInputs", [])
                if candidate.get("flowInputId") == flow_input_id
            ),
            None,
        )
        label = (context.source_label or prepared.flow_input_label
                 or ((flow_input or {}).get("inputLabel") or "").strip()
                 or (flow_input or {}).get("name") or flow_input_id)
        return (
            PreviewSnapshotGeometry(
                source_kind="flowInput",
                step_ref_id=None,
                label=label,
                order=0,
                target=target,
                geometry_structure=geometry_structure,
                polygons=artifact.polygons,
                cursor_z=None if artifact.runtime_snapshot is None else artifact.runtime_snapshot.cursor_z,
                provenance=qualify_provenance(
                    geometry_structure, kind="flowInput", owner_id=flow_input_id,
                ),
            ),
        )

    plan = prepared.execution_plan
    if plan is None:
        raise RuntimeError("Step-output preview is missing its execution plan")
    output_step_ref_id = target["stepRefId"]
    if step_cache is not None and cache_generation is None:
        cache_generation = step_cache.generation
    result = await asyncio.to_thread(
        _execute_preview_plan,
        plan,
        output_step_ref_id,
        step_cache,
        cache_generation,
    )
    snapshots = []
    for order, planned_step in enumerate(plan.steps):
        artifact = result.step_artifact(planned_step.step_ref_id)
        if artifact is None:
            raise RuntimeError(
                f"Preview execution did not return output for step {planned_step.step_ref_id}"
            )
        label = planned_step.step_label
        if planned_step.step_ref_id == output_step_ref_id and context.source_label:
            label = context.source_label
        snapshots.append(
            PreviewSnapshotGeometry(
                source_kind="stepOutput",
                step_ref_id=planned_step.step_ref_id,
                label=label or planned_step.step_ref_id,
                order=order,
                target={
                    "type": "stepOutput",
                    "stepRefId": planned_step.step_ref_id,
                    "outputPortId": planned_step.output_port_id,
                },
                geometry_structure=artifact.geometry(),
                execution_warnings=tuple(result.step_execution_warnings(planned_step.step_ref_id)),
                provenance=artifact.provenance,
                # Retain only shared polygon data alongside the response JSON.
                # The execution cache owns the complete runtime artifact.
                polygons=artifact.polygons,
                cursor_z=None if artifact.runtime_snapshot is None else artifact.runtime_snapshot.cursor_z,
            )
        )
    if not snapshots or snapshots[-1].step_ref_id != output_step_ref_id:
        raise RuntimeError(f"Preview execution did not reach target step {output_step_ref_id}")
    return tuple(snapshots)


async def preview_geometry(
    store: SQLiteStore,
    body: GeometryPreviewRequest,
    generators: GeometryGeneratorRegistry,
) -> JsonObject:
    context = resolve_preview_request(store, body)
    prepared = await asyncio.to_thread(prepare_preview_execution, context, generators)
    snapshots = await materialize_preview_snapshots(prepared)
    selected = snapshots[-1]
    geometry_structure = selected.geometry_structure

    glb_bytes = await export_geometry(geometry_structure, format="glb")
    geometry_entity_json = build_geometry_entity_download(
        geometry_structure=geometry_structure,
        target=selected.target,
        source_kind=selected.source_kind,
        output_step_ref_id=selected.step_ref_id,
        source_label=body.sourceLabel,
    )
    return {
        "geometryEntityJson": geometry_entity_json,
        "glbBase64": base64.b64encode(glb_bytes).decode("ascii"),
        "executionWarnings": copy.deepcopy(list(selected.execution_warnings)),
    }


def build_geometry_entity_download(
    *,
    geometry_structure: JsonObject,
    target: JsonObject,
    source_kind: str,
    output_step_ref_id: str | None,
    source_label: str | None,
) -> JsonObject:
    preview_id = (
        target.get("flowInputId")
        if target.get("type") == "flowInput"
        else f"step-output-{target.get('stepRefId')}"
    )
    label = source_label or output_step_ref_id or preview_id
    return {
        "id": None,
        "category": "preview.generated",
        "entityType": "preview",
        "name": f"Preview - {label}",
        "dim": "",
        "owner": None,
        "description": f"Generated geometry preview for {preview_id}; source kind {source_kind}.",
        "structureFormat": "standard",
        "structure": geometry_structure,
    }


def _compiler(store: SQLiteStore, generators: GeometryGeneratorRegistry) -> FlowCompiler:
    return FlowCompiler(StoreGeometryCatalog(store), generators)


def _execute_preview_plan(plan: ExecutionPlan, output_step_ref_id: str,
                          step_cache: StepExecutionCache | None = None,
                          cache_generation: int | None = None):
    result = GeometryKernel(step_cache=step_cache).execute(
        plan,
        ExecuteOptions(output_step_ref_id=output_step_ref_id),
        cache_generation=cache_generation,
    )
    logger.info("Preview kernel execution: %s", result.execution_statistics())
    return result
