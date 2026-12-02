// @vitest-environment jsdom
import * as React from "react";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { GeneratorParameterDefinition, GeometryGeneratorDefinition, GeometryGeneratorPreview } from "./geometry-generator-contracts";
import { GeometryGeneratorEditorContent } from "./geometry-generator-editor";
import { fromGeneratorEditorValues, toGeneratorEditorValues } from "./geometry-generator-parameters";
import { SubstrateLayerTable, updateSubstrateLayout } from "./substrate-parameters";

const definitions: GeneratorParameterDefinition[] = [{
  id: "layers", name: "Layers", valueType: "fieldGroupArray",
  repeatDefinition: {
    itemNameTemplate: "Layer {{index}}", indexBase: 1,
    itemParameterDefinitions: [
      { id: "thickness", name: "Thickness", valueType: "float" },
      { id: "density", name: "Cu Density", valueType: "float" },
    ],
  },
}];

const substrate: GeometryGeneratorDefinition = {
  schemaVersion: 2, id: "substrate", version: 1, label: "Substrate", description: "",
  entityType: "substrate", uiPlacements: ["flowInputPicker"],
  adaptationContract: { adapterId: "rigid", adapterVersion: 1 },
  defaultParameters: {}, parameterGroups: [], previewViews: [],
  parameterDefinitions: [
    { ...definitions[0], editorLayout: "substrateLayerTable" },
    { id: "topCount", name: "Top dielectric layers", valueType: "integer" },
    ...[
      ["packageX", "Substrate X"], ["packageY", "Substrate Y"], ["cowX", "CoW X"], ["cowY", "CoW Y"],
      ["cowOffsetX", "CoW center offset X"], ["cowOffsetY", "CoW center offset Y"],
    ].map(([id, name]) => ({ id, name, valueType: "float" as const })),
  ],
};

let root: Root;
let container: HTMLDivElement;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT;
});

function input(label: string) {
  return container.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
}

