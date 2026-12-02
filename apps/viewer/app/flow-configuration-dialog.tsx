"use client";

import * as React from "react";

import { FlowMembersContent } from "@/components/flow-members/flow-members-dialog";
import { EditorDialog } from "@/components/process-flow-save/editor-dialog";
import { FamilySelect } from "@/components/process-flow-save/family-select";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiRequestError, getProcessFlow, updateProcessFlowFamily } from "@/lib/process-flow-api";
import type { ProcessFlow } from "@/lib/process-flow/types";

type FamilyFeedback = { kind: "saved" } | { kind: "error"; message: string; reload: boolean };

export function FlowConfigurationDialog({ flow, onClose, onFlowChange, returnFocus }: {
  flow: ProcessFlow;
  onClose: () => void;
  onFlowChange: (next: ProcessFlow | null) => void;
  returnFocus: React.RefObject<HTMLElement>;
}) {
  const [tab, setTab] = React.useState("family");
  const [family, setFamily] = React.useState(flow.family ?? null);
  const [pending, setPending] = React.useState<"saving" | "reloading" | null>(null);
  const [feedback, setFeedback] = React.useState<FamilyFeedback>();
  const needsReload = feedback?.kind === "error" && feedback.reload;
  const unchanged = family === (flow.family ?? null);

  async function saveFamily(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (unchanged || pending || needsReload) return;
    setPending("saving");
    setFeedback(undefined);
    try {
      const updated = await updateProcessFlowFamily(flow.id, flow.revision, family);
      setFamily(updated.family ?? null);
      onFlowChange(updated);
      setFeedback({ kind: "saved" });
    } catch (error) {
      setFeedback({
        kind: "error",
        message: error instanceof Error ? error.message : "Unable to save Family.",
        reload: error instanceof ApiRequestError && [403, 404, 409].includes(error.status),
      });
    } finally {
      setPending(null);
    }
  }

  async function reloadFlow() {
    setPending("reloading");
    try {
      const updated = await getProcessFlow(flow.id, { cache: "no-store" });
      setFamily(updated.family ?? null);
      onFlowChange(updated);
      setFeedback(undefined);
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 404) {
        onFlowChange(null);
      } else {
        setFeedback({
          kind: "error",
          message: error instanceof Error ? error.message : "Unable to reload flow.",
          reload: true,
        });
      }
    } finally {
      setPending(null);
    }
  }

  const familyForm = (
    <form onSubmit={saveFamily} className="space-y-4 p-4 sm:p-5">
      {!flow.canManageMembers && <h3 className="sr-only" data-autofocus tabIndex={-1}>Family</h3>}
      <FamilySelect value={family} disabled={pending !== null || needsReload} onChange={(value) => {
        setFamily(value);
        setFeedback(undefined);
      }} />
      {feedback?.kind === "error" && <p role="alert" className="text-sm text-destructive">{feedback.message}</p>}
      {feedback?.kind === "saved" && <p role="status" className="text-sm text-muted-foreground">Family saved.</p>}
      <div className="flex flex-wrap gap-2">
        {needsReload && <Button type="button" variant="outline" disabled={pending !== null} onClick={() => void reloadFlow()}>
          {pending === "reloading" ? "Reloading…" : "Reload flow"}
        </Button>}
        <Button type="submit" disabled={unchanged || pending !== null || needsReload}>
          {pending === "saving" ? "Saving…" : "Save Family"}
        </Button>
      </div>
    </form>
  );

  function renderDialog(permissions?: React.ReactNode, membersBusy = false) {
    const busy = pending !== null || membersBusy;
    return (
      <EditorDialog title={`Configuration · ${flow.name}`} description={`Owner: ${flow.owner}`}
        className="max-w-3xl [&>header]:[overflow-wrap:anywhere]" busy={busy} onClose={onClose} returnFocus={returnFocus}>
        {flow.canManageMembers ? (
          <Tabs value={tab} onValueChange={(value) => { if (!busy) setTab(value); }}
            className="flex min-h-0 flex-col">
            <div className="shrink-0 px-4 pt-3 sm:px-5">
              <TabsList aria-label="Flow configuration" className="h-auto">
                <TabsTrigger value="family" data-autofocus disabled={busy && tab !== "family"} className="min-h-11 sm:min-h-9">Family</TabsTrigger>
                <TabsTrigger value="permissions" disabled={busy && tab !== "permissions"} className="min-h-11 sm:min-h-9">Permissions</TabsTrigger>
              </TabsList>
            </div>
            <TabsContent value="family" forceMount hidden={tab !== "family"} className="mt-0 min-h-0 overflow-y-auto">
              {familyForm}
            </TabsContent>
            <TabsContent value="permissions" className="mt-0 min-h-0 overflow-y-auto">
              {tab === "permissions" && permissions}
            </TabsContent>
          </Tabs>
        ) : <div className="min-h-0 overflow-y-auto">{familyForm}</div>}
      </EditorDialog>
    );
  }

  if (flow.canManageMembers) {
    return <FlowMembersContent flowId={flow.id} active={tab === "permissions"}>{renderDialog}</FlowMembersContent>;
  }
  return renderDialog();
}
