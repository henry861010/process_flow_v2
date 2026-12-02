"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import {
  MarkerType,
  ReactFlowProvider,
  applyEdgeChanges,
  applyNodeChanges,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type Node,
  type NodeChange,
} from "@xyflow/react";
import {
  Box,
  Boxes,
  FileJson,
  LayoutGrid,
  Plus,
  Workflow,
} from "lucide-react";

import { CategoryLibraryBrowser } from "@/components/category-library/category-library-browser";
import { GeometryGeneratorDialogLauncher } from "@/components/geometry-generator/geometry-generator-registry";
import type { GeometryGeneratorDefinition } from "@/components/geometry-generator/geometry-generator-contracts";
import {
  generatorsForPlacement,
} from "@/components/geometry-generator/geometry-generator-placements";
import { useGeneratorBindingGeometries } from "@/components/geometry-generator/use-generator-binding-geometries";
import { useFileExportJobs } from "@/components/geometry-preview/file-export-jobs-provider";
import {
  GeometryPreviewPanel,
  type GeometryPreviewContext,
} from "@/components/geometry-preview/geometry-preview-panel";
import { GeometryInputEditorDialog, type GeometryInputEdit } from "./geometry-input-editor-dialog";
import { StepEditorDialog, type PreviewAvailability } from "./step-editor-dialog";
import {
  GeometryCardDetails,
  geometrySearchText,
} from "@/components/process-flow-fields/geometry-card-details";
import { FlowGdsFileProvider, useFlowGdsFile } from "@/components/process-flow-fields/flow-gds-file-context";
import { StepTemplateHoverPreview, StepTemplatePreviewProvider } from "@/components/process-flow-fields/step-template-hover-preview";
import {
  SaveInformationDialog,
  type FlowSaveInformation,
} from "@/components/process-flow-save/save-information-dialog";
import {
  ProcessFlowGraph,
  type ProcessFlowGraphEdgeData,
  type ProcessFlowGraphNodeData,
} from "@/components/process-flow-graph/process-flow-graph";
import { useEditorDrafts } from "@/components/process-flow-save/editor-draft-controls";
import { EditorShellHeader, EditorStatusBar } from "@/components/process-flow-save/editor-shell-header";
import { FlowSourceDialog } from "@/components/process-flow-save/flow-source-dialog";
import { validateFlowDraftState } from "@/lib/process-flow/editor-drafts";
import { commitFlowDraft, getProcessFlow, ApiRequestError } from "@/lib/process-flow-api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatCategoryPath } from "@/lib/category-library";
import {
  createEmptyFlowConfiguration,
  getFlowInputReadiness,
  getStepExecutionReadiness,
  getStepConfigurationReadiness,
  geometryCategoryConstraints,
  geometryForFlowInput,
  isConfigurationComplete,
  type ConfigurationReadiness,
} from "@/lib/process-flow/configuration";
import {
  geometryInputLabel,
  geometryInputNodePresentation,
  geometryInputStatusLabel,
  stepReadinessStatusLabel,
} from "@/lib/process-flow/readiness-presentation";
import { analyzeFlowDependencies } from "@/lib/process-flow/dependencies";
import { computeTemplateLayout } from "@/lib/process-flow/template-layout";
import { createStepConfiguration } from "@/lib/process-flow/recipes";
import { normalizeFlowConfiguration } from "@/lib/process-flow/parameter-values";


import { flowConfigurationIssues, flowAuthoringIssues } from "@/lib/process-flow/flow-editor-save";
import { createFlowBranch } from "@/lib/process-flow/flow-editor-source";
import { libraryInsertionPosition } from "@/lib/process-flow/library-insertion";
import type {
  FlowConfiguration,
  FlowDraftState,
  FlowInputDefinition,
  GeometryEntity,
  GeometryBinding,
  ProcessFlow, FlowDefinition, FlowOrigin, StepConfiguration,
  ProcessStepTemplate,
  RecipeDataEdit,
  SavedFlowEdge,
  StepRef,
} from "@/lib/process-flow/types";
import { clone, normalizeStepLabel } from "@/lib/process-flow/utils";
import { disabledStepsForNewFlow, isTemplateEnabled } from "@/lib/process-flow/template-availability";
import { useApplicationUser } from "@/components/auth/application-session";
import { createProcessFlow, updateProcessFlow, loadBootstrap } from "@/lib/process-flow-api";
import { cn } from "@/lib/utils";

const STEP_TEMPLATE_DRAG_TYPE = "application/process-step-template-v2";
const GEOMETRY_DRAG_TYPE = "application/process-flow-geometry-v2";

type FlowMetadata = FlowSaveInformation;
type FlowSaveMode = "save";
type FlowLoadMode = "edit" | "start-from";

type FlowInputNodeData = ProcessFlowGraphNodeData & {
  nodeKind: "flowInput";
  definition: FlowInputDefinition;
};

type StepNodeData = ProcessFlowGraphNodeData & {
  nodeKind: "processStep";
  stepRef: StepRef;
  stepTemplate: ProcessStepTemplate;
};

type FlowInputNode = Node<FlowInputNodeData, "flowInput">;
type StepNode = Node<StepNodeData, "processStep">;
type FlowNode = FlowInputNode | StepNode;
type FlowEdge = Edge<ProcessFlowGraphEdgeData, "dataFlow">;

type FlowAnalysis = {
  error: string | null;
  missingPortKeys: Set<string>;
  hasCycle: boolean;
};

export function ProcessFlowEditor() {
  return (
    <ReactFlowProvider>
      <FlowGdsFileProvider>
        <ProcessFlowEditorInner />
      </FlowGdsFileProvider>
    </ReactFlowProvider>
  );
}

