// @vitest-environment jsdom
import * as React from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { SuperManagers } from "./super-managers";

it("selects an account by prefix, grants access by ID and revokes it", async () => {
  const alice = { userId: "user-1", username: "alice" };
  const bob = { userId: "user-2", username: "bob" };
  let granted = false;
  const fetch = vi.fn(async (url: string, init: RequestInit) => {
    if (init.method === "PUT" || init.method === "DELETE") {
      expect(url).toMatch(/\/super-managers\/user-2$/);
      granted = init.method === "PUT";
      return new Response(null, { status: 204 });
    }
    const prefix = new URL(url).searchParams.get("prefix");
    return Response.json({ members: granted ? [alice, bob] : [alice], candidates: prefix === "b" && !granted ? [bob] : [] });
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await React.act(async () => root.render(<SuperManagers currentUserId={alice.userId} />));
    expect(host.querySelector("button")!.disabled).toBe(true);
    const input = host.querySelector("input")!;
    await React.act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "b");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const button = (action: string) => host.querySelector<HTMLButtonElement>(`[aria-label="${action} super manager access for bob"]`)!;
    await React.act(async () => button("Grant").click());
    expect(granted).toBe(true);
    await React.act(async () => button("Remove").click());
    expect(confirm).toHaveBeenCalledOnce();
    expect(granted).toBe(false);
  } finally {
    await React.act(async () => root.unmount());
    host.remove();
    confirm.mockRestore();
    vi.unstubAllGlobals();
  }
});
