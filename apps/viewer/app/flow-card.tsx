"use client";

import * as React from "react";
import Link from "next/link";
import { Ellipsis } from "lucide-react";

import { FlowMembersDialog } from "@/components/flow-members/flow-members-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ProcessFlow } from "@/lib/process-flow/types";
import { cn } from "@/lib/utils";

export function FlowCard({ flow }: { flow: ProcessFlow }) {
  const [open, setOpen] = React.useState<"menu" | "members" | null>(null);
  const options = React.useRef<HTMLDivElement>(null);
  const trigger = React.useRef<HTMLButtonElement>(null);
  const menuItem = React.useRef<HTMLButtonElement>(null);
  const menuId = React.useId();
  const menuOpen = open === "menu";

  React.useEffect(() => {
    if (!menuOpen) return;
    menuItem.current?.focus();
    function closeOnOutsideClick(event: PointerEvent) {
      if (!options.current?.contains(event.target as Node)) setOpen(null);
    }
    document.addEventListener("pointerdown", closeOnOutsideClick);
    return () => document.removeEventListener("pointerdown", closeOnOutsideClick);
  }, [menuOpen]);

  return <>
    <div className="relative min-w-0">
      <Link href={`/flow-editor?flowId=${encodeURIComponent(flow.id)}`}
        className={cn("grid h-full min-h-28 grid-cols-[minmax(0,7fr)_minmax(0,3fr)] items-center rounded-md border bg-white p-5 shadow-sm transition hover:border-primary/60 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
          flow.canManageMembers && "pr-14")}>
        <div className="min-w-0 pr-4">
          <h3 className="truncate text-base font-semibold" title={flow.name}>{flow.name}</h3>
          <Badge variant="outline" className="mt-2">r{flow.revision}</Badge>
        </div>
        <div className="min-w-0 text-right">
          <Badge variant="outline">{flow.version}</Badge>
          <p className="mt-2 truncate text-xs text-muted-foreground" title={flow.owner}>
            {flow.owner || "Unassigned"}
          </p>
        </div>
      </Link>
      {flow.canManageMembers && (
        <div ref={options} className="absolute right-2 top-2"
          onBlur={(event) => {
            if (menuOpen && !event.currentTarget.contains(event.relatedTarget)) setOpen(null);
          }}>
          <Button ref={trigger} type="button" variant="ghost" size="icon"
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
              className="absolute right-0 top-full z-30 mt-1 w-48 rounded-md border bg-white p-1 shadow-lg"
              onKeyDown={(event) => {
                if (event.key === "Escape" || (event.key === "Tab" && event.shiftKey)) {
                  event.preventDefault();
                  setOpen(null);
                  trigger.current?.focus();
                }
                if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) event.preventDefault();
              }}>
              <button ref={menuItem} type="button" role="menuitem" tabIndex={-1} aria-haspopup="dialog"
                className="w-full rounded px-3 py-2 text-left text-sm hover:bg-accent focus-visible:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                onClick={() => setOpen("members")}>
                Permission Management
              </button>
            </div>
          )}
        </div>
      )}
    </div>
    {flow.canManageMembers && open === "members" && (
      <FlowMembersDialog flow={flow} onClose={() => setOpen(null)} returnFocus={trigger} />
    )}
  </>;
}