function fill(label: string, value: string) {
  const field = input(label);
  expect(field).not.toBeNull();
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
    field!.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function layerLabels() {
  return Array.from(container.querySelectorAll("th[scope=row]"), (cell) => cell.textContent);
}

it("pairs footprint axes and keeps focused inputs mounted as preview validation changes", () => {
  let values: Record<string, unknown> = { family: "slc-single", topCount: 1, bottomCount: 1 };
  let previewing = false;
  let preview: GeometryGeneratorPreview = {
    generatorId: "substrate", generatorVersion: 1, valid: false,
    errors: { packageX: "Enter a positive size.", topCount: "Enter a count.", "layers.top-sr.thickness": "Enter a thickness." },
    normalizedParameters: {}, computedParameters: {},
    engineeringPreview: null, geometryHash: null, previewToken: null, geometryEntityJson: null,
  };
  const render = () => root.render(
    <GeometryGeneratorEditorContent definition={substrate} values={values}
      generator={{ preview, latestPreview: previewing ? null : preview, previewing, requestError: null,
        retry: () => {}, canDefine: false, canMaterialize: false }}
      onChange={(next) => { values = next; previewing = true; render(); }} />,
  );
  act(render);

  for (const [name, x, y] of [
    ["Substrate size", "Substrate X", "Substrate Y"],
    ["CoW size", "CoW X", "CoW Y"],
    ["CoW center offset", "CoW center offset X", "CoW center offset Y"],
  ]) {
    const group = container.querySelector(`[role="group"][aria-label="${name}"]`);
    expect(group?.querySelector(".grid-cols-2")?.contains(input(x))).toBe(true);
    expect(group?.querySelector(".grid-cols-2")?.contains(input(y))).toBe(true);
  }
  expect(container.querySelectorAll('input[aria-label="Substrate X"]')).toHaveLength(1);

  const form = container.querySelector('[aria-label="Geometry generator parameters"]')!;
  const aside = container.querySelector('[aria-label="Substrate preview and validation"]')!;
  const field = input("Substrate X")!;
  const firstLayer = input("Top SR thickness");
  field.focus();
  fill("Substrate X", "200");
  expect(input("Substrate X")).toBe(field);
  expect(document.activeElement).toBe(field);
  expect(form.textContent).not.toContain("Enter a count.");
  expect(form.textContent).not.toContain("Enter a thickness.");
  expect(aside.textContent).toContain("Enter a positive size.");

  preview = { ...preview, errors: { cowX: "Enter a CoW size." } };
  previewing = false;
  act(render);
  expect(input("Substrate X")).toBe(field);
  expect(input("Top SR thickness")).toBe(firstLayer);
  expect(aside.textContent).toContain("Enter a CoW size.");
  expect(document.activeElement).toBe(field);
  fill("CoW center offset X", "-2.5");
  expect(values.cowOffsetX).toBe(-2.5);
});

describe("Substrate layer table", () => {
  it("shows the ordered stack and fields for MLC-Single 8 with asymmetric buildup", () => {
    act(() => root.render(<SubstrateLayerTable
      values={{ family: "mlc-single", topCount: 2, bottomCount: 0, coreLayerCount: 8 }}
      onChange={() => {}} />));
    expect(layerLabels()).toEqual([
      "Top SR", "L1", "D1", "L2", "D2", "L3",
      "Upper prepreg 1", "UC1", "Upper prepreg 2", "UC2", "Upper prepreg 3", "UC3",
      "Core", "LC1", "Lower prepreg 1", "LC2", "Lower prepreg 2", "LC3", "Lower prepreg 3",
      "L4", "Bottom SR",
    ]);
    expect(input("L3 Cu density")).not.toBeNull();
    expect(input("L4 Cu density")).not.toBeNull();
    expect(input("UC3 Cu density")).not.toBeNull();
    expect(input("Upper prepreg 2 Cu density")).toBeNull();
    expect(input("Core Cu density")).toBeNull();
  });

  it("keeps zero density on reload and preserves the rows shared by the selected layouts", () => {
    let values: Record<string, unknown> = { family: "mlc-dual", topCount: 0, bottomCount: 0 };
    const render = () => root.render(<SubstrateLayerTable values={values}
      onChange={(next) => { values = next; render(); }} />);
    act(render);
    expect(layerLabels()).toEqual([
      "Top SR", "L1", "Upper prepreg 1", "UC1", "Core 1", "UC2", "Middle prepreg", "LC1",
      "Core 2", "LC2", "Lower prepreg 1", "L2", "Bottom SR",
    ]);
    fill("L1 thickness", "12.5");
    fill("L1 Cu density", "0");
    fill("Core 1 thickness", "20");
    fill("Core 2 thickness", "30");
    const wire = JSON.parse(JSON.stringify(fromGeneratorEditorValues(definitions, values)));
    expect(wire.layers).toContainEqual({ id: "top-l-1", thickness: 12.5, density: 0 });
    values = { ...values, ...toGeneratorEditorValues(definitions, wire) };
    act(render);
    expect(input("L1 Cu density")?.value).toBe("0");
    expect(input("Core 2 thickness")?.value).toBe("30");

    values = updateSubstrateLayout({ ...values, family: "slc-single" });
    act(render);
    expect(layerLabels()).toEqual(["Top SR", "L1", "Core", "L2", "Bottom SR"]);
    expect(input("L1 thickness")?.value).toBe("12.5");
    expect(input("Core thickness")?.value).toBe("20");
    expect(fromGeneratorEditorValues(definitions, values).layers).toMatchObject([
      { id: "top-l-1", thickness: 12.5, density: 0 }, { id: "core-1", thickness: 20 },
    ]);
  });

  it("pages long stacks so higher even counts remain editable", () => {
    act(() => root.render(<SubstrateLayerTable
      values={{ family: "mlc-single", topCount: 0, bottomCount: 0, coreLayerCount: 24 }}
      onChange={() => {}} />));
    expect(layerLabels()).toHaveLength(40);
    const next = Array.from(container.querySelectorAll("button")).find((button) => button.textContent === "Next");
    act(() => next!.click());
    expect(layerLabels().at(-1)).toBe("Bottom SR");
    expect(input("LC11 Cu density")).not.toBeNull();
  });

  it("keeps existing layer controls while a count is temporarily empty", () => {
    let values: Record<string, unknown> = { family: "slc-single", topCount: 1, bottomCount: 0 };
    const render = () => root.render(<SubstrateLayerTable values={values}
      onChange={(next) => { values = next; render(); }} />);
    act(render);
    fill("Top SR thickness", "12");
    const original = input("Top SR thickness");
    const labels = layerLabels();
    values = { ...values, topCount: "" };
    act(render);
    expect(layerLabels()).toEqual(labels);
    expect(input("Top SR thickness")).toBe(original);
    expect(original?.value).toBe("12");

    values = { ...values, topCount: 2 };
    act(render);
    expect(layerLabels()).toContain("D2");
    expect(input("Top SR thickness")).toBe(original);
  });
});
