"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronDown, ChevronLeft, ChevronRight, Plus, Search, Workflow } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { ProcessFlow } from "@/lib/process-flow/types";
import { FlowRow, flowOwnerLabel } from "./flow-row";

export type FlowListData =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; flows: ProcessFlow[] };

const PAGE_SIZE = 10;
const collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

export function FlowList({ data, onRetry, onFlowChange }: {
  data: FlowListData;
  onRetry: () => void;
  onFlowChange: (id: string, next: ProcessFlow | null) => void;
}) {
  const listHeading = React.useRef<HTMLHeadingElement>(null);
  const [search, setSearch] = React.useState("");
  const [sort, setSort] = React.useState("name-asc");
  const [pageIndex, setPageIndex] = React.useState(0);
  const query = search.trim().toLowerCase();
  const matches = React.useMemo(() => {
    if (data.status !== "ready") return [];
    return data.flows
      .filter((flow) =>
        flow.name.toLowerCase().includes(query) || flowOwnerLabel(flow).toLowerCase().includes(query))
      .sort((first, second) => {
        const byOwner = sort === "owner" ? collator.compare(flowOwnerLabel(first), flowOwnerLabel(second)) : 0;
        const byName = collator.compare(first.name, second.name);
        return byOwner || (sort === "name-desc" ? -byName : byName) || first.id.localeCompare(second.id);
      });
  }, [data, query, sort]);

  const lastPage = Math.max(0, Math.ceil(matches.length / PAGE_SIZE) - 1);
  const page = Math.min(pageIndex, lastPage);
  const first = page * PAGE_SIZE;
  const visible = matches.slice(first, first + PAGE_SIZE);
  const total = data.status === "ready" ? data.flows.length : 0;
  const count = query ? `${matches.length} of ${total} flows` : `${total} ${total === 1 ? "flow" : "flows"}`;

  return (
    <section className="py-6" aria-labelledby="flows-heading">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 ref={listHeading} id="flows-heading" tabIndex={-1} className="text-xl font-semibold tracking-tight sm:text-2xl">Process flows</h2>
          {data.status === "ready" && <p className="mt-1 text-sm text-muted-foreground">{count}</p>}
        </div>
        <Button asChild className="max-[380px]:px-3">
          <Link href="/flow-editor"><Plus aria-hidden="true" />Create Flow</Link>
        </Button>
      </div>

      {data.status === "loading" && (
        <div role="status" className="rounded-lg border bg-card p-4">
          <span className="sr-only">Loading flows…</span>
          <div aria-hidden="true" className="space-y-3 motion-safe:animate-pulse">
            {[0, 1, 2].map((item) => <div key={item} className="h-8 rounded-md bg-muted" />)}
          </div>
        </div>
      )}

      {data.status === "error" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <p role="alert">{data.message}</p>
          <Button type="button" size="sm" variant="outline" onClick={onRetry}>Retry</Button>
        </div>
      )}

      {data.status === "ready" && total === 0 && (
        <div className="rounded-lg border bg-card px-4 py-10 text-center">
          <Workflow aria-hidden="true" className="mx-auto size-6 text-primary" />
          <h3 className="mt-3 text-sm font-semibold">No process flows</h3>
          <p className="mt-1 text-sm text-muted-foreground">Create a flow to define its topology and recipes.</p>
        </div>
      )}

      {total > 0 && (
        <>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <label className="relative w-full min-w-0 min-[381px]:max-w-[22.5rem] min-[381px]:flex-[1_1_12rem]">
              <span className="sr-only">Search by name or owner</span>
              <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <input
                type="search"
                placeholder="Search by name or owner…"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setPageIndex(0);
                }}
                className="h-11 w-full rounded-md border border-input bg-card pl-9 pr-3 text-base placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring min-[621px]:h-9 min-[621px]:text-sm"
              />
            </label>
            <label className="relative">
              <span className="sr-only">Sort flows</span>
              <select
                value={sort}
                onChange={(event) => {
                  setSort(event.target.value);
                  setPageIndex(0);
                }}
                className="h-11 appearance-none rounded-md border border-input bg-card pl-3 pr-8 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring min-[621px]:h-9 min-[621px]:text-sm"
              >
                <option value="name-asc">Name A–Z</option>
                <option value="name-desc">Name Z–A</option>
                <option value="owner">Owner A–Z</option>
              </select>
              <ChevronDown aria-hidden="true" className="pointer-events-none absolute right-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            </label>
          </div>

          <div className="rounded-lg border bg-card shadow-sm">
            {visible.length > 0 ? (
              <table role="table" aria-labelledby="flows-heading" className="block w-full table-fixed border-separate border-spacing-0 min-[621px]:table">
                <colgroup className="hidden min-[621px]:table-column-group">
                  <col />
                  <col className="w-[16%]" />
                  <col className="w-[18%]" />
                  <col className="w-[13%]" />
                  <col className="w-[13%]" />
                  <col className="w-14" />
                </colgroup>
                <thead role="rowgroup" className="sr-only text-left text-xs text-muted-foreground min-[621px]:not-sr-only">
                  <tr role="row" className="[&>th]:border-b [&>th]:bg-muted/40 [&>th]:px-3.5 [&>th]:py-2.5 [&>th]:font-semibold">
                    <th scope="col" role="columnheader" className="rounded-tl-lg">Name</th>
                    <th scope="col" role="columnheader">Family</th>
                    <th scope="col" role="columnheader">Owner</th>
                    <th scope="col" role="columnheader">Version</th>
                    <th scope="col" role="columnheader">Revision</th>
                    <th scope="col" role="columnheader" className="rounded-tr-lg"><span className="sr-only">Options</span></th>
                  </tr>
                </thead>
                <tbody role="rowgroup" className="block min-[621px]:table-row-group">
                  {visible.map((flow, index) => (
                    <FlowRow key={flow.id} flow={flow} menuAbove={index > 0 && index >= visible.length - 2}
                      listHeading={listHeading} onFlowChange={onFlowChange} />
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="border-b px-4 py-9 text-center">
                <h3 className="text-sm font-semibold">No matching flows</h3>
                <p className="mt-1 text-sm text-muted-foreground">Try another name or owner.</p>
              </div>
            )}
            <footer className="flex items-center justify-between gap-3 px-3 py-2">
              <p role="status" className="text-xs tabular-nums text-muted-foreground">
                {visible.length ? `${first + 1}–${first + visible.length} of ${matches.length}` : "0 flows"}
              </p>
              <nav aria-label="Flow pages" className="flex gap-1.5">
                <Button type="button" variant="outline" size="icon" aria-label="Previous page"
                  className="size-11 hover:bg-muted hover:text-foreground aria-disabled:pointer-events-none aria-disabled:opacity-50 min-[621px]:size-8" aria-disabled={page === 0}
                  onClick={() => { if (page > 0) setPageIndex(page - 1); }}>
                  <ChevronLeft aria-hidden="true" />
                </Button>
                <Button type="button" variant="outline" size="icon" aria-label="Next page"
                  className="size-11 hover:bg-muted hover:text-foreground aria-disabled:pointer-events-none aria-disabled:opacity-50 min-[621px]:size-8" aria-disabled={page === lastPage}
                  onClick={() => { if (page < lastPage) setPageIndex(page + 1); }}>
                  <ChevronRight aria-hidden="true" />
                </Button>
              </nav>
            </footer>
          </div>
        </>
      )}
    </section>
  );
}
