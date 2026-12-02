"use client";

import * as React from "react";
import { FlowMembersDialog } from "@/components/flow-members/flow-members-dialog";
import { Button } from "@/components/ui/button";
import type { ProcessFlow } from "@/lib/process-flow/types";

export function FlowMembers({ flow }: { flow: ProcessFlow }) {
  const [open, setOpen] = React.useState(false);
  const trigger = React.useRef<HTMLButtonElement>(null);

  return <>
    <Button ref={trigger} type="button" variant="outline" size="sm" aria-haspopup="dialog" onClick={() => setOpen(true)}>
      Permission Management
    </Button>
    {open && <FlowMembersDialog flow={flow} onClose={() => setOpen(false)} returnFocus={trigger} />}
  </>;
}
