"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronDown, CircleDot, Settings, Shapes, Workflow, Wrench, type LucideIcon } from "lucide-react";

import { ApplicationSessionControls } from "@/components/auth/application-session";
import type { GeometryGeneratorDefinition } from "@/components/geometry-generator/geometry-generator-contracts";
import {
  catalogGeneratorHref,
  generatorDisplayName,
  generatorsForPlacement,
} from "@/components/geometry-generator/geometry-generator-placements";
import { GeometryGeneratorIcon } from "@/components/geometry-generator/geometry-generator-registry";
import { Button, buttonVariants } from "@/components/ui/button";
import { loadBootstrap } from "@/lib/process-flow-api";
import type { ProcessFlow } from "@/lib/process-flow/types";
import { cn } from "@/lib/utils";
import { FlowList, type FlowListData } from "./flow-list";

type HomeData = FlowListData & { geometryGenerators?: GeometryGeneratorDefinition[] };

function HomeMenu({ label, icon: Icon, children }: {
  label: string;
  icon: LucideIcon;
  children: React.ReactNode;
}) {
  const details = React.useRef<HTMLDetailsElement>(null);
  const summary = React.useRef<HTMLElement>(null);

  React.useEffect(() => {
    function closeOnOutsideClick(event: PointerEvent) {
      const menu = details.current;
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false;
    }

    document.addEventListener("pointerdown", closeOnOutsideClick);
    return () => document.removeEventListener("pointerdown", closeOnOutsideClick);
  }, []);

  return (
    <details ref={details} className="relative"
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) {
          event.currentTarget.open = false;
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && event.currentTarget.open) {
          event.preventDefault();
          event.currentTarget.open = false;
          summary.current?.focus();
        }
      }}>
      <summary ref={summary}
        className={cn(buttonVariants({ size: "sm", variant: "ghost" }),
          "cursor-pointer list-none gap-1 px-2 text-muted-foreground hover:bg-muted hover:text-foreground max-[380px]:px-1.5 [&::-webkit-details-marker]:hidden")}>
        <Icon aria-hidden="true" />{label}<ChevronDown aria-hidden="true" className="!size-3" />
      </summary>
      <div className="absolute left-0 top-full z-40 mt-1 w-44 rounded-md border bg-popover p-1 text-popover-foreground shadow-lg [&>a]:h-auto [&>a]:min-h-8 [&>a]:w-full [&>a]:justify-start [&>a]:py-1.5"
        onClick={(event) => {
          if ((event.target as Element).closest("a") && details.current) details.current.open = false;
        }}>
        {children}
      </div>
    </details>
  );
}

export default function Home() {
  const [homeData, setHomeData] = React.useState<HomeData>({ status: "loading" });
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    let active = true;
    void loadBootstrap().then((payload) => {
      if (active) setHomeData({
        status: "ready",
        flows: payload.processFlows,
        geometryGenerators: generatorsForPlacement(payload.geometryGenerators, "home"),
      });
    }).catch((error: unknown) => {
      if (active) setHomeData({
        status: "error",
        message: error instanceof Error ? error.message : "Unable to load API data.",
      });
    });
    return () => { active = false; };
  }, [attempt]);

  function applyFlowChange(id: string, next: ProcessFlow | null) {
    setHomeData((current) => {
      if (current.status !== "ready") return current;
      return {
        ...current,
        flows: next
          ? current.flows.map((flow) => flow.id === id ? next : flow)
          : current.flows.filter((flow) => flow.id !== id),
      };
    });
  }

  return (
    <main className="min-h-screen bg-background text-foreground">
      <header className="border-b bg-card">
        <div className="mx-auto flex w-full max-w-7xl flex-wrap items-center justify-between gap-x-5 gap-y-2 px-3 py-3 sm:px-6 lg:px-8">
          <div className="mr-auto flex items-center gap-2">
            <Workflow aria-hidden="true" className="size-5 text-primary" />
            <h1 className="text-lg font-semibold">Process Flow</h1>
          </div>
          <div className="flex min-w-0 max-w-full flex-wrap items-center gap-x-3 gap-y-2">
            <nav aria-label="Process Flow tools" className="flex max-w-full flex-wrap items-center gap-1 max-[380px]:gap-0.5">
              <HomeMenu label="Geometry" icon={Shapes}>
                <Button asChild size="sm" variant="ghost">
                  <Link href="/geometry-editor"><Shapes aria-hidden="true" />Geometry editor</Link>
                </Button>
                {homeData.geometryGenerators?.map((definition) => (
                  <Button key={definition.id} asChild size="sm" variant="ghost">
                    <Link href={catalogGeneratorHref(definition)}>
                      <GeometryGeneratorIcon definition={definition} />
                      <span className="min-w-0 whitespace-normal text-left [overflow-wrap:anywhere]">Create {generatorDisplayName(definition)}</span>
                    </Link>
                  </Button>
                ))}
              </HomeMenu>
              <HomeMenu label="Tools" icon={Wrench}>
                <Button asChild size="sm" variant="ghost">
                  <Link href="/wafer-arrangement"><CircleDot aria-hidden="true" />Wafer arrangement</Link>
                </Button>
              </HomeMenu>
              <Button asChild size="sm" variant="ghost" className="gap-1 px-2 text-muted-foreground hover:bg-muted hover:text-foreground max-[380px]:px-1.5">
                <Link href="/management"><Settings aria-hidden="true" />Management</Link>
              </Button>
            </nav>
            <div className="min-w-0 min-[621px]:border-l min-[621px]:pl-3">
              <ApplicationSessionControls />
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto w-full max-w-7xl pl-3 pr-11 sm:pl-6 lg:pl-8 min-[1360px]:pr-8">
        <FlowList data={homeData} onFlowChange={applyFlowChange} onRetry={() => {
          setHomeData({ status: "loading" });
          setAttempt((current) => current + 1);
        }} />
      </div>
    </main>
  );
}
