"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/process-flow-api";

type Account = { userId: string; username: string | null };
type Directory = { members: Account[]; candidates: Account[] };

export function SuperManagers({ currentUserId }: { currentUserId: string }) {
  const [prefix, setPrefix] = React.useState("");
  const [directory, setDirectory] = React.useState<Directory | null>(null);
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [version, setVersion] = React.useState(0);

  React.useEffect(() => {
    const controller = new AbortController();
    setDirectory(null);
    setError("");
    apiFetch<Directory>(`/api/super-managers?prefix=${encodeURIComponent(prefix)}`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setDirectory(result); })
      .catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, [prefix, version]);

  async function change(account: Account, grant: boolean) {
    if (!grant && !window.confirm(`Remove super manager access for ${account.username ?? account.userId}?`)) return;
    setBusy(true);
    setError("");
    try {
      await apiFetch(`/api/super-managers/${encodeURIComponent(account.userId)}`, { method: grant ? "PUT" : "DELETE" });
      if (!grant && account.userId === currentUserId) window.location.reload();
      else setVersion((value) => value + 1);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to update membership.");
    } finally {
      setBusy(false);
    }
  }

  function row(account: Account, member: boolean) {
    return <li key={account.userId} className="flex items-center justify-between gap-4 border-b py-2">
      <span className="min-w-0 break-words">
        {account.username || account.userId}
        {account.username && <small className="block break-all text-muted-foreground">{account.userId}</small>}
      </span>
      <Button size="sm" variant="outline" disabled={busy || (member && directory?.members.length === 1)}
        aria-label={`${member ? "Remove" : "Grant"} super manager access for ${account.username ?? account.userId}`}
        onClick={() => void change(account, !member)}>{member ? "Remove" : "Grant access"}</Button>
    </li>;
  }

  return <section className="max-w-2xl space-y-4 rounded-md border bg-card p-4 text-sm">
    <h2 className="font-semibold">Super managers</h2>
    <p className="text-muted-foreground">Super managers can manage all published flows and their members, export backups, and reset or restore the database.</p>
    {error && <p role="alert" className="text-destructive">{error}</p>}
    <ul aria-label="Current super managers">{directory?.members.map((account) => row(account, true))}</ul>
    <label className="block font-medium">Find a company account
      <input type="search" className="mt-1 block w-full rounded-md border p-2" value={prefix}
        onChange={(event) => setPrefix(event.target.value)} />
    </label>
    {prefix.trim() && directory && (directory.candidates.length
      ? <ul aria-label="Matching accounts">{directory.candidates.map((account) => row(account, false))}</ul>
      : <p role="status">No matching accounts to add.</p>)}
  </section>;
}
