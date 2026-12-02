"use client";

import * as React from "react";
import Link from "next/link";
import { Ellipsis } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ProcessFlow } from "@/lib/process-flow/types";
import { cn } from "@/lib/utils";
import { FlowConfigurationDialog } from "./flow-configuration-dialog";

export function flowOwnerLabel(flow: ProcessFlow) {
  return flow.owner.trim() || "Unassigned";
}

export function FlowRow({ flow, menuAbove, listHeading, onFlowChange }: {
  flow: ProcessFlow;
  menuAbove: boolean;
  listHeading: React.RefObject<HTMLHeadingElement>;
  onFlowChange: (id: string, next: ProcessFlow | null) => void;
}) {
  const [open, setOpen] = React.useState<"menu" | "configuration" | null>(null);
  const flowLink = React.useRef<HTMLAnchorElement>(null);
  const options = React.useRef<HTMLDivElement>(null);
  const trigger = React.useRef<HTMLButtonElement>(null);
  const menuItem = React.useRef<HTMLButtonElement>(null);
  const menuId = React.useId();
  const menuOpen = open === "menu";
  const canConfigure = flow.canEdit || flow.canManageMembers;

  function applyFlowChange(next: ProcessFlow | null) {
    if (!next || !(next.canEdit || next.canManageMembers)) setOpen(null);
    onFlowChange(flow.id, next);
    requestAnimationFrame(() => {
      if (!trigger.current?.isConnected) (flowLink.current ?? listHeading.current)?.focus();
    });
  }

  React.useEffect(() => {
    if (!menuOpen) return;
    menuItem.current?.focus();
    function closeOnOutsideClick(event: PointerEvent) {
      if (!options.current?.contains(event.target as Node)) setOpen(null);
    }
    document.addEventListener("pointerdown", closeOnOutsideClick);
    return () => document.removeEventListener("pointerdown", closeOnOutsideClick);
  }, [menuOpen]);

  return (
    <tr role="row" className="grid grid-cols-[minmax(0,max-content)_minmax(0,max-content)_minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 border-b px-3 py-2.5 hover:bg-primary/5 focus-within:bg-primary/5 min-[621px]:table-row min-[621px]:border-0 min-[621px]:[&>*]:h-11 min-[621px]:[&>*]:border-b min-[621px]:[&>*]:px-3.5 min-[621px]:[&>*]:py-1.5">
      <th scope="row" role="rowheader" className="col-span-3 row-start-1 min-w-0 text-left text-sm font-semibold [overflow-wrap:anywhere]">
        <Link ref={flowLink} href={`/flow-editor?flowId=${encodeURIComponent(flow.id)}`}
          className="rounded-sm hover:text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          {flow.name}
        </Link>
      </th>
      <td role="cell" className="col-span-3 row-start-2 min-w-0 text-xs text-muted-foreground [overflow-wrap:anywhere] min-[621px]:text-sm">
        <span aria-hidden="true" className="min-[621px]:hidden">Family · </span>
        {flow.family ?? "Unclassified"}
      </td>
      <td role="cell" className="col-start-1 row-start-3 min-w-0 text-xs text-muted-foreground [overflow-wrap:anywhere] min-[621px]:text-sm">
        {flowOwnerLabel(flow)}
      </td>
      <td role="cell" className="col-start-2 row-start-3 min-w-0 text-xs [overflow-wrap:anywhere]">
        <Badge variant="outline" className="max-w-full bg-muted/40 px-1.5 font-medium">{flow.version}</Badge>
      </td>
      <td role="cell" className="col-start-3 row-start-3 min-w-0 text-xs tabular-nums text-muted-foreground [overflow-wrap:anywhere] min-[621px]:text-sm">
        r{flow.revision}
      </td>
      <td role="cell" className="col-start-4 row-span-3 row-start-1 w-11 min-[621px]:w-auto min-[621px]:!px-2 min-[621px]:!py-0">
        {canConfigure && (
          <div ref={options} className="relative flex justify-end"
            onBlur={(event) => {
              if (menuOpen && !event.currentTarget.contains(event.relatedTarget)) setOpen(null);
            }}>
            <Button ref={trigger} type="button" variant="ghost" size="icon"
              className="size-11 shrink-0 text-muted-foreground hover:bg-muted hover:text-foreground min-[621px]:size-8"
              aria-label={`Options for ${flow.name}`} aria-haspopup="menu" aria-expanded={menuOpen}
              aria-controls={menuOpen ? menuId : undefined}
              onClick={() => setOpen(menuOpen ? null : "menu")}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                  event.preventDefault();
                  setOpen("menu");
                }
              }}>
              <Ellipsis aria-hidden="true" />
            </Button>
            {menuOpen && (
              <div id={menuId} role="menu" aria-label={`Options for ${flow.name}`}
                className={cn("absolute right-0 z-30 w-max rounded-md border bg-popover p-1 text-popover-foreground shadow-lg",
                  menuAbove ? "bottom-full mb-1" : "top-full mt-1")}
                onKeyDown={(event) => {
                  if (event.key === "Escape" || (event.key === "Tab" && event.shiftKey)) {
                    event.preventDefault();
                    setOpen(null);
                    trigger.current?.focus();
                  }
                  if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) event.preventDefault();
                }}>
                <button ref={menuItem} type="button" role="menuitem" tabIndex={-1} aria-haspopup="dialog"
                  className="w-full whitespace-nowrap rounded px-3 py-2 text-left text-sm hover:bg-muted focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                  onClick={() => setOpen("configuration")}>
                  Configuration
                </button>
              </div>
            )}
          </div>
        )}
        {canConfigure && open === "configuration" && (
          <FlowConfigurationDialog flow={flow} onClose={() => setOpen(null)} onFlowChange={applyFlowChange}
            returnFocus={trigger} />
        )}
      </td>
    </tr>
  );
}
