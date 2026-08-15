"use client";

import { ChevronRightIcon } from "lucide-react";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Tool } from "@/lib/api";

/**
 * The two JSON documents a tool was registered with, folded away.
 *
 * A client component because `Collapsible` is one, and a component of its own so the tools
 * page can stay a server component — the alternative is marking the whole list `"use client"`
 * to fold a panel.
 *
 * It replaces a `<details>`, which cost nothing and looked like nothing. What is gained is a
 * trigger that matches every other control on the screen and an arrow that says which way it
 * turns; what is lost is working without JavaScript, on a panel that shows a registration the
 * operator themself typed.
 */
export function ToolRegistration({ tool, label }: { tool: Tool; label: string }) {
  return (
    <Collapsible className="group">
      <CollapsibleTrigger className="flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground">
        <ChevronRightIcon className="size-3.5 transition-transform group-data-[state=open]:rotate-90" />
        {label}
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-3 grid gap-3 sm:grid-cols-2">
        {(
          [
            ["input_schema", tool.input_schema],
            ["config", tool.config],
          ] as const
        ).map(([name, document]) => (
          <div key={name}>
            <p className="font-mono text-xs text-muted-foreground">{name}</p>
            <pre className="mt-1 overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs">
              {JSON.stringify(document, null, 2)}
            </pre>
          </div>
        ))}
      </CollapsibleContent>
    </Collapsible>
  );
}
