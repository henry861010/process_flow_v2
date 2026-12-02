"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/process-flow-api";
import { useFlowFamilies } from "@/lib/process-flow/use-flow-families";

export function FlowFamilies({ refreshKey, disabled }: { refreshKey: object; disabled: boolean }) {
  const { names, error, loading, refresh } = useFlowFamilies(refreshKey);
  const [name, setName] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [saveError, setSaveError] = React.useState("");
  async function add(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) { setSaveError("Enter a family name."); return; }
    setSaving(true);
    setSaveError("");
    try {
      await apiFetch("/api/flow-families", { method: "POST", body: JSON.stringify({ name }) });
      setName("");
      refresh();
    } catch (cause) {
      setSaveError(cause instanceof Error ? cause.message : "Unable to add family.");
    } finally {
      setSaving(false);
    }
  }
  return <section className="max-w-2xl space-y-4 rounded-md border bg-card p-4 text-sm">
    <h2 className="font-semibold">Flow families</h2>
    <form onSubmit={add} className="flex flex-wrap items-end gap-2">
      <label className="min-w-0 flex-1 font-medium">Family name
        <input className="mt-1 block w-full rounded-md border p-2" value={name} disabled={disabled || saving}
          onChange={(event) => { setName(event.target.value); setSaveError(""); }} />
      </label>
      <Button type="submit" disabled={disabled || saving}>{saving ? "Adding…" : "Add family"}</Button>
    </form>
    {saveError && <p role="alert" className="text-destructive">{saveError}</p>}
    {error ? <p role="alert">{error} <button type="button" className="underline" onClick={refresh}>Retry</button></p>
      : loading ? <p role="status">Loading families…</p>
      : names.length ? <ul aria-label="Flow families">{names.map((family) => <li key={family} className="break-words border-b py-2">{family}</li>)}</ul>
      : <p>No flow families yet.</p>}
  </section>;
}
