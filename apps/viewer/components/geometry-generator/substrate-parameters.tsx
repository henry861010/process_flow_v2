"use client";

import * as React from "react";

import { valueFieldInputClass } from "@/components/process-flow-parameters/value-field-layout";
import { Button } from "@/components/ui/button";
import { coercePrimitiveValue, isRepeatableGroupValue } from "@/lib/process-flow/parameter-values";
import type { RepeatableGroupValue } from "@/lib/process-flow/types";
import { cn } from "@/lib/utils";

type Layer = { id: string; label: string; copper: boolean };
type LayerValues = { thickness?: unknown; density?: unknown };
type Layout = { family: string; top: number; bottom: number; middle: number; middleRows: number; length: number };

const layersPerPage = 40;
const footprintRows = [
  { name: "Substrate size", fieldLabel: "Substrate", x: "packageX", y: "packageY", min: 0 },
  { name: "CoW size", fieldLabel: "CoW", x: "cowX", y: "cowY", min: 0 },
  { name: "CoW center offset", fieldLabel: "CoW center offset", x: "cowOffsetX", y: "cowOffsetY" },
];
export const substrateFootprintParameterIds = new Set(footprintRows.flatMap(({ x, y }) => [x, y]));

const dualLayers = [
  layer("upper-prepreg-1", "Upper prepreg 1"), layer("uc-1", "UC1", true), layer("core-1", "Core 1"),
  layer("uc-2", "UC2", true), layer("middle-prepreg", "Middle prepreg"), layer("lc-1", "LC1", true),
  layer("core-2", "Core 2"), layer("lc-2", "LC2", true), layer("lower-prepreg-1", "Lower prepreg 1"),
];

type SubstrateParametersProps = {
  values: Record<string, unknown>;
  errors?: Record<string, string>;
  onChange: (values: Record<string, unknown>) => void;
};

