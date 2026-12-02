"use client";

import * as React from "react";
import { Plus } from "lucide-react";

import { EditorDialog } from "@/components/process-flow-save/editor-dialog";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/process-flow-api";
import type { ProcessFlow } from "@/lib/process-flow/types";

const roles = ["editor", "viewer"] as const;
type Role = (typeof roles)[number];
const roleName = { editor: "Editor", viewer: "Viewer" };

type Account = { subjectType: "user"; subjectId: string; username: string | null };
type Member = Account & { role: Role };
type Directory = { members: Member[]; candidates: Account[] };
type DirectoryRequest = { url: string; revision: number };

function accountName(account: Account) {
  return account.username || account.subjectId;
}

function byAccountName(first: Account, second: Account) {
  return accountName(first).localeCompare(accountName(second));
}

export function FlowMembersDialog({ flow, onClose, returnFocus }: {
  flow: Pick<ProcessFlow, "id" | "name" | "owner">;
  onClose: () => void;
  returnFocus: React.RefObject<HTMLElement>;
}) {
  return <FlowMembersContent flowId={flow.id}>
    {(permissions, busy) => (
      <EditorDialog title={`Permission Management · ${flow.name}`} description={`Owner: ${flow.owner}`}
        className="max-w-3xl [&>header]:[overflow-wrap:anywhere]" busy={busy}
        onClose={onClose} returnFocus={returnFocus}>
        <div className="min-h-0 overflow-y-auto">{permissions}</div>
      </EditorDialog>
    )}
  </FlowMembersContent>;
}

