"use client";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { FamilySelect } from "./family-select";
import { EditorDialog } from "./editor-dialog";
import type { EditorMetadata } from "@/lib/process-flow/types";
export type FlowSaveInformation = EditorMetadata;

export function SaveInformationDialog({ hasTarget, metadata, onChange,
  blockingIssues, configurationIssues, error, conflict, submitting, onReload, onClose, onSubmit }: {
  hasTarget: boolean;
  metadata: EditorMetadata; onChange: (patch: Partial<EditorMetadata>) => void;
  blockingIssues: string[]; configurationIssues: string[]; error: string | null; conflict: boolean;
  submitting: boolean; onReload: () => void; onClose: () => void; onSubmit: () => void;
}) {
  const invalid = !metadata.name.trim() || !metadata.version.trim();
  const actionLabel = hasTarget ? "Update flow" : "Create flow";
  return <EditorDialog title={hasTarget ? actionLabel : "Save flow"} description="Save the topology, geometry bindings and every recipe candidate."
    busy={submitting} onClose={onClose} footer={<>
      {conflict && hasTarget ? <Button variant="outline" onClick={onReload} disabled={submitting}>Reload saved flow</Button> : null}
      <Button variant="outline" disabled={submitting} onClick={onClose}>Cancel</Button>
      <Button disabled={submitting || invalid || blockingIssues.length > 0} onClick={onSubmit}>
        {submitting ? "Saving…" : actionLabel}
      </Button></>}>
    <div className="space-y-4 overflow-y-auto p-5">
      {(["name", "version", "family", "owner", "description"] as const).map((key) => key === "family"
        ? <FamilySelect key={key} value={metadata.family} disabled={submitting} onChange={(family) => onChange({ family })} />
        : <label key={key} className="block text-sm font-medium">
        <span className="capitalize">{key}</span>{key === "name" || key === "version" ? " *" : ""}
        {key === "owner" ? <input readOnly className="mt-1 block h-9 w-full rounded-md border bg-muted px-3" value={metadata.owner || "Company account unavailable"} /> : key === "description" ? <textarea className="mt-1 min-h-20 w-full rounded-md border bg-white p-2" value={metadata[key]} disabled={submitting} onChange={(e) => onChange({ [key]: e.target.value })} /> :
          <input className="mt-1 h-9 w-full rounded-md border bg-white px-3" value={metadata[key]} disabled={submitting} onChange={(e) => onChange({ [key]: e.target.value })} />}
      </label>)}
      {blockingIssues.length ? <ul role="alert" className="list-disc pl-5 text-sm text-destructive">{blockingIssues.map((issue) => <li key={issue}>{issue}</li>)}</ul> : null}
      {configurationIssues.length ? <p className="text-sm text-muted-foreground">This flow can be saved. {configurationIssues.length} configuration items still need attention before execution.</p> : null}
      {error ? <p role="alert" className="text-sm text-destructive">{error}{conflict ? " Your edits are preserved. Reload the saved flow to continue." : ""}</p> : null}
    </div>
  </EditorDialog>;
}
