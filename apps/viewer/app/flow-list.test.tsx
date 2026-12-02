// @vitest-environment jsdom
import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApplicationSession } from "@/components/auth/application-session";
import Home from "./page";
import ManagementPage from "./management/page";

const flows = [
  { id: "own-a", name: "First flow", family: "sample-a", canManageMembers: true, canEdit: true },
  { id: "own-b", name: "Second flow", canManageMembers: true, canEdit: true },
  { id: "edit", name: "Editable flow", canManageMembers: false, canEdit: true },
  { id: "view", name: "Viewable flow", family: null, canManageMembers: false, canEdit: false },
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

function mockApi({ bootstrapFlows = flows, bootstrapFailures = 0, geometryGenerators = [] }: {
  bootstrapFlows?: typeof flows;
  bootstrapFailures?: number;
  geometryGenerators?: { id: string; label: string; uiPlacements: string[] }[];
} = {}) {
  const account = { subjectType: "user", subjectId: "collaborator-id", username: "collaborator" };
  let role = "";
  let isSuperManager = false;
  let rejectWrites = false;
  let availableFlows = bootstrapFlows;
  const fetchCalls = vi.fn(async (input: string, init: RequestInit) => {
    const url = new URL(input);
    if (url.pathname === "/api/auth/me") {
      return Response.json({ userId: isSuperManager ? "manager" : "owner", isSuperManager, canSignOut: false });
    }
    if (url.pathname === "/api/bootstrap") {
      if (bootstrapFailures > 0) {
        bootstrapFailures -= 1;
        return Response.json({ detail: "Unable to load flows" }, { status: 503 });
      }
      return Response.json({ processFlows: availableFlows, geometries: [], geometryGenerators, processStepTemplates: [] });
    }
    if (url.pathname === "/api/flow-families") return Response.json(["sample-a", "sample-b"]);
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
    const flowPath = url.pathname.match(/^\/api\/process-flows\/([^/]+)(\/family)?$/);
    if (flowPath) {
      const id = decodeURIComponent(flowPath[1]);
      const flow = availableFlows.find((item) => item.id === id);
      if (!flow) return Response.json({ detail: "Flow not found" }, { status: 404 });
      if (!flowPath[2]) return Response.json(flow);
      if (!flow.canEdit) return Response.json({ detail: "Insufficient flow permissions" }, { status: 403 });
      const { family, revision } = JSON.parse(String(init.body));
      if (revision !== flow.revision) {
        return Response.json({ message: "Flow changed in another session." }, { status: 409 });
      }
      const updated = { ...flow, family, revision: revision + 1 };
      availableFlows = availableFlows.map((item) => item.id === id ? updated : item);
      return Response.json(updated);
    }
    throw new Error(`Unexpected request ${url.pathname}`);
  });
  vi.stubGlobal("fetch", fetchCalls);
  return {
    fetchCalls,
    useManager: (value: boolean) => { isSuperManager = value; },
    rejectWrites: () => { rejectWrites = true; },
    changeFlow: (id: string, changes: Partial<(typeof flows)[number]> | null) => {
      availableFlows = changes
        ? availableFlows.map((flow) => flow.id === id ? { ...flow, ...changes } : flow)
        : availableFlows.filter((flow) => flow.id !== id);
    },
  };
}

async function show(page: React.ReactNode, session: string) {
  await React.act(async () => root.render(<ApplicationSession key={session}>{page}</ApplicationSession>));
}

async function click(element: HTMLElement) {
  await React.act(async () => element.click());
}

function rowOptions(name: string) {
  return host.querySelector<HTMLButtonElement>(`button[aria-label="Options for ${name}"]`)!;
}

async function openConfiguration(name: string) {
  await click(rowOptions(name));
  await click(host.querySelector<HTMLButtonElement>("[role=menuitem]")!);
}

function dialogButton(label: string) {
  return Array.from(host.querySelectorAll<HTMLButtonElement>("[role=dialog] button"))
    .find((button) => button.textContent === label)!;
}

async function selectConfigurationTab(tab: "Family" | "Permissions") {
  await React.act(async () => dialogButton(tab).dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
}

async function openSecondFlowPermissions() {
  await openConfiguration("Second flow");
  await selectConfigurationTab("Permissions");
}

function selectedFamily() {
  return host.querySelector<HTMLSelectElement>("[role=dialog] select")!;
}

async function changeFamily(value: string) {
  await React.act(async () => {
    const select = selectedFamily();
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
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

it("shows each flow's assigned family or Unclassified in the Family column", async () => {
  mockApi();
  await show(<Home />, "viewer");
  const headers = Array.from(host.querySelectorAll("thead th"), (header) => header.textContent);
  const column = headers.indexOf("Family");
  expect(column).toBeGreaterThan(-1);
  for (const flow of flows) {
    const row = host.querySelector(`a[href="/flow-editor?flowId=${flow.id}"]`)!.closest("tr")!;
    expect(row.cells[column].textContent).toBe(`Family · ${flow.family ?? "Unclassified"}`);
  }
});

it("keeps the row link independent and restores keyboard focus after menu and dialog dismissal", async () => {
  const { fetchCalls } = mockApi();
  await show(<Home />, "owner");

  expect(rowOptions("First flow")).toBeTruthy();
  expect(rowOptions("Editable flow")).toBeTruthy();
  expect(rowOptions("Viewable flow")).toBeNull();
  expect(host.querySelector('a[href*="flowId=view"]')).toBeTruthy();
  const trigger = rowOptions("Second flow");
  expect(trigger.closest("a")).toBeNull();
  expect(trigger.closest("tr")?.querySelector("th a")?.getAttribute("href")).toBe("/flow-editor?flowId=own-b");

  await React.act(async () => {
    trigger.focus();
    trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
  });
  const item = host.querySelector<HTMLButtonElement>("[role=menuitem]")!;
  expect(item.textContent).toBe("Configuration");
  expect(document.activeElement).toBe(item);
  await React.act(async () => item.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
  expect(host.querySelector("[role=menu]")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(fetchCalls.mock.calls.some(([url]) => url.includes("/members"))).toBe(false);

  await click(rowOptions("First flow"));
  await React.act(async () => trigger.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })));
  expect(host.querySelector("[role=menu]")).toBeNull();
  await openConfiguration("Second flow");
  expect(host.querySelector("[role=dialog] h2")?.textContent).toBe("Configuration · Second flow");
  expect(document.activeElement).toBe(dialogButton("Family"));
  expect(fetchCalls.mock.calls.some(([url]) => url.includes("/members"))).toBe(false);
  await React.act(async () => dialogButton("Permissions").dispatchEvent(new KeyboardEvent("keydown", {
    key: "Enter", bubbles: true,
  })));
  expect(dialogButton("Permissions").getAttribute("aria-selected")).toBe("true");
  expect(fetchCalls.mock.calls.filter(([url]) => url.includes("/members")).map(([url]) => new URL(url).pathname))
    .toEqual(["/api/process-flows/own-b/members"]);

  await React.act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  expect(host.querySelector("[role=dialog]")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("saves just Family, preserves an unsaved selection while switching tabs, and discards it on close", async () => {
  const { fetchCalls } = mockApi();
  await show(<Home />, "owner");
  await openConfiguration("Second flow");
  expect(selectedFamily().value).toBe("");
  expect(dialogButton("Save Family").disabled).toBe(true);
  await changeFamily("sample-a");
  await selectConfigurationTab("Permissions");
  expect(selectedFamily().closest("[role=tabpanel]")?.hasAttribute("hidden")).toBe(true);
  await selectConfigurationTab("Family");
  expect(selectedFamily().value).toBe("sample-a");
  await click(permissionButton("Close dialog"));
  await openConfiguration("Second flow");
  expect(selectedFamily().value).toBe("");

  await changeFamily("sample-b");
  await click(dialogButton("Save Family"));
  const row = rowOptions("Second flow").closest("tr")!;
  expect(row.cells[1].textContent).toContain("sample-b");
  expect(row.cells[4].textContent).toBe("r2");
  expect(host.querySelector("[role=dialog] [role=status]")?.textContent).toBe("Family saved.");
  expect(dialogButton("Save Family").disabled).toBe(true);
  await changeFamily("");
  await click(dialogButton("Save Family"));
  expect(row.cells[1].textContent).toContain("Unclassified");
  expect(row.cells[4].textContent).toBe("r3");
  const writes = fetchCalls.mock.calls.filter(([url]) => url.endsWith("/own-b/family"));
  expect(writes.map(([, init]) => [init.method, JSON.parse(String(init.body))])).toEqual([
    ["PATCH", { revision: 1, family: "sample-b" }],
    ["PATCH", { revision: 2, family: null }],
  ]);
  expect(fetchCalls.mock.calls.filter(([url]) => url.endsWith("/api/bootstrap"))).toHaveLength(1);
});

it("lets an Editor reload a stale flow before saving a new Family", async () => {
  const { changeFlow, fetchCalls } = mockApi();
  await show(<Home />, "editor");
  await openConfiguration("Editable flow");
  expect(host.querySelector("[role=dialog] [role=tablist]")).toBeNull();
  await changeFamily("sample-a");
  changeFlow("edit", { family: "sample-b", revision: 2 });
  await click(dialogButton("Save Family"));
  expect(host.querySelector("[role=dialog] [role=alert]")?.textContent).toBe("Flow changed in another session.");
  expect(dialogButton("Save Family").disabled).toBe(true);
  await click(dialogButton("Reload flow"));
  expect(selectedFamily().value).toBe("sample-b");
  expect(rowOptions("Editable flow").closest("tr")?.cells[4].textContent).toBe("r2");
  expect(dialogButton("Save Family").disabled).toBe(true);

  await changeFamily("sample-a");
  await click(dialogButton("Save Family"));
  expect(rowOptions("Editable flow").closest("tr")?.cells[4].textContent).toBe("r3");
  expect(fetchCalls.mock.calls.some(([url]) => url.includes("/members"))).toBe(false);
});

it.each([true, false])("refreshes the row and restores focus after losing edit access (retains read: %s)", async (readable) => {
  const { changeFlow } = mockApi();
  await show(<Home />, "editor");
  await openConfiguration("Editable flow");
  await changeFamily("sample-a");
  changeFlow("edit", readable ? { canEdit: false } : null);
  await click(dialogButton("Save Family"));
  await click(dialogButton("Reload flow"));
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  expect(host.querySelector("[role=dialog]")).toBeNull();
  expect(rowOptions("Editable flow")).toBeNull();
  const link = host.querySelector('a[href="/flow-editor?flowId=edit"]');
  expect(Boolean(link)).toBe(readable);
  expect(document.activeElement).toBe(readable ? link : host.querySelector("#flows-heading"));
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

it("searches all visible flows, sorts the matches, and resets pagination when the controls change", async () => {
  const bootstrapFlows = Array.from({ length: 24 }, (_, index) => {
    const number = String(index + 1).padStart(2, "0");
    return {
      ...flows[2],
      id: index === 23 ? "flow-24 & QA" : `flow-${number}`,
      name: index >= 22 ? "Wafer Qualification" : `Flow ${number}`,
      owner: index === 22 ? "alex" : index === 21 ? "" : "morgan",
    };
  }).reverse();
  const { fetchCalls } = mockApi({ bootstrapFlows });
  await show(<Home />, "viewer");

  const displayedFlows = () => Array.from(host.querySelectorAll("tbody th a"));
  const range = () => host.querySelector("footer [role=status]")?.textContent;
  const previous = host.querySelector<HTMLButtonElement>('button[aria-label="Previous page"]')!;
  const next = host.querySelector<HTMLButtonElement>('button[aria-label="Next page"]')!;
  const search = host.querySelector<HTMLInputElement>('input[type="search"]')!;
  const sort = host.querySelector<HTMLSelectElement>("select")!;

  async function typeSearch(value: string) {
    await React.act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(search, value);
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }

  async function changeSort(value: string) {
    await React.act(async () => {
      sort.value = value;
      sort.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  expect(host.querySelector('a[href="/flow-editor"]')?.textContent).toBe("Create Flow");
  expect(host.textContent).toContain("24 flows");
  expect(displayedFlows()).toHaveLength(10);
  expect(displayedFlows()[0].textContent).toBe("Flow 01");
  expect(previous.getAttribute("aria-disabled")).toBe("true");
  expect(range()).toBe("1–10 of 24");
  await click(next);
  expect(range()).toBe("11–20 of 24");
  await click(next);
  expect(range()).toBe("21–24 of 24");
  expect(next.getAttribute("aria-disabled")).toBe("true");
  expect(displayedFlows()).toHaveLength(4);
  await click(previous);
  expect(range()).toBe("11–20 of 24");

  await typeSearch("  WAFER  ");
  expect(host.textContent).toContain("2 of 24 flows");
  expect(range()).toBe("1–2 of 2");
  expect(displayedFlows().map((link) => link.getAttribute("href"))).toEqual([
    "/flow-editor?flowId=flow-23", "/flow-editor?flowId=flow-24%20%26%20QA",
  ]);
  await typeSearch("ALEX");
  expect(displayedFlows()).toHaveLength(1);
  expect(displayedFlows()[0].closest("tr")?.textContent).toContain("alex");
  await typeSearch("Unassigned");
  expect(displayedFlows()[0].textContent).toBe("Flow 22");
  await typeSearch("unmatched");
  expect(host.textContent).toContain("No matching flows");
  expect(displayedFlows()).toHaveLength(0);

  await typeSearch("");
  await click(next);
  await changeSort("name-desc");
  expect(range()).toBe("1–10 of 24");
  expect(displayedFlows()[0].textContent).toBe("Wafer Qualification");
  await changeSort("owner");
  expect(displayedFlows()[0].closest("tr")?.textContent).toContain("alex");
  await typeSearch("flow");
  await click(next);
  const visibleNames = displayedFlows().map((link) => link.textContent);
  await openConfiguration(visibleNames[0]!);
  await changeFamily("sample-a");
  await click(dialogButton("Save Family"));
  expect(displayedFlows().map((link) => link.textContent)).toEqual(visibleNames);
  expect(displayedFlows()[0].closest("tr")?.textContent).toContain("sample-a");
  expect(search.value).toBe("flow");
  expect(sort.value).toBe("owner");
  expect(range()).toBe("11–20 of 22");
  expect(fetchCalls.mock.calls.filter(([url]) => url.endsWith("/api/bootstrap"))).toHaveLength(1);
});

it("reports a bootstrap failure, keeps static tools available, and distinguishes an empty list after retry", async () => {
  mockApi({
    bootstrapFlows: [],
    bootstrapFailures: 1,
    geometryGenerators: [
      { id: "test-wafer", label: "Test wafer generator", uiPlacements: ["home"] },
      { id: "management-only", label: "Management generator", uiPlacements: ["management"] },
    ],
  });
  await show(<Home />, "viewer");

  expect(host.querySelector('[role="alert"]')?.textContent).toBe("Unable to load flows");
  expect(host.textContent).not.toContain("No process flows");
  const [geometry, tools] = host.querySelectorAll("details");
  const geometryTrigger = geometry.querySelector("summary")!;
  await click(geometryTrigger);
  expect(geometry.open).toBe(true);
  expect(geometry.querySelector('a[href="/geometry-editor"]')).toBeTruthy();
  await React.act(async () => geometryTrigger.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
  expect(geometry.open).toBe(false);
  expect(document.activeElement).toBe(geometryTrigger);
  await click(tools.querySelector("summary")!);
  expect(tools.open).toBe(true);
  expect(tools.querySelector('a[href="/wafer-arrangement"]')).toBeTruthy();

  const retry = Array.from(host.querySelectorAll("button")).find((button) => button.textContent === "Retry")!;
  await click(retry);
  expect(host.querySelector('[role="alert"]')).toBeNull();
  expect(host.textContent).toContain("No process flows");
  expect(host.querySelector('input[type="search"]')).toBeNull();
  expect(geometry.querySelector('a[href="/geometry-generator?generatorId=test-wafer"]')).toBeTruthy();
  expect(geometry.querySelector('a[href*="management-only"]')).toBeNull();
});