export function SubstrateFootprintFields({ values, errors, onChange }: SubstrateParametersProps) {
  const prefix = React.useId();
  return (
    <section aria-label="Substrate and CoW footprint" className="overflow-hidden rounded-md border bg-white">
      <h3 className="border-b bg-muted/30 px-4 py-3 text-sm font-semibold">Substrate and CoW footprint</h3>
      <div className="divide-y">
        {footprintRows.map(({ name, fieldLabel, x, y, min }) => (
          <div key={x} role="group" aria-label={name} className="space-y-2 px-4 py-3">
            <div className="text-sm font-medium">{name} <span className="text-xs text-muted-foreground">(µm)</span></div>
            <div className="grid grid-cols-2 gap-3">
              {([[x, "X"], [y, "Y"]] as const).map(([field, axis]) => {
                const id = `${prefix}-${field}`;
                return (
                  <div key={field} className="flex min-w-0 items-center gap-2">
                    <label htmlFor={id} className="text-xs font-medium text-muted-foreground">{axis}</label>
                    <SubstrateNumberInput id={id} label={`${fieldLabel} ${axis}`} min={min}
                      value={values[field]} error={errors?.[field]}
                      onChange={(value) => onChange({ ...values, [field]: value })} />
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function SubstrateLayerTable({ values, errors, onChange }: SubstrateParametersProps) {
  const [page, setPage] = React.useState(0);
  const { family, topCount, bottomCount, coreLayerCount } = values;
  const currentLayout = React.useMemo(
    () => substrateLayout({ family, topCount, bottomCount, coreLayerCount }),
    [family, topCount, bottomCount, coreLayerCount],
  );
  const [previousLayout, setPreviousLayout] = React.useState(currentLayout);
  React.useEffect(() => {
    if (currentLayout) setPreviousLayout(currentLayout);
  }, [currentLayout]);
  const layout = currentLayout ?? previousLayout;
  const inputId = React.useId();
  if (!layout) return null;

  const lastPage = Math.ceil(layout.length / layersPerPage) - 1;
  const currentPage = Math.min(page, lastPage);
  const offset = currentPage * layersPerPage;
  const end = Math.min(offset + layersPerPage, layout.length);
  const items = layerItems(values);
  const byId = new Map(items.map((item) => [item.itemId, item.values]));

  function updateLayer(row: Layer, index: number, field: keyof LayerValues, value: unknown) {
    const valuesForRow = { ...byId.get(row.id), [field]: value };
    const next = { itemId: row.id, index: index + 1, values: valuesForRow };
    const unchanged = items.filter((item) => item.itemId !== row.id);
    const updated = Object.values(valuesForRow).some((entry) => entry !== "" && entry != null)
      ? [...unchanged, next] : unchanged;
    onChange({ ...values, layers: { items: updated } });
  }

  return (
    <section aria-label="Layer stack" className="overflow-hidden rounded-md border bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-muted/30 px-4 py-3">
        <h4 className="text-sm font-semibold">Layer stack</h4>
        <span className="text-sm tabular-nums text-muted-foreground">({layout.top}, {layout.middle}, {layout.bottom})</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[280px] table-fixed text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="px-3 py-2">Layer</th>
              <th scope="col" className="px-3 py-2">Thickness (µm)</th>
              <th scope="col" className="px-3 py-2">Cu Density (%)</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {Array.from({ length: end - offset }, (_, rowIndex) => {
              const index = offset + rowIndex;
              const row = layerAt(layout, index);
              const rowValues = byId.get(row.id);
              return (
                <tr key={row.id}>
                  <th scope="row" className="px-3 py-2 text-left font-medium">{row.label}</th>
                  <td className="px-3 py-2 align-top">
                    <SubstrateNumberInput id={`${inputId}-${row.id}-thickness`} label={`${row.label} thickness`} min={0}
                      value={rowValues?.thickness} error={errors?.[`layers.${row.id}.thickness`]}
                      onChange={(value) => updateLayer(row, index, "thickness", value)} />
                  </td>
                  <td className="px-3 py-2 align-top">
                    {row.copper ? (
                      <SubstrateNumberInput id={`${inputId}-${row.id}-density`} label={`${row.label} Cu density`} min={0}
                        value={rowValues?.density} error={errors?.[`layers.${row.id}.density`]} max={100}
                        onChange={(value) => updateLayer(row, index, "density", value)} />
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {lastPage > 0 ? (
        <div className="flex items-center justify-between gap-2 border-t px-3 py-2">
          <span className="text-xs text-muted-foreground" aria-live="polite">{offset + 1}–{end} of {layout.length} layers</span>
          <div className="flex gap-2">
            <Button type="button" size="sm" variant="outline" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>Previous</Button>
            <Button type="button" size="sm" variant="outline" disabled={currentPage === lastPage} onClick={() => setPage(currentPage + 1)}>Next</Button>
          </div>
        </div>
      ) : null}
    </section>
  );
}

function SubstrateNumberInput({ id, label, value, error, min, max, onChange }: {
  id: string;
  label: string;
  value: unknown;
  error?: string;
  min?: number;
  max?: number;
  onChange: (value: unknown) => void;
}) {
  return (
    <input id={id} aria-label={label} aria-invalid={error ? true : undefined} title={error}
      className={cn(valueFieldInputClass, "min-w-0 tabular-nums", error && "border-destructive")}
      type="number" step="any" min={min} max={max}
      value={typeof value === "number" || typeof value === "string" ? value : ""}
      onChange={(event) => onChange(coercePrimitiveValue(event.currentTarget.value, "float"))} />
  );
}

export function updateSubstrateLayout(values: Record<string, unknown>): Record<string, unknown> {
  const layout = substrateLayout(values);
  if (!layout) return values;
  return { ...values, layers: { items: layerItems(values).filter((item) => includesLayer(layout, item.itemId)) } };
}

function layerItems(values: Record<string, unknown>): RepeatableGroupValue["items"] {
  return isRepeatableGroupValue(values.layers) ? values.layers.items : [];
}

function substrateLayout(values: Record<string, unknown>): Layout | null {
  const { family, topCount: top, bottomCount: bottom, coreLayerCount } = values;
  if (family !== "slc-single" && family !== "mlc-single" && family !== "mlc-dual") return null;
  if (!isCount(top) || !isCount(bottom)) return null;
  const middle = family === "slc-single" ? 2 : family === "mlc-dual" ? 6 : coreLayerCount;
  if (!isCount(middle) || middle < 2 || middle % 2 !== 0 || (family === "mlc-single" && middle < 4)) return null;
  const middleRows = family === "mlc-dual" ? dualLayers.length : 2 * middle - 3;
  const length = 2 * (top + bottom) + 4 + middleRows;
  return Number.isSafeInteger(length) ? { family, top, bottom, middle, middleRows, length } : null;
}

function layerAt(layout: Layout, index: number): Layer {
  const { top, bottom, middleRows, family } = layout;
  if (index === 0) return layer("top-sr", "Top SR");
  if (index === layout.length - 1) return layer("bottom-sr", "Bottom SR");
  const middleStart = 2 * top + 2;
  if (index < middleStart) {
    const sequence = Math.floor((index - 1) / 2) + 1;
    return index % 2 === 1 ? layer(`top-l-${sequence}`, `L${sequence}`, true) : layer(`top-d-${sequence}`, `D${sequence}`);
  }
  const middleIndex = index - middleStart;
  if (middleIndex < middleRows) {
    if (family === "mlc-dual") return dualLayers[middleIndex];
    const coreIndex = (middleRows - 1) / 2;
    if (middleIndex === coreIndex) return layer("core-1", "Core");
    if (middleIndex < coreIndex) {
      const sequence = Math.floor(middleIndex / 2) + 1;
      return middleIndex % 2 === 0
        ? layer(`upper-prepreg-${sequence}`, `Upper prepreg ${sequence}`)
        : layer(`uc-${sequence}`, `UC${sequence}`, true);
    }
    const position = middleIndex - coreIndex - 1;
    const sequence = Math.floor(position / 2) + 1;
    return position % 2 === 0
      ? layer(`lc-${sequence}`, `LC${sequence}`, true)
      : layer(`lower-prepreg-${sequence}`, `Lower prepreg ${sequence}`);
  }
  const position = middleIndex - middleRows;
  const sequence = Math.floor(position / 2);
  return position % 2 === 0
    ? layer(`bottom-l-${bottom + 1 - sequence}`, `L${top + 2 + sequence}`, true)
    : layer(`bottom-d-${bottom - sequence}`, `D${top + 1 + sequence}`);
}

function includesLayer(layout: Layout, id: string): boolean {
  if (id === "top-sr" || id === "bottom-sr" || id === "core-1") return true;
  const match = /^(.+)-([1-9]\d*)$/.exec(id);
  const index = Number(match?.[2]);
  switch (match?.[1]) {
    case "top-l": return index <= layout.top + 1;
    case "top-d": return index <= layout.top;
    case "bottom-l": return index <= layout.bottom + 1;
    case "bottom-d": return index <= layout.bottom;
  }
  if (layout.family === "mlc-dual") return dualLayers.some((row) => row.id === id);
  const limit = layout.middle / 2 - 1;
  return ["uc", "lc", "upper-prepreg", "lower-prepreg"].includes(match?.[1] ?? "") && index <= limit;
}

function isCount(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function layer(id: string, label: string, copper = false): Layer {
  return { id, label, copper };
}
