// @vitest-environment jsdom
import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApplicationSession, ApplicationSessionControls } from "./application-session";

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
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

async function renderSession() {
  await React.act(async () => {
    root.render(
      <ApplicationSession>
        <div>Workbench</div>
        <ApplicationSessionControls />
      </ApplicationSession>,
    );
  });
}

describe("application sign-in", () => {
  it("waits for identity and preserves the requested page for sign-in", async () => {
    window.history.replaceState(null, "", "/flow-editor/?flowId=flow-a");
    let finishRequest!: (response: Response) => void;
    const fetch = vi.fn().mockReturnValue(new Promise<Response>((resolve) => { finishRequest = resolve; }));
    vi.stubGlobal("fetch", fetch);

    await renderSession();

    expect(host.querySelector("[role=status]")?.textContent).toBe("Loading Process Flow…");
    expect(host.querySelector("section, a, form")).toBeNull();
    expect(host.textContent).not.toContain("Workbench");
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/api/auth/me"),
      expect.objectContaining({ credentials: "include", cache: "no-store" }));

    await React.act(async () => finishRequest(new Response(null, { status: 401 })));

    expect(host.querySelector("section h1")?.textContent).toBe("Process Flow");
    const destination = new URL(host.querySelector("a")!.href);
    expect(destination.pathname).toBe("/api/auth/login");
    expect(destination.searchParams.get("returnTo")).toBe("/flow-editor/?flowId=flow-a");
    expect(host.textContent).not.toContain("Workbench");
  });

  it("keeps the workbench closed when the API returns a null identity and lets the user retry", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json(null))
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetch);

    await renderSession();

    expect(host.querySelector("[role=alert]")?.textContent).toContain("Unable to check your sign-in status");
    expect(host.textContent).not.toContain("Workbench");

    await React.act(async () => host.querySelector("button")!.click());

    expect(host.querySelector("a")?.textContent).toBe("Sign in");
    expect(host.textContent).not.toContain("Workbench");
  });

  it("signs out the authenticated browser and unmounts its workbench", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ userId: "test-user", displayName: "Test User", canSignOut: true }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetch);

    await renderSession();

    expect(host.textContent).toContain("Test User");
    await React.act(async () => host.querySelector("button")!.click());

    expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining("/api/auth/logout"),
      expect.objectContaining({ credentials: "include", method: "POST" }));
    expect(host.textContent).toContain("Sign in");
    expect(host.textContent).not.toContain("Workbench");
  });

  it("shows delegated identity without an application sign-out action", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      Response.json({ userId: "gateway-user", displayName: null, canSignOut: false }),
    ));

    await renderSession();

    expect(host.textContent).toContain("gateway-user");
    expect(host.querySelector("button")).toBeNull();
  });
});
