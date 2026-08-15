"use client";

import { ChevronRightIcon } from "lucide-react";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";

/**
 * The template a trigger renders its input from, folded away.
 *
 * The same shape as `tools/tool-registration.tsx` and for the same reason: a `<details>` cost
 * nothing and looked like nothing, and the trigger page is a server component that should not
 * become a client one to fold a panel.
 */
export function TriggerTemplate({ template, label }: { template: string; label: string }) {
  return (
    <Collapsible className="group mt-4">
      <CollapsibleTrigger className="flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground">
        <ChevronRightIcon className="size-3.5 transition-transform group-data-[state=open]:rotate-90" />
        {label}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <pre className="mt-2 overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs">
          {template}
        </pre>
      </CollapsibleContent>
    </Collapsible>
  );
}
