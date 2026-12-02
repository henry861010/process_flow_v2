// @vitest-environment jsdom
import * as React from "react";
import { createRoot } from "react-dom/client";
import { it, expect, vi } from "vitest";
import { FlowMembers } from "./flow-members";
import type { ProcessFlow } from "@/lib/process-flow/types";

it("adds and moves accounts through the destination list, with confirmation before moving", async () => {
  const bob = { subjectType: "user", subjectId: "stable-bob", username: "bob" };
  let role = "";
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url);
    if (init.method === "PUT" || init.method === "DELETE") {
      expect(path.pathname).toBe("/api/process-flows/flow-a/members/user/stable-bob");
      role = init.method === "DELETE" ? "" : JSON.parse(String(init.body)).role;
      return new Response(null, { status: 204 });
    }
    return Response.json({ members: role ? [{ ...bob, role }] : [],
      candidates: !role && path.searchParams.get("prefix") === "b" ? [bob] : [] });
  }));
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const button = (name: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!;
  const section = (name: string) => host.querySelector(`section[aria-label="${name}"]`)!;
  const click = async (element: HTMLButtonElement) => {
    await React.act(async () => {
      element.focus();
      element.click();
    });
  };
  const search = async (value: string) => {
    const input = host.querySelector("input")!;
    await React.act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  try {
    await React.act(async () => root.render(<FlowMembers flow={{ id: "flow-a", owner: "alice", name: "Example" } as ProcessFlow} />));
    await click(host.querySelector("button")!);
    expect(section("Editor").textContent).toContain("No editors yet");
    expect(section("Viewer").textContent).toContain("No viewers yet");
    expect(host.querySelector("input")).toBeNull();

    await click(button("Add Viewer"));
    expect(document.activeElement).toBe(host.querySelector("input"));
    await search("b");
    await click(button("Add bob as Viewer"));
    expect(role).toBe("viewer");
    expect(section("Viewer").querySelector('[aria-label="Viewer accounts"]')?.textContent).toContain("bob");
    expect(document.activeElement).toBe(button("Add Viewer"));

    await click(button("Add Viewer"));
    await search("b");
    expect(section("Viewer").querySelector("[role=status]")?.textContent).toBe("No matching accounts.");
    expect(section("Viewer").querySelector('[aria-label="Viewer accounts"]')?.textContent).toContain("bob");

    await click(button("Add Editor"));
    await search(" B ");
    const move = button("Move bob from Viewer to Editor");
    await click(move);
    expect(role).toBe("viewer");
    const confirmation = Array.from(host.querySelectorAll("[role=dialog]")).at(-1)!;
    expect(confirmation.textContent).toContain("Move bob from Viewer to Editor.");
    const cancel = confirmation.querySelector<HTMLButtonElement>("[data-autofocus]")!;
    expect(document.activeElement).toBe(cancel);
    await click(cancel);
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    expect(role).toBe("viewer");
    expect(document.activeElement).toBe(move);

    await click(move);
    const confirm = Array.from(host.querySelectorAll<HTMLButtonElement>("[role=dialog] button"))
      .find((element) => element.textContent === "Move")!;
    await click(confirm);
    expect(role).toBe("editor");
    expect(section("Editor").querySelector('[aria-label="Editor accounts"]')?.textContent).toContain("bob");
    expect(section("Viewer").textContent).toContain("No viewers yet");
    expect(document.activeElement).toBe(button("Add Editor"));

    await click(button("Remove access for bob"));
    expect(role).toBe("");
    expect(section("Editor").textContent).toContain("No editors yet");
  } finally {
    await React.act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});
