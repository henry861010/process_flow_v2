// @vitest-environment jsdom
import * as React from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { FlowFamilies } from "./flow-families";
import { FamilySelect } from "@/components/process-flow-save/family-select";

it("makes a new management option available when the editor reopens its selector", async () => {
  const names: string[] = [];
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    expect(new URL(url).pathname).toBe("/api/flow-families");
    if (init.method === "POST") {
      const name = JSON.parse(String(init.body)).name.trim().toLowerCase();
      names.push(name);
      return Response.json({ name }, { status: 201 });
    }
    return Response.json(names);
  }));
  const host = document.createElement("div");
  const root = createRoot(host);
  const onChange = vi.fn();
  const options = () => Array.from(host.querySelectorAll("option"), (option) => option.value);
  try {
    await React.act(async () => root.render(<FamilySelect onChange={onChange} disabled={false} />));
    expect(options()).toEqual([""]);
    await React.act(async () => root.render(<FlowFamilies refreshKey={{}} disabled={false} />));
    await React.act(async () => {
      const input = host.querySelector("input")!;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, " Sample-A ");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await React.act(async () => {
      host.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(host.querySelector("li")?.textContent).toBe("sample-a");
    await React.act(async () => root.render(<FamilySelect value="sample-a" onChange={onChange} disabled={false} />));
    expect(options()).toEqual(["", "sample-a"]);
    const select = host.querySelector("select")!;
    expect(select.value).toBe("sample-a");
    await React.act(async () => {
      select.value = "";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith(null);
  } finally {
    await React.act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});
