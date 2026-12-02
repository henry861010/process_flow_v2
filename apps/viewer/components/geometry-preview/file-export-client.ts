import { apiFetch } from "@/lib/process-flow-api";

const CLIENT_ID_STORAGE_KEY = "process-flow:export-client-id";
const LEGACY_CLIENT_ID_STORAGE_KEY = "process-flow:cdb-export-client-id";
let sessionClientId: string | undefined;

export type FileExportKind = "cdb" | "json";

export type SymmetryMode =
  | "full"
  | "upper_half"
  | "right_half"
  | "upper_right_quarter";

export type MeshControlReference = {
  kind: string;
  key?: string;
  id?: string;
};

export type CoordinateMode = "reference" | "absolute";
export type RegionMeshingMode = "grid" | "adapter";
export type ReferenceLocation<A extends "x" | "y" | "z"> = {
  anchor: `${A}_min` | `${A}_max`;
  offset: number;
};
export type MeshControlLocation<A extends "x" | "y" | "z", M extends CoordinateMode = CoordinateMode> =
  M extends "reference" ? ReferenceLocation<A> : number;
export type MeshControlZLocation = MeshControlLocation<"z">;
export type BoxRegion<M extends CoordinateMode = CoordinateMode> = {
  type: "box";
  min: { x: MeshControlLocation<"x", M>; y: MeshControlLocation<"y", M>; z: MeshControlLocation<"z", M> };
  max: { x: MeshControlLocation<"x", M>; y: MeshControlLocation<"y", M>; z: MeshControlLocation<"z", M> };
};
export type PolygonRegion<M extends CoordinateMode = CoordinateMode> = {
  type: "polygon";
  loops: Array<Array<{ x: MeshControlLocation<"x", M>; y: MeshControlLocation<"y", M> }>>;
  startZ: MeshControlLocation<"z", M>;
  endZ: MeshControlLocation<"z", M>;
};
export type MeshControlRegion<M extends CoordinateMode = CoordinateMode> = BoxRegion<M> | PolygonRegion<M>;
export type MeshControlPayload<M extends CoordinateMode> =
  | { method: "3D_REGION"; label: string; elementSize: number; region: MeshControlRegion<M> }
  | {
      method: "Z_SECTION_AVG" | "Z_SECTION_TOP" | "Z_SECTION_BOT" | "Z_SECTION_CENTER";
      label: string;
      elementSize: number;
      startZ: MeshControlLocation<"z", M>;
      endZ: MeshControlLocation<"z", M>;
    }
  | { method: "Z_POINT"; label: string; z: MeshControlLocation<"z", M> };
export type MeshControlEntry =
  | ({ coordinateMode: "reference"; reference: MeshControlReference } & MeshControlPayload<"reference">)
  | ({ coordinateMode: "absolute"; reference?: never } & MeshControlPayload<"absolute">);

export type MeshControlConfiguration = {
  schemaVersion: "1.0.0";
  unitSystem: "um";
  mesher: "process_flow_2_5d";
  globalElementSize: number;
  symmetry: SymmetryMode;
  regionMeshing?: RegionMeshingMode;
  geometryTolerance?: number;
  controls: MeshControlEntry[];
};

export type MeshControlSetDefinition = {
  id: string;
  version: string;
  label: string;
  description: string;
};

export type MeshControlSetRuleDetail = {
  label: string;
  // Optional for drafts saved before resolved summaries included these fields.
  method?: MeshControlEntry["method"];
  elementSize?: number | null;
  status: "applied" | "omitted";
  startZ: number;
  endZ: number;
  sourceIds: string[];
  resolvedRegions?: Array<{
    sourceId?: string | null;
    bounds: { xMin: number; xMax: number; yMin: number; yMax: number; zMin: number; zMax: number };
  }> | null;
};

export type MeshControlSetApplyResponse = {
  setId: string;
  setVersion: string;
  geometryHash: string;
  meshControl: MeshControlConfiguration;
  details: MeshControlSetRuleDetail[];
};

