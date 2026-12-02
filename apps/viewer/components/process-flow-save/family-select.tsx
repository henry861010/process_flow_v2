"use client";

import * as React from "react";
import { useFlowFamilies } from "@/lib/process-flow/use-flow-families";

export function FamilySelect({ value, disabled, onChange }: {
  value?: string | null; disabled: boolean; onChange: (family: string | null) => void;
}) {
  const { names, error, loading, refresh } = useFlowFamilies();
  return <div>
    <label className="block text-sm font-medium">Family
      <select className="mt-1 block h-9 w-full rounded-md border bg-background px-3"
        disabled={disabled || loading || Boolean(error)} value={value ?? ""}
        onChange={(event) => onChange(event.target.value || null)}>
        <option value="">Unclassified</option>
        {value && !names.includes(value) && <option value={value}>{value}</option>}
        {names.map((name) => <option key={name} value={name}>{name}</option>)}
      </select>
    </label>
    {error && <p role="alert" className="mt-1 text-sm text-destructive">{error} <button type="button" className="underline" onClick={refresh}>Retry</button></p>}
  </div>;
}