function ProcessFlowEditorInner() {
  const flowGds = useFlowGdsFile();
  const router = useRouter();
  const user = useApplicationUser();
  const reactFlow = useReactFlow<FlowNode, FlowEdge>();
  const graphContainer = React.useRef<HTMLElement>(null);
  const [hydrated, setHydrated] = React.useState(false);
  const [entryParams, setEntryParams] = React.useState<URLSearchParams | null>(null);
  const [stepTemplates, setStepTemplates] = React.useState<ProcessStepTemplate[]>([]);
  const [flows, setFlows] = React.useState<ProcessFlow[]>([]);
  const [geometries, setGeometries] = React.useState<GeometryEntity[]>([]);
  const [generatorDefinitions, setGeneratorDefinitions] = React.useState<GeometryGeneratorDefinition[]>([]);
  const templateLibraryGenerators = generatorsForPlacement(generatorDefinitions, "templateGeometryLibrary");
  const [generatorEditor, setGeneratorEditor] = React.useState<GeometryGeneratorDefinition | null>(null);
  const [metadata, setMetadata] = React.useState<FlowMetadata>(newMetadata());
  const [target, setTarget] = React.useState<FlowOrigin | undefined>();
  const [origin, setOrigin] = React.useState<FlowOrigin | undefined>();
  const [editingRecipeIds, setEditingRecipeIds] = React.useState<Record<string, string>>({});
  const [requestedRecipe, setRequestedRecipe] = React.useState<{ flowId: string | null; draftId: string | null; stepId: string; recipeId: string } | null>(null);
  const [deepLinkedRecipe, setDeepLinkedRecipe] = React.useState<{ stepId: string; recipeId: string } | null>(null);
  const [conflict, setConflict] = React.useState(false);
  const [configuration, setConfiguration] = React.useState<FlowConfiguration>(emptyConfiguration());
  const [pendingRecipeDataEdits, setPendingRecipeDataEdits] = React.useState<RecipeDataEdit[]>([]);
  const [nodes, setNodes] = React.useState<FlowNode[]>([]);
  const [edges, setEdges] = React.useState<FlowEdge[]>([]);
  const [selectedNodeId, setSelectedNodeId] = React.useState<string | null>(null);
  const [editingNodeId, setEditingNodeId] = React.useState<string | null>(null);
  const [preview, setPreview] = React.useState<GeometryPreviewContext | null>(null);
  const [savedFlow, setSavedFlow] = React.useState<ProcessFlow | null>(null);
  const topologyLocked = Boolean(target && savedFlow?.canEdit === false);
  const [busyAction, setBusyAction] = React.useState<FlowSaveMode | null>(null);
  const savingRef = React.useRef(false);
  const [saveDialogMode, setSaveDialogMode] = React.useState<
    FlowSaveMode | null
  >(null);
  const [legacyCopyNotice, setLegacyCopyNotice] = React.useState(false);
  const [unavailableDraft, setUnavailableDraft] = React.useState(false);
  const [sourceOpen, setSourceOpen] = React.useState(false);
  const [requirementsOpen, setRequirementsOpen] = React.useState(false);
  const [saveDialogError, setSaveDialogError] = React.useState<string | null>(null);
  const [message, setMessage] = React.useState<
    { kind: "success" | "error"; text: string } | null
  >(null);
  const [geometryCategoryPath, setGeometryCategoryPath] = React.useState<string[]>([]);
  const [geometrySearch, setGeometrySearch] = React.useState("");
  const [stepCategoryPath, setStepCategoryPath] = React.useState<string[]>([]);
  const [stepSearch, setStepSearch] = React.useState("");
  const { registerJob } = useFileExportJobs();

  React.useEffect(() => {
    setEntryParams(new URLSearchParams(window.location.search));
    let active = true;
    loadBootstrap()
      .then((payload) => {
        if (!active) return;
        setStepTemplates(payload.processStepTemplates);
        setFlows(payload.processFlows);
        setGeometries(payload.geometries);
        setGeneratorDefinitions(payload.geometryGenerators);
      })
      .catch((error) => {
        if (!active) return;
        setMessage({
          kind: "error",
          text: error instanceof Error ? error.message : "Unable to load API data.",
        });
      })
      .finally(() => {
        if (active) setHydrated(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const [draftViewport, setDraftViewport] = React.useState({ x: 0, y: 0, zoom: 1 });
  const [graphInteractionKey, setGraphInteractionKey] = React.useState(0);
  const flowLoadVersion = React.useRef(0);
  const loadedFlowLayout = React.useRef<{ version: number; mode: FlowLoadMode } | null>(null);
  const editorDraftState = React.useMemo<FlowDraftState>(() => ({
    metadata, configuration, editingRecipeIds,
    nodes: nodes.map((node) => isFlowInputNode(node)
      ? { id: node.id, kind: "flowInput", position: node.position, definition: node.data.definition }
      : { id: node.id, kind: "processStep", position: node.position, stepRef: node.data.stepRef }),
    edges: edges.map((edge) => ({ id: edge.id, source: edge.source, target: edge.target,
      sourceHandle: edge.sourceHandle ?? null, targetHandle: edge.targetHandle ?? null })),
    viewport: draftViewport,
  }), [metadata, configuration, editingRecipeIds, nodes, edges, draftViewport]);
  React.useEffect(() => { setMessage(null); }, [editorDraftState]);
  const recipeDataEdits = pendingRecipeDataEdits.filter(({ stepRefId, recipeId }) =>
    configuration.stepConfigurations[stepRefId]?.recipeCandidates.some((recipe) => recipe.recipeId === recipeId));
  const drafts = useEditorDrafts({
    state: editorDraftState, account: user?.preferredUsername ?? user?.userId, target, origin, enabled: hydrated && !topologyLocked, modern: true,
    saveDisabled: Boolean(target), busy: busyAction !== null, recipeDataEdits,
    onSaved(draft, savedDataEdits, family) {
      setMetadata((current) => ({ ...current, family }));
      setPendingRecipeDataEdits((current) => current.filter((edit) => !savedDataEdits.includes(edit)));
      window.history.replaceState(null, "", `/flow-editor?draftId=${encodeURIComponent(draft.id)}`);
    },
    onLoad(draft) {
      if (!("nodes" in draft.state)) throw new Error("This is not a flow draft.");
      const state = structuredClone(draft.state);
      validateFlowDraftState(state, stepTemplates);
      state.edges = state.edges.map((edge) => ({ ...edge, sourceHandle: edge.sourceHandle ?? null, targetHandle: edge.targetHandle ?? null }));
      const restoredNodes = state.nodes.map<FlowNode>((node) => node.kind === "flowInput"
        ? { id: node.id, type: "flowInput", position: node.position, data: { nodeKind: "flowInput", definition: node.definition } }
        : { id: node.id, type: "processStep", position: node.position,
            data: { nodeKind: "processStep", stepRef: node.stepRef,
              stepTemplate: stepTemplates.find((step) => step.id === node.stepRef.processStepTemplateId)! } });
      const restoredEdges = state.edges.map<FlowEdge>((edge) => ({ ...edge, type: "dataFlow",
        markerEnd: { type: MarkerType.ArrowClosed }, data: emptyEdgeData() }));
      flowLoadVersion.current++;
      loadedFlowLayout.current = null;
      flowGds?.clearFile();
      setMetadata(state.metadata);
      setTarget(undefined); setOrigin(draft.origin); setEditingRecipeIds(state.editingRecipeIds ?? {});
      setSaveDialogMode(null); setSaveDialogError(null); setConflict(false);
      setRequirementsOpen(false); setLegacyCopyNotice(false);
      setConfiguration(state.configuration);
      setPendingRecipeDataEdits([]);
      setNodes(restoredNodes);
      setGraphInteractionKey((current) => current + 1);
      setEdges(restoredEdges);
      setDraftViewport(state.viewport);
      setSavedFlow(null);
      setSelectedNodeId(null); setEditingNodeId(null);
      setGeneratorEditor(null); setPreview(null); setMessage(null);
      requestAnimationFrame(() => { void reactFlow.setViewport(state.viewport); });
      window.history.replaceState(null, "", `/flow-editor?draftId=${encodeURIComponent(draft.id)}`);
      return state;
    },
  });
  const markDraftClean = drafts.markClean;
  React.useEffect(() => {
    const loaded = loadedFlowLayout.current;
    if (!loaded) return;
    loadedFlowLayout.current = null;
    const loadedState = editorDraftState;
    requestAnimationFrame(() => {
      if (loaded.version !== flowLoadVersion.current) return;
      void reactFlow.fitView({ padding: 0.18, duration: 0 }).then(() => {
        if (loaded.mode === "edit" && loaded.version === flowLoadVersion.current) {
          markDraftClean({ ...loadedState, viewport: reactFlow.getViewport() });
        }
      });
    });
  }, [editorDraftState, markDraftClean, reactFlow]);
  const entryFlowId = entryParams?.get("flowId");
  const isEditingFlow = Boolean(target || entryFlowId);
  const isCreatingFlow = entryParams !== null && !isEditingFlow;
  const editorReady = Boolean(target || isCreatingFlow);
  const saveLabel = isEditingFlow ? "Update flow…" : "Save flow…";
  const editingLocked = !editorReady || topologyLocked || busyAction !== null || drafts.saving;
  const generated = useGeneratorBindingGeometries(configuration);
  const resolvedGeometries = [...geometries, ...generated.geometries];
  const draftDefinition = React.useMemo(
    () => buildDefinition(nodes, edges),
    [edges, nodes],
  );
  const analysis = React.useMemo(
    () => analyzeDefinition(draftDefinition, stepTemplates),
    [draftDefinition, stepTemplates],
  );
  const previousRefs = new Set((savedFlow?.definition.stepRefs ?? []).map((ref) => `${ref.stepRefId}:${ref.processStepTemplateId}`));
  const disabledSteps = disabledStepsForNewFlow({ ...draftDefinition, stepRefs: draftDefinition.stepRefs.filter((ref) => !target || !previousRefs.has(`${ref.stepRefId}:${ref.processStepTemplateId}`)) }, stepTemplates);
  const authoringIssues = flowAuthoringIssues(draftDefinition, stepTemplates, configuration);
  const availabilityError = !topologyLocked && disabledSteps.length > 0
    ? `Cannot save a new flow with disabled steps: ${disabledSteps.map((step) => step.name).join(", ")}. Remove or replace them.`
    : null;
  const canSaveFlow =
    hydrated && editorReady && !topologyLocked && !busyAction && !drafts.busy && !analysis.error && !availabilityError && authoringIssues.length === 0;
  const configurationComplete = isConfigurationComplete(draftDefinition, stepTemplates, configuration, resolvedGeometries);
  const executionIssues = !analysis.error && !configurationComplete
    ? flowConfigurationIssues(draftDefinition, stepTemplates, configuration, resolvedGeometries)
    : [];
  const editingNode = nodes.find((node) => node.id === editingNodeId) ?? null;
  React.useEffect(() => {
    if (!requestedRecipe || (requestedRecipe.flowId ? target?.flowId !== requestedRecipe.flowId : drafts.active?.id !== requestedRecipe.draftId)) return;
    const node = nodes.find((node) => isStepNode(node) && node.data.stepRef.stepRefId === requestedRecipe.stepId);
    if (!node) return;
    setSelectedNodeId(node.id); setEditingNodeId(node.id);
    setDeepLinkedRecipe({ stepId: requestedRecipe.stepId, recipeId: requestedRecipe.recipeId });
    setRequestedRecipe(null);
  }, [requestedRecipe, nodes, target, drafts.active]);
  const editingStepPreviewAvailability =
    editingNode && isStepNode(editingNode)
      ? previewAvailabilityFromReadiness(
          getStepExecutionReadiness(
            editingNode.data.stepRef.stepRefId,
            draftDefinition,
            stepTemplates,
            configuration,
            resolvedGeometries,
          ),
        )
      : null;

  const dependencies = analyzeFlowDependencies(draftDefinition, stepTemplates, configuration);

  function inputSourceName(input: FlowInputDefinition, binding = configuration.inputBindings[input.flowInputId]) {
    if (binding?.kind === "generator") {
      return generatorDefinitions.find((item) => item.id === binding.generatorId && item.version === binding.generatorVersion)?.label
        ?? generatorDefinitions.find((item) => item.id === binding.generatorId)?.label ?? binding.generatorId;
    }
    return binding?.kind === "catalog" ? geometries.find((item) => item.id === binding.geometryId)?.name : undefined;
  }

  const displayNodes: FlowNode[] = nodes.map((node) => {
        if (isFlowInputNode(node)) {
          const geometry = geometryForFlowInput(
            configuration,
            node.data.definition.flowInputId,
            resolvedGeometries,
          );
          const connected = edges.some((edge) => edge.source === node.id);
          const readiness = getFlowInputReadiness(
            draftDefinition,
            stepTemplates,
            configuration,
            resolvedGeometries,
            node.data.definition.flowInputId,
          );
          const binding =
            configuration.inputBindings[node.data.definition.flowInputId];
          const presentation = geometryInputNodePresentation(
            node.data.definition,
            geometry?.name,
            readiness,
            binding?.kind === "generator" ? inputSourceName(node.data.definition) : undefined,
          );
          return {
            ...node,
            selected: node.id === selectedNodeId,
            data: {
              ...node.data,
              graphMode: topologyLocked ? "view" : "edit",
              ...presentation,
              icon: geometry?.icon,
              iconScale: geometry?.iconScale,
              status: connected ? readiness.status : "error",
              statusLabel: connected
                ? geometryInputStatusLabel(readiness, binding?.kind)
                : "Unused",
              pickId: node.id,
              onPick: setEditingNodeId,
              onDelete: topologyLocked ? undefined : deleteNode,
            },
          };
        }

        const readiness = getStepConfigurationReadiness(
          node.data.stepRef.stepRefId,
          draftDefinition,
          stepTemplates,
          configuration,
          resolvedGeometries,
        );
        const previewAvailability = previewAvailabilityFromReadiness(
          getStepExecutionReadiness(node.data.stepRef.stepRefId, draftDefinition, stepTemplates, configuration, resolvedGeometries),
        );
        const terminal = !edges.some(
          (edge) => edge.source === node.id && getEdgeSourceKind(edge, nodes) === "stepOutput",
        );
        return {
          ...node,
          selected: node.id === selectedNodeId,
          data: {
            ...node.data,
            graphMode: topologyLocked ? "view" : "edit",
            displayLabel: stepLabel(node),
            displaySublabel: node.data.stepTemplate.name,
            editId: node.id,
            stepRefId: node.data.stepRef.stepRefId,
            template: node.data.stepTemplate,
            geometryInputPorts: node.data.stepTemplate.inputPorts.map((port) => ({
              id: port.portId,
              name: port.name,
            })),
            outputPortId: "result_geometry",
            status: readiness.status,
            statusLabel: stepReadinessStatusLabel(
              readiness,
              node.data.stepRef.stepRefId,
            ),
            onEdit: (nodeId) => {
              if (savingRef.current) return;
              setSelectedNodeId(nodeId);
              setEditingNodeId(nodeId);
            },
            onDelete: topologyLocked ? undefined : deleteNode,
            terminalGeometryViewVisible: terminal,
            terminalGeometryViewDisabled: !previewAvailability.ok,
            terminalGeometryViewTitle: previewAvailability.ok
              ? "Preview result geometry"
              : previewAvailability.reason,
            onTerminalGeometryView: () => openStepPreview(node),
          },
        };
      });

  const displayEdges: FlowEdge[] = edges.map((edge) => {
        const sourceNode = nodes.find((node) => node.id === edge.source);
        const targetNode = nodes.find((node): node is StepNode => node.id === edge.target && isStepNode(node));
        const sourceKind = sourceNode && isFlowInputNode(sourceNode) ? "flowInput" : "stepOutput";
        const targetPort = targetNode?.data.stepTemplate.inputPorts.find(
          (port) => port.portId === edge.targetHandle,
        );
        const sourceStep = sourceNode && isStepNode(sourceNode) ? sourceNode : null;
        const sourceReadiness = sourceStep
          ? getStepConfigurationReadiness(
              sourceStep.data.stepRef.stepRefId,
              draftDefinition,
              stepTemplates,
              configuration,
              resolvedGeometries,
            )
          : sourceNode && isFlowInputNode(sourceNode)
            ? getFlowInputReadiness(
                draftDefinition,
                stepTemplates,
                configuration,
                resolvedGeometries,
                sourceNode.data.definition.flowInputId,
              )
            : null;
        const previewAvailability = sourceStep && sourceReadiness
          ? previewAvailabilityFromReadiness(
              getStepExecutionReadiness(
                sourceStep.data.stepRef.stepRefId,
                draftDefinition,
                stepTemplates,
                configuration,
                resolvedGeometries,
              ),
            )
          : null;
        return {
          ...edge,
          reconnectable: topologyLocked ? false : "target",
          data: {
            sourceKind,
            targetStepRefId: targetNode?.data.stepRef.stepRefId ?? "",
            targetInputPortId: edge.targetHandle ?? "",
            slotLabel: targetPort?.name ?? edge.targetHandle ?? "Input",
            sourceLabel: sourceNode ? isFlowInputNode(sourceNode)
              ? geometryInputLabel(sourceNode.data.definition, inputSourceName(sourceNode.data.definition))
              : stepLabel(sourceNode) : "Missing source",
            graphMode: topologyLocked ? "view" : "edit",
            status: dependencies.edgeIds.has(edge.id) ? sourceReadiness?.status ?? "error" : "neutral",
            geometryViewVisible: sourceKind === "stepOutput",
            geometryViewDisabled: previewAvailability ? !previewAvailability.ok : true,
            geometryViewTitle: previewAvailability?.ok
              ? "Preview geometry at this edge"
              : previewAvailability?.reason,
            onDelete: topologyLocked ? undefined : deleteEdge,
            onGeometryView: sourceStep ? () => openStepPreview(sourceStep) : undefined,
          },
        };
      });

  function updateMetadata(patch: Partial<FlowMetadata>) {
    if (topologyLocked || savingRef.current) return;
    setMetadata((current) => ({ ...current, ...patch }));
    setSaveDialogError(null);
    setMessage(null);
  }

  function openSaveDialog() {
    if (savingRef.current) return;
    setEditingNodeId(null); setGeneratorEditor(null); setPreview(null);
    setSaveDialogError(null);
    setMessage(null);
    setSaveDialogMode("save");
  }

  function closeSaveDialog() {
    if (busyAction) return;
    setSaveDialogMode(null);
    setSaveDialogError(null);
  }

  function applyFlow(flow: ProcessFlow, mode: FlowLoadMode, oldCopyLink = false) {
    const missing = flow.definition.stepRefs.filter((ref) => !stepTemplates.some((step) => step.id === ref.processStepTemplateId));
    if (missing.length) throw new Error(`Missing step templates: ${missing.map((ref) => ref.processStepTemplateId).join(", ")}`);
    const content = mode === "start-from" ? createFlowBranch(flow, flows) : flow;
    const graph = graphFromDefinition(content.definition, stepTemplates);
    loadedFlowLayout.current = { version: ++flowLoadVersion.current, mode };
    flowGds?.clearFile(); drafts.detach();
    const normalizedConfiguration = normalizeFlowConfiguration(content.definition, stepTemplates, structuredClone(content.configuration));
    drafts.setFlowSourceRecipes(normalizedConfiguration.stepConfigurations, mode === "start-from");
    setMetadata({ name: content.name, family: content.family, version: content.version, owner: mode === "edit" ? flow.owner : user?.preferredUsername ?? "", description: content.description });
    setConfiguration(normalizedConfiguration); setEditingRecipeIds({});
    setPendingRecipeDataEdits([]);
    setTarget(mode === "edit" ? { flowId: flow.id, revision: flow.revision } : undefined);
    setOrigin(content.origin);
    setSavedFlow(mode === "edit" ? flow : null);
    setNodes(graph.nodes); setEdges(graph.edges); setGraphInteractionKey((key) => key + 1);
    setSelectedNodeId(null); setEditingNodeId(null); setGeneratorEditor(null); setPreview(null);
    setSaveDialogMode(null); setSaveDialogError(null); setConflict(false); setMessage(null); setRequirementsOpen(false);
    setLegacyCopyNotice(mode === "edit" && oldCopyLink);
    window.history.replaceState(null, "", mode === "edit"
      ? `/flow-editor?flowId=${encodeURIComponent(flow.id)}` : "/flow-editor");
  }
  async function loadFlowSource(flowId: string, mode: FlowLoadMode, oldCopyLink = false) {
    if (savingRef.current || drafts.busy) return false;
    const flow = await getProcessFlow(flowId);
    const destination = mode === "edit" ? `Open flow "${flow.name}"?` : `Start a new flow from "${flow.name}"?`;
    if (!await drafts.confirmReplaceAsync(destination)) return false;
    applyFlow(flow, mode, oldCopyLink);
    return true;
  }
  const entryLoaded = React.useRef(false);
  // Entry URLs load once after bootstrap, using the current source/draft handlers.
  const entryActions = React.useRef({ loadFlowSource, loadDraft: drafts.load });
  entryActions.current = { loadFlowSource, loadDraft: drafts.load };
  React.useEffect(() => {
    if (!entryParams || !hydrated || !stepTemplates.length || entryLoaded.current) return;
    entryLoaded.current = true;
    const flowId = entryParams.get("flowId");
    const draftId = entryParams.get("draftId");
    const stepId = entryParams.get("stepRefId");
    const recipeId = entryParams.get("recipeId");
    if (stepId && recipeId) setRequestedRecipe({ flowId, draftId, stepId, recipeId });
    if (flowId) void entryActions.current.loadFlowSource(flowId, "edit", entryParams.get("copy") === "1").catch((error) => setMessage({ kind: "error", text: String(error) }));
    else if (draftId) void entryActions.current.loadDraft({ id: draftId }).then((loaded) => {
      if (!loaded) setUnavailableDraft(true);
    });
  }, [entryParams, hydrated, stepTemplates]);

  async function navigateHome() {
    if (savingRef.current || drafts.busy) return;
    if (!topologyLocked) {
      if (!await drafts.confirmReplaceAsync("Return Home?")) return;
      drafts.markClean();
    }
    router.push("/");
  }

  function arrangeFlow() {
    if (nodes.length === 0 || savingRef.current) return;
    const layout = computeTemplateLayout(draftDefinition, stepTemplates);
    setNodes((current) =>
      current.map((node) => {
        const position = isFlowInputNode(node)
          ? layout.flowInputPositions.get(node.data.definition.flowInputId)
          : layout.stepPositions.get(node.data.stepRef.stepRefId);
        return position ? { ...node, position } : node;
      }),
    );
    requestAnimationFrame(() =>
      reactFlow.fitView({ padding: 0.18, duration: 250 }),
    );
  }

  function libraryPosition(nodeType: "flowInput" | "processStep") {
    const bounds = graphContainer.current?.getBoundingClientRect();
    // Library controls are usable after the graph mounts. Keep a safe fallback
    // for a temporarily unmounted surface without using window/sidebar bounds.
    if (!bounds) return { x: 0, y: 0 };
    const topLeft = reactFlow.screenToFlowPosition({ x: bounds.left, y: bounds.top }, { snapToGrid: false });
    const bottomRight = reactFlow.screenToFlowPosition({ x: bounds.right, y: bounds.bottom }, { snapToGrid: false });
    return libraryInsertionPosition({
      ...topLeft, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y,
    }, nodeType, nodes);
  }

  function addFlowInput(
    source: {
      geometry: { id: string; category?: string | null; entityType?: string };
      binding: GeometryBinding;
      suggestedName?: string;
      inputLabel?: string;
    },
    position?: { x: number; y: number },
  ) {
    if (topologyLocked || savingRef.current) return;
    const geometryConstraints = geometryCategoryConstraints(source.geometry);
    if (!geometryConstraints) {
      setMessage({
        kind: "error",
        text: `Geometry ${source.geometry.id} needs a category before it can define a flow input.`,
      });
      return;
    }
    setMessage(null);
    const usedIds = new Set(
      nodes.filter(isFlowInputNode).map((node) => node.data.definition.flowInputId),
    );
    const flowInputId = nextId("flow_input", usedIds);
    const node: FlowInputNode = {
      id: internalId("flow-input"),
      type: "flowInput",
      position: position ?? libraryPosition("flowInput"),
      data: {
        nodeKind: "flowInput",
        definition: {
          flowInputId,
          name: source.suggestedName ?? "Geometry input",
          ...(source.inputLabel ? { inputLabel: source.inputLabel } : {}),
          description: "",
          dataType: "geometry",
          required: true,
          geometryConstraints,
        },
      },
    };
    setNodes((current) => [...current, node]);
    setSelectedNodeId(node.id);
    setConfiguration((current) => {
      return {
        ...current,
        inputBindings: {
          ...current.inputBindings,
          [flowInputId]: source.binding,
        },
      };
    });
    setGeometrySearch("");
    setGeometryCategoryPath([]);
  }

  function addStepTemplate(
    template: ProcessStepTemplate,
    position?: { x: number; y: number },
  ) {
    if (topologyLocked || savingRef.current || !isTemplateEnabled(template)) return;
    const usedIds = new Set(nodes.filter(isStepNode).map((node) => node.data.stepRef.stepRefId));
    const stepRefId = nextId(slugId(template.name) || "step", usedIds);
    const node: StepNode = {
      id: internalId("step"),
      type: "processStep",
      position: position ?? libraryPosition("processStep"),
      data: {
        nodeKind: "processStep",
        stepRef: {
          stepRefId,
          stepLabel: template.name,
          processStepTemplateId: template.id,
        },
        stepTemplate: template,
      },
    };
    setNodes((current) => [...current, node]);
    setConfiguration((current) => ({
      ...current,
      stepConfigurations: {
        ...current.stepConfigurations,
        [stepRefId]: createStepConfiguration(template.parameterDefinitions),
      },
    }));
    setSelectedNodeId(node.id);
    setStepSearch("");
    setStepCategoryPath([]);
  }

  function deleteNode(nodeId: string) {
    if (topologyLocked || savingRef.current) return;
    const node = nodes.find((item) => item.id === nodeId);
    setNodes((current) => current.filter((item) => item.id !== nodeId));
    setEdges((current) =>
      current.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
    );
    setSelectedNodeId((current) => (current === nodeId ? null : current));
    setEditingNodeId((current) => (current === nodeId ? null : current));
    if (!node) return;
    if (isStepNode(node)) setEditingRecipeIds((current) => {
      const next = { ...current }; delete next[node.data.stepRef.stepRefId]; return next;
    });
    setConfiguration((current) => {
      if (isFlowInputNode(node)) {
        const nextBindings = { ...current.inputBindings };
        delete nextBindings[node.data.definition.flowInputId];
        return { ...current, inputBindings: nextBindings };
      }
      const nextStepConfigurations = { ...current.stepConfigurations };
      delete nextStepConfigurations[node.data.stepRef.stepRefId];
      return { ...current, stepConfigurations: nextStepConfigurations };
    });
  }

  function deleteEdge(edgeId: string) {
    if (topologyLocked || savingRef.current) return;
    setEdges((current) => current.filter((edge) => edge.id !== edgeId));
  }

  function handleNodesChange(changes: NodeChange<FlowNode>[]) {
    if (savingRef.current) return;
    // Controlled React Flow nodes need their measured sizes even in view mode.
    const accepted = topologyLocked
      ? changes.filter((change) => change.type === "select" || change.type === "dimensions")
      : changes;
    if (accepted.length === 0) return;
    const removed = new Set(accepted.filter((change) => change.type === "remove").map((change) => change.id));
    if (removed.size) {
      setEditingRecipeIds((current) => {
        const next = { ...current };
        for (const node of nodes.filter((node) => removed.has(node.id))) {
          if (isStepNode(node)) delete next[node.data.stepRef.stepRefId];
        }
        return next;
      });
      setConfiguration((current) => {
        const next = structuredClone(current);
        for (const node of nodes.filter((node) => removed.has(node.id))) {
          if (isFlowInputNode(node)) delete next.inputBindings[node.data.definition.flowInputId];
          else delete next.stepConfigurations[node.data.stepRef.stepRefId];
        }
        return next;
      });
      setEdges((current) => current.filter((edge) => !removed.has(edge.source) && !removed.has(edge.target)));
      if (editingNodeId && removed.has(editingNodeId)) setEditingNodeId(null);
    }
    setNodes((current) => applyNodeChanges(accepted, current));
  }

  function handleEdgesChange(changes: EdgeChange<FlowEdge>[]) {
    if (topologyLocked || savingRef.current) return;
    setEdges((current) => applyEdgeChanges(changes, current));
  }

  function handleConnect(connection: Connection) {
    if (topologyLocked || savingRef.current) return;
    setEdges((current) => {
      if (!validConnection(connection, nodes, current)) return current;
      const existingEdge = current.find((edge) => sameConnection(edge, connection));
      if (existingEdge) return current;

      return [
        ...withoutConnectionConflicts(current, connection),
        {
          id: internalId("edge"),
          type: "dataFlow",
          source: connection.source,
          target: connection.target,
          sourceHandle: connection.sourceHandle,
          targetHandle: connection.targetHandle,
          markerEnd: { type: MarkerType.ArrowClosed },
          data: emptyEdgeData(),
        },
      ];
    });
  }

  function handleReconnect(oldEdge: FlowEdge, connection: Connection) {
    if (topologyLocked || savingRef.current) return;
    setEdges((current) => {
      const existingEdge = current.find((edge) => edge.id === oldEdge.id);
      if (
        !existingEdge ||
        !sameSourceHandle(existingEdge, connection) ||
        sameConnection(existingEdge, connection) ||
        !validConnection(connection, nodes, current)
      ) {
        return current;
      }

      return [
        ...withoutConnectionConflicts(current, connection),
        {
          ...existingEdge,
          source: connection.source,
          target: connection.target,
          sourceHandle: connection.sourceHandle,
          targetHandle: connection.targetHandle,
        },
      ];
    });
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (topologyLocked || savingRef.current) return;
    const position = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
    const stepTemplateId = event.dataTransfer.getData(STEP_TEMPLATE_DRAG_TYPE);
    if (stepTemplateId) {
      const template = stepTemplates.find((item) => item.id === stepTemplateId);
      if (template) addStepTemplate(template, position);
      return;
    }
    const geometryId = event.dataTransfer.getData(GEOMETRY_DRAG_TYPE);
    if (geometryId) {
      const geometry = geometries.find((item) => item.id === geometryId);
      if (geometry) addFlowInput({
        geometry,
        binding: { kind: "catalog", geometryId: geometry.id },
      }, position);
    }
  }

  function handleDragOver(event: React.DragEvent<HTMLDivElement>) {
    if (topologyLocked || savingRef.current) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }

  function applyInputEdit(node: FlowInputNode, edit: GeometryInputEdit) {
    if (savingRef.current || !nodes.some((item) => item.id === node.id)) return;
    setNodes((current) => current.map((item) => item.id === node.id && isFlowInputNode(item)
      ? { ...item, data: { ...item.data, definition: structuredClone(edit.definition) } } : item));
    setConfiguration((current) => ({ ...current, inputBindings: { ...current.inputBindings,
      [node.data.definition.flowInputId]: structuredClone(edit.binding) } }));
    setEditingNodeId(null);
    setMessage(null);
  }

  function updateStepLabel(node: StepNode, stepLabel: string) {
    if (topologyLocked || savingRef.current) return;
    setNodes((current) =>
      current.map((item) =>
        item.id === node.id && isStepNode(item)
          ? {
              ...item,
              data: {
                ...item.data,
                stepRef: { ...item.data.stepRef, stepLabel },
              },
            }
          : item,
      ),
    );
  }

  function changeStepConfiguration(stepRefId: string, value: StepConfiguration, dataEdit?: RecipeDataEdit) {
    if (savingRef.current || drafts.saving) return;
    setConfiguration((current) => ({ ...current, stepConfigurations: { ...current.stepConfigurations, [stepRefId]: value } }));
    setPendingRecipeDataEdits((current) => {
      const remaining = current.filter((edit) => edit.stepRefId !== stepRefId ||
        (edit.recipeId !== dataEdit?.recipeId && value.recipeCandidates.some((recipe) => recipe.recipeId === edit.recipeId)));
      return dataEdit ? [...remaining, dataEdit] : remaining;
    });
  }

  function openFlowInputPreview(node: FlowInputNode, edit: GeometryInputEdit) {
    const flowInputId = node.data.definition.flowInputId;
    const sourceLabel = geometryInputLabel(edit.definition, inputSourceName(edit.definition, edit.binding));
    setPreview({
      previewId: `flow-input:${flowInputId}`,
      sourceLabel,
      slotLabel: "Input",
      sourceKind: "flowInput",
      request: {
        target: { type: "flowInput", flowInputId },
        sourceLabel,
        flow: {
          definition: { ...draftDefinition, flowInputs: draftDefinition.flowInputs.map((input) =>
            input.flowInputId === flowInputId ? structuredClone(edit.definition) : input) },
          configuration: normalizeFlowConfiguration(draftDefinition, stepTemplates,
            { ...configuration, inputBindings: { ...configuration.inputBindings,
              [flowInputId]: structuredClone(edit.binding) } }),
        },
        ...(target ? { sourceFlowId: target.flowId } : drafts.active ? { sourceDraftId: drafts.active.id } : {}),
        analyticsContext: { sourceKind: "inline_draft", ...(target ? { flowId: target.flowId, flowRevision: target.revision } : {}) },
      },
    });
  }

  function openStepPreview(node: StepNode) {
    setPreview({
      previewId: `step-output:${node.data.stepRef.stepRefId}`,
      sourceLabel: stepLabel(node),
      slotLabel: "Result",
      sourceKind: "stepOutput",
      request: {
        target: {
          type: "stepOutput",
          stepRefId: node.data.stepRef.stepRefId,
          outputPortId: "result_geometry",
        },
        sourceLabel: stepLabel(node),
        flow: { definition: draftDefinition, configuration: normalizeFlowConfiguration(draftDefinition, stepTemplates, configuration) },
        ...(target ? { sourceFlowId: target.flowId } : drafts.active ? { sourceDraftId: drafts.active.id } : {}),
        analyticsContext: { sourceKind: "inline_draft", ...(target ? { flowId: target.flowId, flowRevision: target.revision } : {}) },
      },
    });
  }

  async function saveFlow() {
    if (!saveDialogMode || savingRef.current || !canSaveFlow) return;
    const validationError = validateFlowSaveInformation(metadata);
    if (validationError) { setSaveDialogError(validationError); return; }
    const captured = structuredClone(editorDraftState);
    captured.configuration = normalizeFlowConfiguration(draftDefinition, stepTemplates, captured.configuration);
    const request = { schemaVersion: 3 as const, name: metadata.name, version: metadata.version,
      family: metadata.family, description: metadata.description, definition: draftDefinition,
      configuration: captured.configuration, ...(origin ? { origin } : {}),
      ...(recipeDataEdits.length ? { recipeDataEdits } : {}) };
    savingRef.current = true; setBusyAction(saveDialogMode); setSaveDialogError(null); setConflict(false);
    try {
      const saved = target
        ? await updateProcessFlow(target.flowId, { ...request, revision: target.revision })
        : drafts.active ? await commitFlowDraft(drafts.active, request)
          : await createProcessFlow(request);
      drafts.detach(); drafts.markClean(captured); setConfiguration(captured.configuration);
      setPendingRecipeDataEdits([]);
      setSavedFlow(saved); setTarget({ flowId: saved.id, revision: saved.revision }); setOrigin(saved.origin);
      setLegacyCopyNotice(false);
      setFlows((current) => [...current.filter((flow) => flow.id !== saved.id), saved]);
      setSaveDialogMode(null); setMessage({ kind: "success", text: `Saved ${saved.name} · revision ${saved.revision}` });
      window.history.replaceState(null, "", `/flow-editor?flowId=${encodeURIComponent(saved.id)}`);
    } catch (error) {
      setConflict(Boolean(target) && error instanceof ApiRequestError && error.status === 409 && error.code !== "DATA_FIELDS_CHANGED");
      const duplicateName = !target && error instanceof ApiRequestError && error.status === 409
        && error.message.includes("name and version already exists");
      setSaveDialogError(error instanceof Error
        ? `${error.message}${duplicateName ? " Change the name or version and try again." : ""}` : "Unable to save flow.");
    } finally { savingRef.current = false; setBusyAction(null); }
  }

  const blockingIssues = [analysis.error, availabilityError, ...authoringIssues].filter((issue): issue is string => Boolean(issue));
  const configurationIssues = !analysis.error && !configurationComplete
    ? (executionIssues.length ? executionIssues : ["Check the flow configuration for invalid input or step settings."])
    : [];
  const flowIssues = [...blockingIssues, ...configurationIssues];
  function updateDataFieldTemplate(template: ProcessStepTemplate) {
    setStepTemplates((items) => items.map((item) => item.id === template.id ? template : item));
    setNodes((items) => items.map((node) => isStepNode(node) && node.data.stepRef.processStepTemplateId === template.id
      ? { ...node, data: { ...node.data, stepTemplate: template } } : node));
  }

  const saving = Boolean(busyAction || drafts.saving);
  const hasUnsavedRecipeChanges = drafts.changedRecipeSteps.size > 0;
  const progressStatus = topologyLocked ? "View only" : saving ? "Saving…"
    : hasUnsavedRecipeChanges ? "Unsaved recipe changes. Save the flow to write them to the database."
    : drafts.dirty ? "Unsaved changes"
    : drafts.lastSavedAt ? "Draft saved · Flow not yet created"
    : target ? `Saved flow · revision ${target.revision}`
    : "Not saved";
  const flowName = drafts.active?.name || metadata.name.trim() || "Untitled flow";

  if (unavailableDraft) return (
    <main className="flex min-h-screen items-center justify-center bg-background px-5 text-foreground">
      <section className="w-full max-w-md rounded-md border bg-white p-6 shadow-sm">
        <h1 className="text-lg font-semibold">Draft unavailable</h1>
        <p role="alert" className="mt-2 text-sm text-muted-foreground">This draft could not be opened. It may have been deleted.</p>
        <Button type="button" className="mt-5" onClick={() => router.push("/")}>Home</Button>
      </section>
    </main>
  );

  return (
    <main className="flex min-h-screen flex-col bg-background text-foreground lg:h-screen lg:min-h-[760px] lg:overflow-hidden">
      <EditorShellHeader editor="flow" subtitle={flowName}
        busy={busyAction !== null || drafts.busy}
        sourceDisabled={!hydrated || drafts.busy}
        saveLabel={saveLabel}
        saveDisabled={!canSaveFlow}
        draftControl={isCreatingFlow ? drafts.saveControl : null}
        onHome={() => void navigateHome()}
        onStartFrom={isCreatingFlow ? () => setSourceOpen(true) : undefined}
        onSave={openSaveDialog} />
      <EditorStatusBar progress={progressStatus}
        saving={saving}
        saved={!drafts.dirty && Boolean(drafts.lastSavedAt || target)}
        hasUnsavedRecipeChanges={hasUnsavedRecipeChanges}
        issueCount={flowIssues.length}
        issueKind={blockingIssues.length ? "Flow" : "Configuration"}
        expanded={requirementsOpen}
        onToggle={() => setRequirementsOpen(!requirementsOpen)} />
      {legacyCopyNotice ? <div role="status" className="shrink-0 border-b bg-amber-50 px-5 py-2 text-sm text-amber-900">This legacy link opens the original flow for editing. To create a copy, choose Create Flow on Home and use Start from… there.</div> : null}
      {message || (drafts.error && !sourceOpen) ? <div role={message?.kind === "success" ? "status" : "alert"}
        className={cn("shrink-0 border-b px-5 py-2 text-sm", message?.kind === "success" ? "bg-emerald-50 text-emerald-800" : "bg-destructive/5 text-destructive")}>
        {message?.text ?? drafts.error}
      </div> : null}
      {requirementsOpen && flowIssues.length > 0 ? <div id="flow-save-requirements" className="shrink-0 border-b bg-amber-50 px-5 py-3 text-sm text-amber-900">
        <ul className="max-h-24 list-disc space-y-1 overflow-y-auto pl-5">{flowIssues.map((issue, index) => <li key={`${index}:${issue}`}>{issue}</li>)}</ul>
      </div> : null}

      <section className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[280px_minmax(540px,1fr)_320px] lg:overflow-hidden">
        <aside className="flex min-h-[240px] flex-col border-r bg-white lg:min-h-0">
          <PaletteHeader icon={<Boxes className="h-4 w-4" />} title="Geometry library" />
          {templateLibraryGenerators.length > 0 ? (
            <div className="space-y-2 border-b p-3">
              <div className="text-xs font-semibold uppercase text-muted-foreground">Generators</div>
              {templateLibraryGenerators.map((definition) => (
                <Button
                  key={`${definition.id}@${definition.version}`}
                  type="button"
                  variant="outline"
                  className="w-full justify-start"
                  disabled={editingLocked}
                  onClick={() => setGeneratorEditor(definition)}
                >
                  {definition.label}
                </Button>
              ))}
            </div>
          ) : null}
          <div className="h-[240px] min-h-0 overflow-y-auto p-3 lg:h-auto lg:flex-1">
            <CategoryLibraryBrowser
              items={geometries}
              path={geometryCategoryPath}
              search={geometrySearch}
              searchPlaceholder="Search geometry"
              emptyLabel="No geometry entities from API."
              noSearchResultsLabel="No geometry matched the search."
              noCategoryItemsLabel="No geometry in this category."
              getSearchText={geometrySearchText}
              itemKey={(geometry) => geometry.id}
              renderItem={(geometry, { showCategoryPath }) => (
                <GeometryPaletteItem
                  geometry={geometry}
                  showCategoryPath={showCategoryPath}
                  disabled={editingLocked}
                  onAdd={() => addFlowInput({
                    geometry,
                    binding: { kind: "catalog", geometryId: geometry.id },
                  })}
                />
              )}
              onPathChange={setGeometryCategoryPath}
              onSearchChange={setGeometrySearch}
            />
          </div>
        </aside>

        <ProcessFlowGraph
          containerRef={graphContainer}
          mode={editingLocked ? "view" : "edit"}
          interactionKey={`${graphInteractionKey}:${drafts.saving}`}
          nodes={displayNodes}
          edges={displayEdges}
          className="min-h-[560px] lg:min-h-0"
          edgesReconnectable
          reconnectRadius={12}
          topRightOverlay={
            <Button
              type="button"
              variant="outline"
              className="bg-white shadow-sm"
              disabled={nodes.length === 0 || busyAction !== null}
              onClick={arrangeFlow}
            >
              <LayoutGrid />
              Arrange
            </Button>
          }
          defaultEdgeOptions={{ markerEnd: { type: MarkerType.ArrowClosed } }}
          onNodesChange={handleNodesChange}
          onEdgesChange={handleEdgesChange}
          onConnect={handleConnect}
          onReconnect={handleReconnect}
          isValidConnection={(connection) => validConnection(connection, nodes, edges)}
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onNodeClick={(_, node) => {
            if (savingRef.current) return;
            setSelectedNodeId(node.id);
            if (topologyLocked && isFlowInputNode(node)) setEditingNodeId(node.id);
          }}
          onNodeDoubleClick={(_, node) => {
            if (savingRef.current || drafts.saving) return;
            setSelectedNodeId(node.id);
            setEditingNodeId(node.id);
          }}
          onMoveEnd={(_, viewport) => { if (!topologyLocked && !savingRef.current) setDraftViewport(viewport); }}
          onPaneClick={() => { if (!savingRef.current) setSelectedNodeId(null); }}
          emptyState={
            nodes.length === 0 ? (
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <div className="flex flex-col items-center gap-2 text-center text-sm text-muted-foreground">
                  <Workflow className="h-7 w-7" />
                  <span>Empty flow</span>
                </div>
              </div>
            ) : null
          }
        />

        <aside className="min-h-[280px] border-l bg-white lg:min-h-0">
          <PaletteHeader
            icon={<FileJson className="h-4 w-4" />}
            title="Process step templates"
          />
          <div className="h-[280px] overflow-y-auto p-3 lg:h-[calc(100%-49px)]">
            <StepTemplatePreviewProvider>
              <CategoryLibraryBrowser
                items={stepTemplates}
                path={stepCategoryPath}
                search={stepSearch}
                searchPlaceholder="Search step templates"
                emptyLabel="No process step templates from API."
                noSearchResultsLabel="No process step templates matched the search."
                noCategoryItemsLabel="No process step templates in this category."
                getSearchText={(template) =>
                  [template.name, template.id, template.category, template.program].join(" ")
                }
                itemKey={(template) => template.id}
                renderItem={(template, { showCategoryPath }) => (
                  <StepTemplatePaletteItem
                    template={template}
                    showCategoryPath={showCategoryPath}
                    disabled={editingLocked || !isTemplateEnabled(template)}
                    onAdd={() => addStepTemplate(template)}
                  />
                )}
                onPathChange={setStepCategoryPath}
                onSearchChange={setStepSearch}
              />
            </StepTemplatePreviewProvider>
          </div>
        </aside>
      </section>

      {isCreatingFlow && sourceOpen ? <FlowSourceDialog flows={flows} drafts={drafts}
        onUseFlow={(id) => loadFlowSource(id, "start-from")} onClose={() => setSourceOpen(false)} /> : null}
      {drafts.dialogs}

      {editingNode && isFlowInputNode(editingNode) ? (
        <GeometryInputEditorDialog readOnly={topologyLocked} key={editingNode.id} flowInput={editingNode.data.definition}
          initialBinding={configuration.inputBindings[editingNode.data.definition.flowInputId]}
          geometries={geometries} generatorDefinitions={generatorDefinitions}
          outgoingCount={edges.filter((edge) => edge.source === editingNode.id).length}
          onApply={(edit) => applyInputEdit(editingNode, edit)}
          onPreview={(edit) => openFlowInputPreview(editingNode, edit)}
          onDelete={() => deleteNode(editingNode.id)} onClose={() => setEditingNodeId(null)} />
      ) : editingNode && isStepNode(editingNode) ? (
        <StepEditorDialog fieldSource={target ? { flowId: target.flowId } : drafts.active ? { draftId: drafts.active.id } : undefined} key={editingNode.id} stepRef={editingNode.data.stepRef} template={editingNode.data.stepTemplate} topologyLocked={topologyLocked}
          saveLabel={saveLabel} canSaveDraft={isCreatingFlow} hasUnsavedRecipeChanges={drafts.changedRecipeSteps.has(editingNode.data.stepRef.stepRefId)}
          recipeDataEdits={recipeDataEdits} onTemplateUpdated={updateDataFieldTemplate}
          initialRecipeId={deepLinkedRecipe?.stepId === editingNode.data.stepRef.stepRefId ? deepLinkedRecipe.recipeId : editingRecipeIds[editingNode.data.stepRef.stepRefId]}
          configuration={configuration.stepConfigurations[editingNode.data.stepRef.stepRefId]} onClose={() => { setEditingNodeId(null); setDeepLinkedRecipe(null); }}
          onStepLabelChange={(label) => updateStepLabel(editingNode, label)}
          onStepConfigurationChange={(value, dataEdit) => changeStepConfiguration(editingNode.data.stepRef.stepRefId, value, dataEdit)}
          stepPreviewAvailability={editingStepPreviewAvailability ?? { ok: false, reason: "Preview is unavailable." }}
          onPreviewStep={() => openStepPreview(editingNode)} onDelete={() => deleteNode(editingNode.id)} />
      ) : null}

      {saveDialogMode ? (
        <SaveInformationDialog
          blockingIssues={blockingIssues}
          configurationIssues={configurationIssues}
          metadata={{ ...metadata, owner: target ? savedFlow?.owner ?? metadata.owner : user?.preferredUsername ?? "" }}
          hasTarget={Boolean(target)}
          conflict={conflict}
          onReload={() => { if (target) void loadFlowSource(target.flowId, "edit").catch((error) => setSaveDialogError(String(error))); }}
          error={saveDialogError}
          submitting={busyAction !== null}
          onChange={updateMetadata}
          onClose={closeSaveDialog}
          onSubmit={saveFlow}
        />
      ) : null}

      {generatorEditor ? (
        <GeometryGeneratorDialogLauncher
          definition={generatorEditor}
          onClose={() => setGeneratorEditor(null)}
          onDefine={(result) => {
            addFlowInput({
              geometry: {
                id: `generator:${result.binding.generatorId}`,
                category: result.geometry.category ?? "",
              },
              binding: result.binding,
              suggestedName: result.suggestedFlowInputName,
              inputLabel: generatorEditor.label,
            });
            setGeneratorEditor(null);
          }}
        />
      ) : null}

      {preview ? (
        <GeometryPreviewPanel allowJsonExport={!topologyLocked}
          preview={preview}
          onClose={() => setPreview(null)}
          onFileExportJobCreated={registerJob}
        />
      ) : null}
    </main>
  );
}

function PaletteHeader({
  icon,
  title,
}: {
  icon: React.ReactNode;
  title: string;
}) {
  return (
    <div className="flex h-12 items-center gap-2 border-b px-3 text-sm font-semibold">
      {icon}
      {title}
    </div>
  );
}

function GeometryPaletteItem({
  geometry,
  showCategoryPath = false,
  disabled,
  onAdd,
}: {
  geometry: GeometryEntity;
  showCategoryPath?: boolean;
  disabled: boolean;
  onAdd: () => void;
}) {
  const dragged = React.useRef(false);
  return (
    <button
      type="button"
      draggable={!disabled}
      disabled={disabled}
      onPointerDown={() => { dragged.current = false; }}
      onDragStart={(event) => {
        if (disabled) return;
        dragged.current = true;
        event.dataTransfer.setData(GEOMETRY_DRAG_TYPE, geometry.id);
        event.dataTransfer.effectAllowed = "copy";
      }}
      onClick={(event) => {
        if (!disabled && (!dragged.current || event.detail === 0)) onAdd();
      }}
      className={cn(
        "w-full rounded-md border bg-white p-3 text-left text-sm shadow-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        disabled
          ? "cursor-not-allowed opacity-50"
          : "cursor-grab hover:border-primary/60 hover:bg-muted/20 active:cursor-grabbing",
      )}
    >
      <div className="flex items-start gap-2">
        <Box className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <GeometryCardDetails
          geometry={geometry}
          categoryPath={showCategoryPath ? formatCategoryPath(geometry.category) : null}
        />
      </div>
    </button>
  );
}

function StepTemplatePaletteItem({
  template,
  showCategoryPath = false,
  disabled,
  onAdd,
}: {
  template: ProcessStepTemplate;
  showCategoryPath?: boolean;
  disabled: boolean;
  onAdd: () => void;
}) {
  const dragged = React.useRef(false);
  return (
    <StepTemplateHoverPreview template={template} disabled={disabled}>
      {({ triggerProps, closePreview }) => (
        <button
          type="button"
          {...triggerProps}
          draggable={!disabled}
          disabled={disabled}
          onPointerDown={() => { dragged.current = false; }}
          onDragStart={(event) => {
            closePreview();
            if (disabled) return;
            dragged.current = true;
            event.dataTransfer.setData(STEP_TEMPLATE_DRAG_TYPE, template.id);
            event.dataTransfer.effectAllowed = "copy";
          }}
          onClick={(event) => {
            closePreview();
            if (!disabled && (!dragged.current || event.detail === 0)) onAdd();
          }}
          className="w-full rounded-md border bg-white p-3 text-left text-sm shadow-sm transition hover:border-primary/60 hover:bg-muted/20 disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50"
        >
          <div className="font-medium leading-snug">{template.name}</div>
          {showCategoryPath ? (
            <div className="mt-0.5 truncate text-[11px] text-muted-foreground">
              {formatCategoryPath(template.category)}
            </div>
          ) : null}
          <div className="mt-1 text-xs text-muted-foreground">
            {template.version} / {template.parameterDefinitions.length} parameters
          </div>
          <div className="mt-2 flex flex-wrap gap-1">
            <Badge variant="outline">{template.inputPorts.length} geometry inputs</Badge>
            {!isTemplateEnabled(template) ? <Badge variant="outline">Disabled</Badge> : null}
          </div>
        </button>
      )}
    </StepTemplateHoverPreview>
  );
}

function buildDefinition(nodes: FlowNode[], edges: FlowEdge[]): FlowDefinition {
  return {
    flowInputs: nodes.filter(isFlowInputNode).map((node) => structuredClone(node.data.definition)),
    stepRefs: nodes.filter(isStepNode).map((node) => structuredClone(node.data.stepRef)),
    flowEdges: edges.flatMap((edge) => {
      const sourceNode = nodes.find((node) => node.id === edge.source);
      const targetNode = nodes.find((node): node is StepNode => node.id === edge.target && isStepNode(node));
      if (!sourceNode || !targetNode || !edge.targetHandle) return [];
      const source = isFlowInputNode(sourceNode)
        ? {
            kind: "flowInput" as const,
            flowInputId: sourceNode.data.definition.flowInputId,
          }
        : {
            kind: "stepOutput" as const,
            stepRefId: sourceNode.data.stepRef.stepRefId,
            outputPortId: edge.sourceHandle ?? "result_geometry",
          };
      return [
        {
          edgeId: edge.id,
          source,
          target: {
            stepRefId: targetNode.data.stepRef.stepRefId,
            inputPortId: edge.targetHandle,
          },
        } satisfies SavedFlowEdge,
      ];
    }),
  };
}

function graphFromDefinition(
  template: FlowDefinition,
  stepTemplates: ProcessStepTemplate[],
): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const layout = computeTemplateLayout(template, stepTemplates);
  const stepTemplatesById = new Map(stepTemplates.map((item) => [item.id, item]));
  const flowInputNodeById = new Map<string, FlowInputNode>();
  const stepNodeById = new Map<string, StepNode>();

  template.flowInputs.forEach((definition) => {
    const clonedDefinition = clone(definition);
    flowInputNodeById.set(definition.flowInputId, {
      id: internalId("flow-input"),
      type: "flowInput",
      position: layout.flowInputPositions.get(definition.flowInputId) ?? { x: 40, y: 120 },
      data: { nodeKind: "flowInput", definition: clonedDefinition },
    });
  });
  template.stepRefs.forEach((stepRef) => {
    const stepTemplate = stepTemplatesById.get(stepRef.processStepTemplateId);
    if (!stepTemplate) return;
    stepNodeById.set(stepRef.stepRefId, {
      id: internalId("step"),
      type: "processStep",
      position: layout.stepPositions.get(stepRef.stepRefId) ?? { x: 360, y: 120 },
      data: {
        nodeKind: "processStep",
        stepRef: clone(stepRef),
        stepTemplate,
      },
    });
  });
  const nodes: FlowNode[] = [...flowInputNodeById.values(), ...stepNodeById.values()];
  const edges: FlowEdge[] = template.flowEdges.flatMap((edge) => {
    const sourceNode =
      edge.source.kind === "flowInput"
        ? flowInputNodeById.get(edge.source.flowInputId)
        : stepNodeById.get(edge.source.stepRefId);
    const targetNode = stepNodeById.get(edge.target.stepRefId);
    if (!sourceNode || !targetNode) return [];
    return [
      {
        id: edge.edgeId,
        type: "dataFlow",
        source: sourceNode.id,
        target: targetNode.id,
        sourceHandle:
          edge.source.kind === "flowInput" ? "out" : edge.source.outputPortId,
        targetHandle: edge.target.inputPortId,
        markerEnd: { type: MarkerType.ArrowClosed },
        data: emptyEdgeData(),
      },
    ];
  });
  return { nodes, edges };
}

function analyzeDefinition(
  template: FlowDefinition,
  stepTemplates: ProcessStepTemplate[],
): FlowAnalysis {
  const missingPortKeys = new Set<string>();
  if (template.flowInputs.length === 0) {
    return { error: "Add at least one geometry input.", missingPortKeys, hasCycle: false };
  }
  if (template.stepRefs.length === 0) {
    return { error: "Add at least one process step.", missingPortKeys, hasCycle: false };
  }
  const inputIdError = uniqueIdentifierError(
    template.flowInputs.map((input) => input.flowInputId),
    "Geometry input",
  );
  if (inputIdError) return { error: inputIdError, missingPortKeys, hasCycle: false };
  if (template.flowInputs.some((input) => !input.name.trim())) {
    return { error: "Every geometry input needs a name.", missingPortKeys, hasCycle: false };
  }
  const stepIdError = uniqueIdentifierError(
    template.stepRefs.map((step) => step.stepRefId),
    "Step reference",
  );
  if (stepIdError) return { error: stepIdError, missingPortKeys, hasCycle: false };

  const stepTemplateById = new Map(stepTemplates.map((item) => [item.id, item]));
  const incoming = new Set<string>();
  const outputSources = new Set<string>();
  for (const edge of template.flowEdges) {
    const targetKey = `${edge.target.stepRefId}:${edge.target.inputPortId}`;
    if (incoming.has(targetKey)) {
      return { error: `Input port ${targetKey} has multiple sources.`, missingPortKeys, hasCycle: false };
    }
    incoming.add(targetKey);
    const sourceKey =
      edge.source.kind === "flowInput"
        ? `flowInput:${edge.source.flowInputId}:out`
        : `stepOutput:${edge.source.stepRefId}:${edge.source.outputPortId}`;
    if (outputSources.has(sourceKey)) {
      return { error: `Output port ${sourceKey} has multiple consumers.`, missingPortKeys, hasCycle: false };
    }
    outputSources.add(sourceKey);
  }
  for (const stepRef of template.stepRefs) {
    const stepTemplate = stepTemplateById.get(stepRef.processStepTemplateId);
    if (!stepTemplate) {
      return {
        error: `Process step template ${stepRef.processStepTemplateId} was not found.`,
        missingPortKeys,
        hasCycle: false,
      };
    }
    for (const port of stepTemplate.inputPorts) {
      const key = `${stepRef.stepRefId}:${port.portId}`;
      if (port.required && !incoming.has(key)) missingPortKeys.add(key);
    }
  }
  if (missingPortKeys.size > 0) {
    return {
      error: `Missing source for ${Array.from(missingPortKeys)[0]}.`,
      missingPortKeys,
      hasCycle: false,
    };
  }
  const unusedFlowInput = template.flowInputs.find(
    (input) =>
      !template.flowEdges.some(
        (edge) => edge.source.kind === "flowInput" && edge.source.flowInputId === input.flowInputId,
      ),
  );
  if (unusedFlowInput) {
    return {
      error: `Geometry input ${unusedFlowInput.flowInputId} is not connected.`,
      missingPortKeys,
      hasCycle: false,
    };
  }
  const hasCycle = templateHasCycle(template);
  return {
    error: hasCycle ? "Process flow contains a cycle." : null,
    missingPortKeys,
    hasCycle,
  };
}

function validConnection(
  connection: Connection | FlowEdge,
  nodes: FlowNode[],
  edges: FlowEdge[],
) {
  const sourceNode = nodes.find((node) => node.id === connection.source);
  const targetNode = nodes.find((node) => node.id === connection.target);
  if (!sourceNode || !targetNode || !isStepNode(targetNode)) return false;
  if (sourceNode.id === targetNode.id || !connection.targetHandle) return false;
  if (
    !targetNode.data.stepTemplate.inputPorts.some(
      (port) => port.portId === connection.targetHandle,
    )
  ) {
    return false;
  }
  const remainingEdges = withoutConnectionConflicts(edges, connection);
  if (isStepNode(sourceNode) && pathExists(targetNode.id, sourceNode.id, remainingEdges)) {
    return false;
  }
  return true;
}

function withoutConnectionConflicts(
  edges: FlowEdge[],
  connection: Connection | FlowEdge,
) {
  return edges.filter(
    (edge) =>
      !sameSourceHandle(edge, connection) && !sameTargetHandle(edge, connection),
  );
}

function sameConnection(left: Connection | FlowEdge, right: Connection | FlowEdge) {
  return sameSourceHandle(left, right) && sameTargetHandle(left, right);
}

function sameSourceHandle(left: Connection | FlowEdge, right: Connection | FlowEdge) {
  return (
    left.source === right.source &&
    (left.sourceHandle ?? "result_geometry") ===
      (right.sourceHandle ?? "result_geometry")
  );
}

function sameTargetHandle(left: Connection | FlowEdge, right: Connection | FlowEdge) {
  return (
    left.target === right.target && left.targetHandle === right.targetHandle
  );
}

function previewAvailabilityFromReadiness(
  readiness: ConfigurationReadiness,
): PreviewAvailability {
  return readiness.status === "ready"
    ? { ok: true }
    : { ok: false, reason: readiness.reason };
}

function templateHasCycle(template: FlowDefinition) {
  const adjacency = new Map<string, string[]>();
  template.flowEdges.forEach((edge) => {
    if (edge.source.kind !== "stepOutput") return;
    adjacency.set(edge.source.stepRefId, [
      ...(adjacency.get(edge.source.stepRefId) ?? []),
      edge.target.stepRefId,
    ]);
  });
  const visiting = new Set<string>();
  const visited = new Set<string>();
  function visit(stepRefId: string): boolean {
    if (visiting.has(stepRefId)) return true;
    if (visited.has(stepRefId)) return false;
    visiting.add(stepRefId);
    if ((adjacency.get(stepRefId) ?? []).some(visit)) return true;
    visiting.delete(stepRefId);
    visited.add(stepRefId);
    return false;
  }
  return template.stepRefs.some((ref) => visit(ref.stepRefId));
}

function pathExists(sourceId: string, targetId: string, edges: FlowEdge[]) {
  const adjacency = new Map<string, string[]>();
  edges.forEach((edge) => {
    adjacency.set(edge.source, [...(adjacency.get(edge.source) ?? []), edge.target]);
  });
  const visited = new Set<string>();
  const pending = [sourceId];
  while (pending.length > 0) {
    const current = pending.pop()!;
    if (current === targetId) return true;
    if (visited.has(current)) continue;
    visited.add(current);
    pending.push(...(adjacency.get(current) ?? []));
  }
  return false;
}

function emptyEdgeData(): ProcessFlowGraphEdgeData {
  return {
    sourceKind: "flowInput",
    targetStepRefId: "",
    targetInputPortId: "",
    slotLabel: "Input",
    sourceLabel: "Source",
  };
}

function getEdgeSourceKind(edge: FlowEdge, nodes: FlowNode[]) {
  const source = nodes.find((node) => node.id === edge.source);
  return source && isStepNode(source) ? "stepOutput" : "flowInput";
}

function newMetadata(): FlowMetadata {
  return {
    name: "",
    version: "V0.0.0",
    description: "",
    owner: "",
  };
}

function emptyConfiguration(): FlowConfiguration {
  return { inputBindings: {}, stepConfigurations: {} };
}

function isFlowInputNode(node: FlowNode): node is FlowInputNode {
  return node.type === "flowInput" && node.data.nodeKind === "flowInput";
}

function isStepNode(node: FlowNode): node is StepNode {
  return node.type === "processStep" && node.data.nodeKind === "processStep";
}

function stepLabel(node: StepNode) {
  return stepLabelFromRef(node.data.stepRef, node.data.stepTemplate);
}

function stepLabelFromRef(ref: StepRef, template: ProcessStepTemplate) {
  return normalizeStepLabel(ref.stepLabel, template.name);
}

function uniqueIdentifierError(ids: string[], label: string) {
  const seen = new Set<string>();
  for (const id of ids) {
    if (!id.trim()) return `${label} id is required.`;
    if (!validIdentifier(id)) return `${label} id ${id} contains unsupported characters.`;
    if (seen.has(id)) return `${label} id ${id} is duplicated.`;
    seen.add(id);
  }
  return null;
}

function validIdentifier(value: string) {
  return /^[A-Za-z][A-Za-z0-9_.-]*$/.test(value);
}

function validateFlowSaveInformation(
  metadata: FlowMetadata,
) {
  const requiredFields: Array<[string, string]> = [
    ["Flow name", metadata.name],
    ["Version", metadata.version],
  ];
  const missingField = requiredFields.find(([, value]) => !value.trim());
  if (missingField) return `${missingField[0]} is required.`;
  return null;
}

function slugId(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function nextId(base: string, used: Set<string>) {
  const normalized = validIdentifier(base) ? base : "item";
  if (!used.has(normalized)) return normalized;
  let index = 2;
  while (used.has(`${normalized}_${index}`)) index += 1;
  return `${normalized}_${index}`;
}

function internalId(prefix: string) {
  return `${prefix}:${globalThis.crypto.randomUUID()}`;
}