export function listMeshControlSets(signal?: AbortSignal) {
  return apiFetch<MeshControlSetDefinition[]>("/api/mesh-control-sets", { signal });
}

export function applyMeshControlSet(
  setId: string,
  geometryStructure: unknown,
  signal?: AbortSignal,
) {
  return apiFetch<MeshControlSetApplyResponse>(
    `/api/mesh-control-sets/${encodeURIComponent(setId)}/apply`,
    {
      method: "POST",
      body: JSON.stringify({ geometryStructure }),
      signal,
    },
  );
}

export type FileExportStatus =
  | "queued"
  | "running"
  | "success"
  | "failed"
  | "canceling"
  | "canceled";

export type FileExportStage =
  | "preparing"
  | "validating"
  | "analyzing_geometry"
  | "building_2d_mesh"
  | "building_3d_mesh"
  | "writing_output"
  | "finalizing";

export type FileExportProgress = {
  stage: FileExportStage;
  current: number | null;
  total: number | null;
  unit: "features" | "layers" | "bodies" | "records" | null;
  message: string | null;
  stageStartedAt: string;
  updatedAt: string;
};

export type FileExportJob = {
  jobId: string;
  clientId: string;
  kind: FileExportKind;
  status: FileExportStatus;
  sourceLabel: string | null;
  outputPath: string;
  geometryOutputPath: string | null;
  meshControlOutputPath: string | null;
  logPath: string;
  meshControl: MeshControlConfiguration | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  durationSeconds: number | null;
  runElapsedSeconds: number | null;
  queuePosition: number | null;
  progress: FileExportProgress | null;
  nodeCount: number | null;
  elementCount: number | null;
  componentCount: number | null;
  message: string | null;
  warning: string | null;
};

export type CreateFileExportJobRequest = {
  previewSessionId?: string;
  analyticsContext?: import("./geometry-preview-client").AnalyticsContext;
  clientId: string;
  kind: FileExportKind;
  outputPath: string;
  sourceLabel?: string | null;
  geometryStructure?: unknown;
  geometryEntityJson?: unknown;
  meshControl?: MeshControlConfiguration | null;
};

export function getFileExportClientId() {
  if (typeof window === "undefined") {
    return "server";
  }

  try {
    const existing =
      window.localStorage.getItem(CLIENT_ID_STORAGE_KEY) ||
      window.localStorage.getItem(LEGACY_CLIENT_ID_STORAGE_KEY);
    sessionClientId = existing || sessionClientId || newFileExportClientId();
    window.localStorage.setItem(CLIENT_ID_STORAGE_KEY, sessionClientId);
  } catch {
    // Exporting must remain possible when browser storage is blocked or full.
    sessionClientId ??= newFileExportClientId();
  }
  return sessionClientId;
}

function newFileExportClientId() {
  return typeof window.crypto?.randomUUID === "function"
    ? window.crypto.randomUUID()
    : `client-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export async function createFileExportJob(
  request: CreateFileExportJobRequest,
): Promise<FileExportJob> {
  const response = await apiFetch<{ job: FileExportJob }>(
    "/api/geometry-preview/export-jobs",
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
  return response.job;
}

export async function listFileExportJobs(
  clientId: string,
): Promise<FileExportJob[]> {
  const response = await apiFetch<{ jobs: FileExportJob[] }>(
    `/api/export-jobs?clientId=${encodeURIComponent(clientId)}`,
  );
  return response.jobs;
}

export async function cancelFileExportJob({
  clientId,
  jobId,
}: {
  clientId: string;
  jobId: string;
}): Promise<FileExportJob> {
  const response = await apiFetch<{ job: FileExportJob }>(
    `/api/export-jobs/${encodeURIComponent(jobId)}/cancel`,
    {
      method: "POST",
      body: JSON.stringify({ clientId }),
    },
  );
  return response.job;
}
