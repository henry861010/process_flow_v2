from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_serializer, model_validator
from process_flow_geometry_generators import GeometryGeneratorDefinition


JsonObject = dict[str, Any]
TemplateStatus = Literal["enabled", "disabled"]
FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
PositiveFiniteFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonBlankString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SectionPoint = tuple[FiniteFloat, FiniteFloat]
SectionLoop = Annotated[list[SectionPoint], Field(min_length=4)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def payload(self) -> JsonObject:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


ValueType = Literal[
    "string",
    "integer",
    "float",
    "boolean",
    "materialRef",
    "placements",
    "fieldGroupArray",
    "string[]",
    "integer[]",
    "float[]",
    "materialRef[]",
]
ControlType = Literal[
    "text",
    "number",
    "checkbox",
    "select",
    "repeater",
    "placementList",
]


class StaticOption(StrictModel):
    value: str | int | float
    name: str
    description: str | None = None


class OptionSource(StrictModel):
    type: Literal["static"] = "static"
    options: list[StaticOption]


class ValidationRule(StrictModel):
    regex: str | None = None
    minLength: int | None = None
    maxLength: int | None = None
    min: float | None = None
    max: float | None = None
    exclusiveMin: bool | None = None
    exclusiveMax: bool | None = None


class ParameterDefinition(StrictModel):
    id: str = Field(min_length=1)
    name: str
    description: str = ""
    valueType: ValueType
    controlType: ControlType | None = None
    selectionMode: Literal["single", "multiple"] | None = None
    required: bool = True
    unit: str | None = None
    optionSource: OptionSource | None = None
    validation: ValidationRule | None = None
    repeatDefinition: RepeatDefinition | None = None
    defaultValue: Any = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_default_value(cls, data):
        if isinstance(data, dict) and "defaultValue" in data and data["defaultValue"] is None:
            raise ValueError("defaultValue cannot be null; omit it when no default exists")
        return data


class RepeatDefinition(StrictModel):
    itemNameTemplate: str
    indexBase: int
    minItems: int | None = None
    maxItems: int | None = None
    itemParameterDefinitions: list[ParameterDefinition]


class GeometryInputPort(StrictModel):
    portId: str = Field(min_length=1)
    name: str
    description: str = ""
    dataType: Literal["geometry"] = "geometry"
    role: Literal["primary", "auxiliary"]
    required: bool = True


class GeometryOutputPort(StrictModel):
    portId: str = Field(min_length=1)
    name: str
    description: str = ""
    dataType: Literal["geometry"] = "geometry"


class DataFieldSpec(StrictModel):
    name: NonBlankString
    valueType: Literal["string", "integer", "float", "boolean"]
    reason: NonBlankString
    unit: str = ""
    min: FiniteFloat | None = None
    max: FiniteFloat | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if (self.min is not None or self.max is not None) and self.valueType not in ("integer", "float"):
            raise ValueError("Range is only supported for numeric data fields")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("Minimum must not exceed maximum")
        return self


class DataFieldDefinition(DataFieldSpec):
    id: NonBlankString
    status: Literal["proposed", "formal"]
    createdBy: NonBlankString
    createdAt: str
    updatedBy: NonBlankString
    updatedAt: str
    approvedBy: str | None = None
    approvedAt: str | None = None


class DataFieldWrite(DataFieldSpec):
    revision: int = Field(ge=1)
    actor: NonBlankString = "unknown"


class DataFieldAction(StrictModel):
    reviewToken: NonBlankString
    actor: NonBlankString


class RecipeDataWrite(StrictModel):
    revision: int = Field(ge=1)
    dataFieldsRevision: int = Field(ge=1)
    dataValues: dict[str, Any]


class RecipeDataEdit(StrictModel):
    stepRefId: NonBlankString
    recipeId: NonBlankString
    dataFieldsRevision: int = Field(ge=1)


class ProcessStepTemplate(StrictModel):
    schemaVersion: Literal[2] = 2
    status: TemplateStatus = "enabled"
    id: str = Field(min_length=1)
    version: str
    name: str
    category: str
    program: str
    description: str = ""
    owner: str
    inputPorts: list[GeometryInputPort]
    outputPorts: list[GeometryOutputPort]
    parameterDefinitions: list[ParameterDefinition]
    dataFieldDefinitions: list[DataFieldDefinition] = Field(default_factory=list)
    dataFieldsRevision: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def unique_data_fields(self):
        ids = [field.id for field in self.dataFieldDefinitions]
        names = [field.name.strip().casefold() for field in self.dataFieldDefinitions]
        if len(set(ids)) != len(ids) or len(set(names)) != len(names):
            raise ValueError("Duplicate data field ID or name")
        return self


class GeometryConstraints(StrictModel):
    entityTypes: list[str] | None = None
    categories: list[str] | None = None
    structureFormats: list[str] | None = None


class FlowInputDefinition(StrictModel):
    flowInputId: str = Field(min_length=1)
    name: str
    inputLabel: str | None = None
    description: str = ""
    dataType: Literal["geometry"] = "geometry"
    required: bool = True
    geometryConstraints: GeometryConstraints | None = None

    @field_validator("inputLabel")
    @classmethod
    def normalize_input_label(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value is not None else None


class FlowInputEdgeSource(StrictModel):
    kind: Literal["flowInput"]
    flowInputId: str = Field(min_length=1)


class StepOutputEdgeSource(StrictModel):
    kind: Literal["stepOutput"]
    stepRefId: str = Field(min_length=1)
    outputPortId: str = Field(min_length=1)


FlowEdgeSource = Annotated[
    FlowInputEdgeSource | StepOutputEdgeSource,
    Field(discriminator="kind"),
]


class FlowEdgeTarget(StrictModel):
    stepRefId: str = Field(min_length=1)
    inputPortId: str = Field(min_length=1)


class FlowEdge(StrictModel):
    edgeId: str = Field(min_length=1)
    source: FlowEdgeSource
    target: FlowEdgeTarget


class StepRef(StrictModel):
    stepRefId: NonBlankString
    stepLabel: str | None = None
    processStepTemplateId: NonBlankString


class FlowDefinition(StrictModel):
    flowInputs: list[FlowInputDefinition]
    stepRefs: list[StepRef]
    flowEdges: list[FlowEdge]


class CatalogGeometryBinding(StrictModel):
    kind: Literal["catalog"]
    geometryId: str = Field(min_length=1)


class GeneratorGeometryBinding(StrictModel):
    kind: Literal["generator"]
    generatorId: str = Field(min_length=1)
    generatorVersion: int = Field(ge=1)
    parameters: JsonObject


GeometryBinding = Annotated[
    CatalogGeometryBinding | GeneratorGeometryBinding,
    Field(discriminator="kind"),
]

class RecipeCandidate(StrictModel):
    """Raw recipe input; definition-aware normalization occurs at flow boundaries.

    Drafts share this model and must retain temporarily invalid input. Formal
    flows omit missing parameter keys instead of persisting null/empty strings.
    """

    recipeId: NonBlankString
    name: NonBlankString
    description: str = ""
    parameterValues: dict[str, Any] = Field(default_factory=dict)
    dataValues: dict[str, Any] = Field(default_factory=dict)


class StepConfiguration(StrictModel):
    recipeCandidates: list[RecipeCandidate] = Field(default_factory=list)
    selectedRecipeId: NonBlankString | None = None

    @model_serializer(mode="wrap")
    def serialize_selection(self, handler):
        payload = handler(self)
        # Null is an explicit choice, including in nested flow/draft payloads.
        payload["selectedRecipeId"] = self.selectedRecipeId
        return payload

    @model_validator(mode="after")
    def valid_selection(self):
        ids = [recipe.recipeId for recipe in self.recipeCandidates]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate recipeId within a step")
        if self.selectedRecipeId is not None and self.selectedRecipeId not in ids:
            raise ValueError("selectedRecipeId must reference a candidate in this step")
        return self


class GeometryGeneration(StrictModel):
    generatorId: str = Field(min_length=1)
    schemaVersion: int = Field(ge=1)
    parameters: JsonObject


class GeometryAdaptationContract(StrictModel):
    adapterId: str = Field(min_length=1)
    adapterVersion: int = Field(ge=1)
    parameters: JsonObject = Field(default_factory=dict)


class GeometryDocument(StrictModel):
    name: str
    entityType: str
    category: str | None = None
    dim: str
    vendor: str | None = Field(default=None, exclude_if=lambda value: value is None)
    type1: str | None = Field(default=None, exclude_if=lambda value: value is None)
    type2: str | None = Field(default=None, exclude_if=lambda value: value is None)
    owner: str | None = None
    description: str | None = None
    icon: str | None = None
    iconScale: float | None = None
    structureFormat: str = "standard"
    structure: JsonObject
    generation: GeometryGeneration | None = None
    adaptationContract: GeometryAdaptationContract | None = None


class FlowConfiguration(StrictModel):
    inputBindings: dict[str, GeometryBinding] = Field(default_factory=dict)
    stepConfigurations: dict[str, StepConfiguration] = Field(default_factory=dict)


class FlowOrigin(StrictModel):
    flowId: NonBlankString
    revision: int = Field(ge=1)


class FlowContent(StrictModel):
    definition: FlowDefinition
    configuration: FlowConfiguration

    @model_validator(mode="after")
    def finite_json(self):
        json.dumps(self.model_dump(mode="json"), allow_nan=False)
        return self


FamilyName = Annotated[str, AfterValidator(str.strip), AfterValidator(str.lower)]
OptionalFamily = Annotated[FamilyName | None, AfterValidator(lambda name: name or None)]


class FlowFamilyCreate(StrictModel):
    name: Annotated[FamilyName, Field(min_length=1)]


class FlowFamilyUpdate(StrictModel):
    revision: int = Field(ge=1)
    family: OptionalFamily


class ProcessFlowCreate(FlowContent):
    family: OptionalFamily = None
    schemaVersion: Literal[3] = 3
    name: NonBlankString
    version: NonBlankString
    owner: str | None = Field(default=None, exclude=True)  # Accepted from older clients.
    description: str = ""
    origin: FlowOrigin | None = None
    recipeDataEdits: list[RecipeDataEdit] = Field(default_factory=list, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def discard_read_only_fields(cls, value):
        # Existing clients can send a saved representation back as a write request.
        if cls in (ProcessFlowCreate, ProcessFlowUpdate) and isinstance(value, dict):
            return {k: v for k, v in value.items() if k not in ("ownerKind", "ownerUserId", "canDelete", "canEdit", "canManageMembers")}
        return value


class ProcessFlowUpdate(ProcessFlowCreate):
    revision: int = Field(ge=1)


class ProcessFlow(ProcessFlowUpdate):
    id: NonBlankString
    owner: NonBlankString
    ownerKind: Literal["user", "super_managers"] | None = None
    ownerUserId: Annotated[str, StringConstraints(pattern=r"^usr_[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def validate_ownership(self):
        if (self.ownerKind == "user") != (self.ownerUserId is not None):
            raise ValueError("Personal ownership requires exactly one application user ID")
        return self


class EditorMetadata(StrictModel):
    family: OptionalFamily = None
    name: str
    version: str
    owner: str
    description: str


class DraftPosition(StrictModel):
    x: FiniteFloat
    y: FiniteFloat


class DraftViewport(DraftPosition):
    zoom: PositiveFiniteFloat


class DraftInputNode(StrictModel):
    id: NonBlankString
    kind: Literal["flowInput"]
    position: DraftPosition
    definition: FlowInputDefinition


class DraftStepNode(StrictModel):
    id: NonBlankString
    kind: Literal["processStep"]
    position: DraftPosition
    stepRef: StepRef


class DraftEdge(StrictModel):
    id: NonBlankString
    source: NonBlankString
    target: NonBlankString
    sourceHandle: str | None = None
    targetHandle: str | None = None


class FlowDraftState(StrictModel):
    metadata: EditorMetadata
    configuration: FlowConfiguration
    nodes: list[Annotated[DraftInputNode | DraftStepNode, Field(discriminator="kind")]]
    edges: list[DraftEdge]
    viewport: DraftViewport
    editingRecipeIds: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def finite_json(self):
        json.dumps(self.model_dump(mode="json"), allow_nan=False)
        return self


class FlowDraftCreate(StrictModel):
    schemaVersion: Literal[2] = 2
    user: NonBlankString
    name: NonBlankString
    state: FlowDraftState
    origin: FlowOrigin | None = None
    recipeDataEdits: list[RecipeDataEdit] = Field(default_factory=list, exclude=True)


class FlowDraftUpdate(FlowDraftCreate):
    revision: int = Field(ge=1)


class FlowDraft(FlowDraftUpdate):
    id: NonBlankString
    createdAt: str
    updatedAt: str


class FlowDraftCommit(StrictModel):
    revision: int = Field(ge=1)
    flow: ProcessFlowCreate


class GeometryEntity(StrictModel):
    id: str | None = None
    category: str | None = None
    entityType: NonBlankString
    name: NonBlankString
    dim: str
    vendor: str | None = Field(default=None, exclude_if=lambda value: value is None)
    type1: str | None = Field(default=None, exclude_if=lambda value: value is None)
    type2: str | None = Field(default=None, exclude_if=lambda value: value is None)
    owner: str | None = None
    description: str | None = None
    icon: str | None = None
    iconScale: PositiveFiniteFloat | None = None
    structureFormat: str = "standard"
    structure: JsonObject
    generation: GeometryGeneration | None = None
    adaptationContract: GeometryAdaptationContract | None = None


PreviewPoint = tuple[FiniteFloat, FiniteFloat]


class EngineeringPreviewBounds(StrictModel):
    uMin: FiniteFloat
    uMax: FiniteFloat
    vMin: FiniteFloat
    vMax: FiniteFloat

    @model_validator(mode="after")
    def validate_area(self):
        if self.uMax < self.uMin or self.vMax < self.vMin:
            raise ValueError("Engineering preview bounds require non-negative spans")
        return self


class EngineeringPreviewEntity(StrictModel):
    id: str = Field(min_length=1)
    sourceId: str = Field(min_length=1)
    role: str = Field(min_length=1)
    semanticKey: str | None = None
    kind: Literal["rectangle", "polygon", "circle"]
    uMin: FiniteFloat | None = None
    uMax: FiniteFloat | None = None
    vMin: FiniteFloat | None = None
    vMax: FiniteFloat | None = None
    center: PreviewPoint | None = None
    radius: PositiveFiniteFloat | None = None
    loops: list[Annotated[list[PreviewPoint], Field(min_length=3)]] | None = None

    @model_validator(mode="after")
    def validate_shape(self):
        if self.kind == "rectangle":
            if None in (self.uMin, self.uMax, self.vMin, self.vMax):
                raise ValueError("Rectangle preview entity requires u/v bounds")
            if self.uMax < self.uMin or self.vMax < self.vMin:
                raise ValueError("Rectangle preview entity requires non-negative spans")
        elif self.kind == "circle":
            if self.center is None or self.radius is None:
                raise ValueError("Circle preview entity requires center and radius")
        elif not self.loops:
            raise ValueError("Polygon preview entity requires loops")
        return self


class EngineeringPreviewDimension(StrictModel):
    id: str = Field(min_length=1)
    axis: Literal["u", "v"]
    from_: PreviewPoint = Field(alias="from")
    to: PreviewPoint
    value: FiniteFloat
    label: str = Field(min_length=1)


class EngineeringPreviewView(StrictModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    projection: Literal["xy", "xz", "yz"]
    bounds: EngineeringPreviewBounds
    entities: list[EngineeringPreviewEntity]
    dimensions: list[EngineeringPreviewDimension]
    annotations: list[JsonObject] = Field(default_factory=list)


class EngineeringPreviewDocument(StrictModel):
    schemaVersion: Literal[1] = 1
    unit: str = Field(min_length=1)
    views: list[EngineeringPreviewView] = Field(min_length=1)


class GeometryGeneratorPreviewRequest(StrictModel):
    generatorVersion: int | None = Field(default=None, ge=1)
    parameters: JsonObject


class GeometryGeneratorPreviewResponse(StrictModel):
    generatorId: str = Field(min_length=1)
    generatorVersion: int = Field(ge=1)
    valid: bool
    errors: JsonObject
    normalizedParameters: JsonObject
    computedParameters: JsonObject
    engineeringPreview: EngineeringPreviewDocument | None = None
    geometryHash: str | None = None
    previewToken: str | None = None
    geometryEntityJson: GeometryEntity | None = None


class GeometryMaterializationRequest(StrictModel):
    previewToken: str = Field(min_length=1)


class GeometryMaterializationResponse(StrictModel):
    geometryHash: str = Field(min_length=1)
    geometryEntityJson: GeometryEntity


class FlowInputPreviewTarget(StrictModel):
    type: Literal["flowInput"]
    flowInputId: str = Field(min_length=1)


class StepOutputPreviewTarget(StrictModel):
    type: Literal["stepOutput"]
    stepRefId: str = Field(min_length=1)
    outputPortId: str = Field(default="result_geometry", min_length=1)


GeometryPreviewTarget = Annotated[
    FlowInputPreviewTarget | StepOutputPreviewTarget,
    Field(discriminator="type"),
]


class AnalyticsContext(StrictModel):
    sourceKind: Literal["flow", "inline_draft", "geometry"] | None = None
    flowId: str | None = Field(default=None, min_length=1, max_length=256)
    flowRevision: int | None = Field(default=None, ge=1)


class GeometryPreviewRequest(StrictModel):
    sourceFlowId: NonBlankString | None = None
    sourceDraftId: NonBlankString | None = None
    target: GeometryPreviewTarget
    sourceLabel: str | None = None
    flow: FlowContent | None = None
    flowId: NonBlankString | None = None
    analyticsContext: AnalyticsContext | None = None

    @model_validator(mode="after")
    def exactly_one_flow_source(self):
        if self.sourceDraftId and (self.flowId or self.sourceFlowId):
            raise ValueError("Specify one preview source")
        if self.sourceFlowId and self.flowId and self.sourceFlowId != self.flowId:
            raise ValueError("Conflicting preview sources")
        if (self.flow is None) == (self.flowId is None):
            raise ValueError("Provide exactly one of flow or flowId")
        return self


class MeshControlSetDefinition(StrictModel):
    id: str
    version: str
    label: str
    description: str


class MeshControlSetApplyRequest(StrictModel):
    geometryStructure: JsonObject


class MeshControlRegionBounds(StrictModel):
    xMin: float
    xMax: float
    yMin: float
    yMax: float
    zMin: float
    zMax: float


class ResolvedMeshControlRegion(StrictModel):
    sourceId: str | None = None
    bounds: MeshControlRegionBounds


class MeshControlSetRuleDetail(StrictModel):
    label: str
    method: Literal["Z_SECTION_AVG", "Z_SECTION_TOP", "Z_SECTION_BOT", "Z_SECTION_CENTER", "Z_POINT", "3D_REGION"]
    elementSize: float | None
    status: Literal["applied", "omitted"]
    startZ: float
    endZ: float
    sourceIds: list[str]
    resolvedRegions: list[ResolvedMeshControlRegion] | None = None


class MeshControlSetApplyResponse(StrictModel):
    setId: str
    setVersion: str
    geometryHash: str
    meshControl: JsonObject
    details: list[MeshControlSetRuleDetail]


class CdbFileExportCreateRequest(StrictModel):
    previewSessionId: NonBlankString | None = None
    analyticsContext: AnalyticsContext | None = None
    clientId: str = Field(min_length=1, max_length=160)
    kind: Literal["cdb"]
    geometryStructure: JsonObject
    meshControl: JsonObject
    outputPath: str = Field(min_length=1)
    sourceLabel: str | None = None


class FileExportCreateRequest(StrictModel):
    previewSessionId: NonBlankString | None = None
    analyticsContext: AnalyticsContext | None = None
    clientId: str = Field(min_length=1, max_length=160)
    kind: Literal["cdb", "json"]
    outputPath: str = Field(min_length=1)
    sourceLabel: str | None = None
    geometryStructure: JsonObject | None = None
    geometryEntityJson: JsonObject | None = None
    meshControl: JsonObject | None = None

    @model_validator(mode="after")
    def validate_kind_payload(self):
        if self.kind == "cdb":
            if self.geometryStructure is None:
                raise ValueError("geometryStructure is required for cdb export")
            if self.meshControl is None:
                raise ValueError("meshControl is required for cdb export")
            if self.geometryEntityJson is not None:
                raise ValueError("geometryEntityJson is not supported for cdb export")
        else:
            if self.geometryEntityJson is None:
                raise ValueError("geometryEntityJson is required for json export")
            if self.geometryStructure is not None or self.meshControl is not None:
                raise ValueError("json export accepts only geometryEntityJson")
        return self


class FileExportCancelRequest(StrictModel):
    clientId: str = Field(min_length=1, max_length=160)


class ExecutionWarning(StrictModel):
    code: str
    stepRefId: str
    stepLabel: str
    message: str
    details: JsonObject


class ExecuteFlowResponse(StrictModel):
    geometryStructure: JsonObject
    stepOutputs: JsonObject
    terminalStepRefIds: list[str]
    executionWarnings: list[ExecutionWarning] = Field(default_factory=list)


class GeometryPreviewResponse(StrictModel):
    geometryEntityJson: JsonObject
    glbBase64: str
    executionWarnings: list[ExecutionWarning] = Field(default_factory=list)


SchematicFiniteFloat = Annotated[float, Field(strict=True, allow_inf_nan=False)]
SchematicNonNegativeFloat = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
SchematicDensityPercentage = Annotated[float, Field(strict=True, ge=0, le=100, allow_inf_nan=False)]
SchematicSourceId = Annotated[str, Field(min_length=1)]
SchematicPoint = tuple[SchematicFiniteFloat, SchematicFiniteFloat]


class SchematicRectangle(StrictModel):
    x: SchematicFiniteFloat
    y: SchematicFiniteFloat
    width: SchematicNonNegativeFloat
    height: SchematicNonNegativeFloat


class SchematicClip(SchematicRectangle):
    exclusions: list[SchematicRectangle]


class SchematicShapeBase(StrictModel):
    id: SchematicSourceId
    itemId: SchematicSourceId
    fill: str
    stroke: str
    strokeWidth: SchematicNonNegativeFloat
    clip: SchematicClip | None = None


class SchematicRectShape(SchematicShapeBase, SchematicRectangle):
    kind: Literal["rect"]


class SchematicCircleShape(SchematicShapeBase):
    kind: Literal["circle"]
    cx: SchematicFiniteFloat
    cy: SchematicFiniteFloat
    r: SchematicNonNegativeFloat


class SchematicPathShape(SchematicShapeBase):
    kind: Literal["path"]
    points: list[SchematicPoint]
    closed: bool = Field(default=False, strict=True)


SchematicShape = Annotated[
    SchematicRectShape | SchematicCircleShape | SchematicPathShape,
    Field(discriminator="kind"),
]


class SchematicItem(StrictModel):
    id: SchematicSourceId
    label: str
    material: str
    groupLabel: str
    sourceIds: list[SchematicSourceId]
    zMin: SchematicFiniteFloat
    zMax: SchematicFiniteFloat
    thickness: SchematicNonNegativeFloat
    densityValues: list[SchematicDensityPercentage | None] | None = Field(default=None, strict=True)
    diagramLabel: str | None = None
    measurementSource: Literal["geometry", "process"] | None = None
    sourceStepRefId: SchematicSourceId | None = None

    @model_serializer(mode="wrap")
    def omit_inapplicable_density(self, handler):
        payload = handler(self)
        if self.densityValues is None:
            payload.pop("densityValues", None)
        if self.diagramLabel is None:
            payload.pop("diagramLabel", None)
        if self.measurementSource is None:
            payload.pop("measurementSource", None)
        if self.sourceStepRefId is None:
            payload.pop("sourceStepRefId", None)
        return payload

    @model_validator(mode="after")
    def z_range_is_ordered(self):
        if self.zMax < self.zMin:
            raise ValueError("Schematic item zMax must be at least zMin")
        return self


class SchematicComponent(SchematicRectangle):
    id: SchematicSourceId
    label: str
    sourceIds: list[SchematicSourceId]
    diagramLabel: str | None = None

    @model_serializer(mode="wrap")
    def omit_inapplicable_label(self, handler):
        payload = handler(self)
        if self.diagramLabel is None:
            payload.pop("diagramLabel", None)
        return payload


class SchematicDocument(StrictModel):
    schemaVersion: Literal[1]
    unit: str
    viewBox: tuple[
        SchematicFiniteFloat, SchematicFiniteFloat,
        SchematicNonNegativeFloat, SchematicNonNegativeFloat,
    ]
    shapes: list[SchematicShape]
    items: list[SchematicItem]
    components: list[SchematicComponent]
    totalThickness: SchematicNonNegativeFloat
    notes: list[str]
    warnings: list[str]


class PreviewSnapshot(StrictModel):
    snapshotId: str = Field(min_length=1)
    sourceKind: Literal["flowInput", "stepOutput"]
    stepRefId: str | None = None
    label: str = Field(min_length=1)
    order: int = Field(ge=0)
    geometryHash: str = Field(min_length=1)
    geometryEntityJson: JsonObject
    meshUrl: str = Field(min_length=1)
    sectionUrl: str = Field(min_length=1)
    schematic: SchematicDocument | None = None
    schematicWarnings: list[str] = Field(default_factory=list)
    executionWarnings: list[ExecutionWarning] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def preserve_geometry_when_schematic_is_invalid(cls, data):
        if not isinstance(data, dict) or data.get("schematic") is None:
            return data
        try:
            document = SchematicDocument.model_validate(data["schematic"])
        except ValidationError:
            # Presentation contract errors must not discard a calculated
            # snapshot or turn its otherwise valid session into HTTP 500.
            warnings = data.get("schematicWarnings", [])
            return {
                **data,
                "schematic": None,
                "schematicWarnings": [
                    *warnings,
                    "Cross section preview document is invalid. Geometry exports are still available.",
                ],
            }
        return {**data, "schematic": document}


class PreviewSessionResponse(StrictModel):
    sessionId: str = Field(min_length=1)
    initialSnapshotId: str = Field(min_length=1)
    snapshots: list[PreviewSnapshot] = Field(min_length=1, max_length=1)


class PreviewSectionRegion(StrictModel):
    bodyId: str = Field(min_length=1)
    sourceIds: list[str]
    containerId: str = Field(min_length=1)
    containerKey: str | None = None
    material: str = Field(min_length=1)
    bodyKind: Literal["body", "feature"]
    featureType: str | None = None
    approximationKind: Literal["exact", "envelope"]
    area: PositiveFiniteFloat
    outer: SectionLoop
    holes: list[SectionLoop]

    @model_validator(mode="after")
    def loops_are_closed(self):
        for label, loop in [
            ("outer", self.outer),
            *((f"holes[{index}]", hole) for index, hole in enumerate(self.holes)),
        ]:
            if loop[0] != loop[-1]:
                raise ValueError(f"Preview section {label} loop must be closed")
        return self


class PreviewSectionResponse(StrictModel):
    snapshotId: str = Field(min_length=1)
    geometryHash: str = Field(min_length=1)
    unitSystem: str = Field(min_length=1)
    axis: Literal["x", "y"]
    position: FiniteFloat
    regions: list[PreviewSectionRegion]


FileExportStage = Literal[
    "preparing", "validating", "analyzing_geometry", "building_2d_mesh",
    "building_3d_mesh", "writing_output", "finalizing",
]
FileExportProgressUnit = Literal["features", "layers", "bodies", "records"]


class FileExportProgress(StrictModel):
    stage: FileExportStage
    current: int | None = Field(default=None, ge=0)
    total: int | None = Field(default=None, ge=0)
    unit: FileExportProgressUnit | None = None
    message: str | None = None
    stageStartedAt: str
    updatedAt: str


class FileExportJob(StrictModel):
    jobId: str
    clientId: str
    kind: Literal["cdb", "json"]
    status: Literal["queued", "running", "success", "failed", "canceling", "canceled"]
    sourceLabel: str | None = None
    outputPath: str
    geometryOutputPath: str | None = None
    meshControlOutputPath: str | None = None
    logPath: str
    meshControl: JsonObject | None = None
    createdAt: str
    startedAt: str | None = None
    finishedAt: str | None = None
    durationSeconds: float | None = None
    runElapsedSeconds: float | None = None
    queuePosition: int | None = Field(default=None, ge=1)
    progress: FileExportProgress | None = None
    nodeCount: int | None = None
    elementCount: int | None = None
    componentCount: int | None = None
    message: str | None = None
    warning: str | None = None


class FileExportJobResponse(StrictModel):
    job: FileExportJob


class FileExportJobListResponse(StrictModel):
    jobs: list[FileExportJob]


class DashboardJobProgress(StrictModel):
    stage: FileExportStage
    message: str | None = Field(default=None, max_length=256)
    current: int | None = Field(default=None, ge=0)
    total: int | None = Field(default=None, ge=0)
    unit: FileExportProgressUnit | None = None
    stageStartedAt: str
    updatedAt: str


class DashboardJob(StrictModel):
    jobId: str
    targetFolderPath: str
    kind: Literal["cdb", "json"]
    status: Literal["queued", "running", "canceling"]
    createdAt: str
    startedAt: str | None = None
    queuePosition: int | None = Field(default=None, ge=1)
    runElapsedSeconds: FiniteFloat | None = Field(default=None, ge=0)
    queueElapsedSeconds: FiniteFloat | None = Field(default=None, ge=0)
    progress: DashboardJobProgress | None = None


class DashboardJobsResponse(StrictModel):
    generatedAt: str
    maxConcurrentJobs: int = Field(ge=0)
    runningCount: int = Field(ge=0)
    queuedCount: int = Field(ge=0)
    jobs: list[DashboardJob]