export function FlowMembersContent({ flowId, active = true, children }: {
  flowId: string;
  active?: boolean;
  children: (permissions: React.ReactNode, busy: boolean) => React.ReactNode;
}) {
  const [searchRole, setSearchRole] = React.useState<Role | null>(null);
  const [query, setQuery] = React.useState("");
  const [directory, setDirectory] = React.useState<(Directory & { request: DirectoryRequest })>();
  const [readError, setReadError] = React.useState<{ request: DirectoryRequest; message: string }>();
  const [revision, refresh] = React.useReducer((value: number) => value + 1, 0);
  const [busy, setBusy] = React.useState(false);
  const [writeError, setWriteError] = React.useState<{ role: Role; message: string }>();
  const [move, setMove] = React.useState<{ member: Member; target: Role } | null>(null);
  const addButtons = React.useRef<Record<Role, HTMLButtonElement | null>>({ editor: null, viewer: null });
  const moveTrigger = React.useRef<HTMLButtonElement | null>(null);
  const searchInput = React.useRef<HTMLInputElement>(null);
  const focusAfterChange = React.useRef<HTMLElement | null>(null);
  const searchId = React.useId();
  const path = `/api/process-flows/${encodeURIComponent(flowId)}/members`;
  const prefix = query.trim();
  const request = React.useMemo<DirectoryRequest>(() => ({
    url: `${path}?prefix=${encodeURIComponent(prefix)}`,
    revision,
  }), [path, prefix, revision]);

  React.useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    apiFetch<Directory>(request.url, { signal: controller.signal, cache: "no-store" })
      .then((result) => {
        if (!controller.signal.aborted) setDirectory({ ...result, request });
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setReadError({ request, message: reason instanceof Error ? reason.message : "Unable to load permissions." });
        }
      });
    return () => controller.abort();
  }, [request, active]);

  React.useEffect(() => {
    if (searchRole) searchInput.current?.focus();
  }, [searchRole]);

  React.useEffect(() => {
    if (busy) return;
    focusAfterChange.current?.focus();
    focusAfterChange.current = null;
  }, [busy, searchRole]);

  function closeSearch(role: Role) {
    focusAfterChange.current = addButtons.current[role];
    setSearchRole(null);
    setQuery("");
    setWriteError(undefined);
  }

  function cancelMove() {
    setMove(null);
    setWriteError(undefined);
  }

  async function changeAccess(account: Account, role: Role, grant: boolean, trigger: HTMLButtonElement) {
    setBusy(true);
    setWriteError(undefined);
    try {
      await apiFetch(`${path}/user/${encodeURIComponent(account.subjectId)}`, grant
        ? { method: "PUT", body: JSON.stringify({ role }) }
        : { method: "DELETE" });
      setDirectory((current) => {
        if (!current) return current;
        const members = current.members.filter((member) => member.subjectId !== account.subjectId);
        if (grant) members.push({ ...account, role });
        return { ...current, members };
      });
      if (grant) {
        setMove(null);
        closeSearch(role);
      } else {
        focusAfterChange.current = addButtons.current[role];
      }
      refresh();
    } catch (reason) {
      setWriteError({ role, message: reason instanceof Error ? reason.message : "Unable to update access." });
      focusAfterChange.current = trigger;
    } finally {
      setBusy(false);
    }
  }

  // Keep the member lists visible while results for the active search load.
  const currentDirectory = directory?.request === request ? directory : undefined;
  const currentReadError = readError?.request === request ? readError.message : undefined;
  const matches: Array<Account | Member> = [];
  if (prefix && currentDirectory) {
    const matchingMembers = currentDirectory.members.filter((member) => member.role !== searchRole &&
      accountName(member).toLowerCase().startsWith(prefix.toLowerCase()));
    matches.push(...currentDirectory.candidates, ...matchingMembers);
    matches.sort(byAccountName);
  }

  const retry = <Button type="button" size="sm" variant="outline" disabled={busy} onClick={refresh}>Retry</Button>;

  const permissions = (
      <div className="space-y-3 p-4 text-sm sm:p-5">
        {!directory && !currentReadError && <p role="status" className="text-muted-foreground">Loading permissions…</p>}
        {currentReadError && (!searchRole || !prefix) && <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-destructive">{currentReadError}</p>{retry}
        </div>}
        <div className="grid items-start gap-4 sm:grid-cols-2">
          {roles.map((role) => {
            const label = roleName[role];
            const members = directory?.members.filter((member) => member.role === role).sort(byAccountName);
            const searching = searchRole === role;
            return <section key={role} aria-label={label} className="min-w-0 rounded-lg border bg-card text-card-foreground">
              <div className="flex items-center justify-between gap-3 rounded-t-lg border-b bg-muted/40 px-4 py-2">
                <h3 className="font-semibold outline-none" data-autofocus={role === "editor" ? "" : undefined} tabIndex={-1}>{label}</h3>
                <Button ref={(button) => { addButtons.current[role] = button; }} type="button" variant="outline"
                  size="icon" className="h-11 w-11 sm:h-9 sm:w-9" aria-label={`Add ${label}`} title={`Add ${label}`}
                  aria-expanded={searching} aria-controls={searching ? searchId : undefined} disabled={busy}
                  onClick={() => {
                    if (searching) closeSearch(role);
                    else {
                      setSearchRole(role);
                      setQuery("");
                      setWriteError(undefined);
                    }
                  }}><Plus aria-hidden="true" /></Button>
              </div>
              {searching && <div id={searchId} className="space-y-2 border-b bg-muted/25 p-3">
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor={`${searchId}-account`} className="font-medium">Find a company account</label>
                  <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => closeSearch(role)}>Cancel</Button>
                </div>
                <input ref={searchInput} id={`${searchId}-account`} type="search" autoComplete="off"
                  className="w-full rounded-md border border-input bg-background px-3 py-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  value={query} disabled={busy} onChange={(event) => setQuery(event.target.value)} />
                {prefix && currentReadError && <div className="flex flex-wrap items-center gap-2">
                  <p role="alert" className="text-destructive">{currentReadError}</p>{retry}
                </div>}
                {prefix && !currentReadError && !currentDirectory && <p role="status" className="text-muted-foreground">Searching…</p>}
                {prefix && currentDirectory && (matches.length ? (
                  <ul aria-label={`Accounts to add to ${label}`} className="max-h-44 divide-y overflow-y-auto rounded-md border bg-background px-2">
                    {matches.map((account) => {
                      const name = accountName(account);
                      const member = "role" in account ? account : null;
                      return <li key={account.subjectId} className="flex min-w-0 items-center justify-between gap-2 py-1">
                        <span className="min-w-0 [overflow-wrap:anywhere]">{name}</span>
                        <Button type="button" size="sm" variant="outline" disabled={busy} className="h-11 shrink-0 sm:h-8"
                          aria-label={member ? `Move ${name} from ${roleName[member.role]} to ${label}` : `Add ${name} as ${label}`}
                          onClick={(event) => {
                            if (member) {
                              setWriteError(undefined);
                              moveTrigger.current = event.currentTarget;
                              setMove({ member, target: role });
                            } else {
                              void changeAccess(account, role, true, event.currentTarget);
                            }
                          }}>{member ? `Move from ${roleName[member.role]}` : "Add"}</Button>
                      </li>;
                    })}
                  </ul>
                ) : <p role="status" className="text-muted-foreground">No matching accounts.</p>)}
              </div>}
              {!move && writeError?.role === role && <p role="alert" className="px-4 pt-3 text-destructive">{writeError.message}</p>}
              {members?.length ? (
                <ul aria-label={`${label} accounts`} className="divide-y">
                  {members.map((member) => <li key={member.subjectId} className="flex min-w-0 items-center justify-between gap-2 px-4 py-1">
                    <span className="min-w-0 [overflow-wrap:anywhere]">{accountName(member)}</span>
                    <Button type="button" size="sm" variant="ghost" className="h-11 shrink-0 sm:h-8"
                      disabled={busy} aria-label={`Remove access for ${accountName(member)}`}
                      onClick={(event) => void changeAccess(member, role, false, event.currentTarget)}>Remove access</Button>
                  </li>)}
                </ul>
              ) : members && <p className="px-4 py-3 text-muted-foreground">No {role}s yet.</p>}
            </section>;
          })}
        </div>
      </div>
  );

  return <>
    {children(permissions, busy || move !== null)}
    {move && <EditorDialog title={`Move to ${roleName[move.target]}?`}
      description={`Move ${accountName(move.member)} from ${roleName[move.member.role]} to ${roleName[move.target]}.`}
      className="max-w-md [&>header]:[overflow-wrap:anywhere]" busy={busy} returnFocus={moveTrigger}
      onClose={cancelMove}
      footer={<>
        <Button data-autofocus type="button" variant="outline" disabled={busy} onClick={cancelMove}>Cancel</Button>
        <Button type="button" disabled={busy}
          onClick={(event) => void changeAccess(move.member, move.target, true, event.currentTarget)}>Move</Button>
      </>}>
      {writeError && <p role="alert" className="px-5 py-3 text-sm text-destructive">{writeError.message}</p>}
    </EditorDialog>}
  </>;
}
