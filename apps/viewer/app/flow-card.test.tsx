// @vitest-environment jsdom
import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApplicationSession } from "@/components/auth/application-session";
import Home from "./page";
import ManagementPage from "./management/page";

const flows = [
  { id: "own-a", name: "First flow", canManageMembers: true, canEdit: true },
  { id: "own-b", name: "Second flow", canManageMembers: true, canEdit: true },
  { id: "edit", name: "Editable flow", canManageMembers: false, canEdit: true },
  { id: "view", name: "Viewable flow", canManageMembers: false, canEdit: false },
].map((flow) => ({ version: "1", revision: 1, owner: "flow-owner", ...flow }));

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await React.act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

function mockApi() {
  const account = { subjectType: "user", subjectId: "collaborator-id", username: "collaborator" };
  let role = "";
  let isSuperManager = false;
  let rejectWrites = false;
  const fetchCalls = vi.fn(async (input: string, init: RequestInit) => {
    const url = new URL(input);
    if (url.pathname === "/api/auth/me") {
      return Response.json({ userId: isSuperManager ? "manager" : "owner", isSuperManager, canSignOut: false });
    }
    if (url.pathname === "/api/bootstrap") {
      return Response.json({ processFlows: flows, geometries: [], geometryGenerators: [], processStepTemplates: [] });
    }
    if (url.pathname === "/api/process-flow-drafts") return Response.json([]);
    if (url.pathname === `/api/process-flows/own-b/members/user/${account.subjectId}`) {
      if (rejectWrites) return Response.json({ detail: "Insufficient flow permissions" }, { status: 403 });
      role = init.method === "DELETE" ? "" : JSON.parse(String(init.body)).role;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/process-flows/own-b/members") {
      return Response.json({
        members: role ? [{ ...account, role }] : [],
        candidates: !role && url.searchParams.get("prefix") === "c" ? [account] : [],
      });
    }
    throw new Error(`Unexpected request ${url.pathname}`);
  });
  vi.stubGlobal("fetch", fetchCalls);
  return {
    fetchCalls,
    useManager: (value: boolean) => { isSuperManager = value; },
    rejectWrites: () => { rejectWrites = true; },
  };
}

async function show(page: React.ReactNode, session: string) {
  await React.act(async () => root.render(<ApplicationSession key={session}>{page}</ApplicationSession>));
}

async function click(element: HTMLElement) {
  await React.act(async () => element.click());
}

function cardOptions(name: string) {
  return host.querySelector<HTMLButtonElement>(`button[aria-label="Options for ${name}"]`)!;
}

async function openSecondFlowPermissions() {
  await click(cardOptions("Second flow"));
  await click(host.querySelector<HTMLButtonElement>("[role=menuitem]")!);
}

function permissionButton(name: string) {
  return host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!;
}

async function searchCollaborator(role: "Editor" | "Viewer") {
  await click(permissionButton(`Add ${role}`));
  const input = host.querySelector<HTMLInputElement>("[role=dialog] input")!;
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "c");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

it("keeps card navigation independent and restores keyboard focus after menu and dialog dismissal", async () => {
  const { fetchCalls } = mockApi();
  await show(<Home />, "owner");

  expect(cardOptions("First flow")).toBeTruthy();
  expect(cardOptions("Editable flow")).toBeNull();
  expect(cardOptions("Viewable flow")).toBeNull();
  expect(host.querySelector('a[href*="flowId=view"]')).toBeTruthy();
  const trigger = cardOptions("Second flow");
  expect(trigger.closest("a")).toBeNull();
  expect(trigger.parentElement?.previousElementSibling?.getAttribute("href")).toContain("flowId=own-b");

  await React.act(async () => {
    trigger.focus();
    trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
  });
  const item = host.querySelector<HTMLButtonElement>("[role=menuitem]")!;
  expect(item.textContent).toBe("Permission Management");
  expect(document.activeElement).toBe(item);
  await React.act(async () => item.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
  expect(host.querySelector("[role=menu]")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(fetchCalls.mock.calls.some(([url]) => url.includes("/members"))).toBe(false);

  await click(cardOptions("First flow"));
  await React.act(async () => trigger.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })));
  expect(host.querySelector("[role=menu]")).toBeNull();
  await openSecondFlowPermissions();
  expect(host.querySelector("[role=dialog] h2")?.textContent).toBe("Permission Management · Second flow");
  expect(document.activeElement).toBe(host.querySelector("[role=dialog] h3"));
  expect(fetchCalls.mock.calls.filter(([url]) => url.includes("/members")).map(([url]) => new URL(url).pathname))
    .toEqual(["/api/process-flows/own-b/members"]);

  await React.act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  expect(host.querySelector("[role=dialog]")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("shares grants across Home and Management and keeps the dialog open after a rejected change", async () => {
  const api = mockApi();
  await show(<Home />, "owner");
  await openSecondFlowPermissions();
  await searchCollaborator("Viewer");
  await click(permissionButton("Add collaborator as Viewer"));

  api.useManager(true);
  await show(<ManagementPage />, "manager");
  const row = Array.from(host.querySelectorAll("tr")).find((element) => element.textContent?.includes("Second flow"));
  const manage = Array.from(row?.querySelectorAll("button") ?? []).find((button) => button.textContent === "Permission Management")!;
  await click(manage);
  expect(host.querySelector('[aria-label="Viewer accounts"]')?.textContent).toContain("collaborator");
  await searchCollaborator("Editor");
  await click(permissionButton("Move collaborator from Viewer to Editor"));
  const confirm = Array.from(host.querySelectorAll<HTMLButtonElement>("[role=dialog] button"))
    .find((button) => button.textContent === "Move")!;
  await click(confirm);

  api.useManager(false);
  await show(<Home />, "owner");
  await openSecondFlowPermissions();
  expect(host.querySelector('[aria-label="Editor accounts"]')?.textContent).toContain("collaborator");
  await click(permissionButton("Remove access for collaborator"));
  expect(host.querySelector('[aria-label="Editor accounts"]')).toBeNull();

  await searchCollaborator("Viewer");
  api.rejectWrites();
  const add = permissionButton("Add collaborator as Viewer");
  await click(add);
  expect(host.querySelector("[role=dialog] [role=alert]")?.textContent).toBe("Insufficient flow permissions");
  expect(host.querySelector('[aria-label="Viewer accounts"]')).toBeNull();
  expect(document.activeElement).toBe(add);
});
