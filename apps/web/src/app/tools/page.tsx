import { ApiFailure } from "@/components/api-failure";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Tool } from "@/lib/api";

import { ToolActions } from "./tool-actions";
import { ToolForm } from "./tool-form";
import { ToolRegistration } from "./tool-registration";

// The catalogue changes whenever this page's own form is used, so a prerendered copy would
// be wrong before it was shown. It also keeps the build from calling an API that need not be
// running to compile the app.
export const dynamic = "force-dynamic";

export default async function ToolsPage() {
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1]) => t(dictionary, key);

  let tools: Tool[];
  try {
    tools = await api.listTools();
  } catch (thrown) {
    // The form is left off deliberately: a screen that cannot list is a screen that cannot
    // show what a create did, and offering one is offering to lose what was typed into it.
    return <ApiFailure title={say("tools.title")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{say("tools.title")}</h1>
      <p className="mt-1 mb-8 text-sm text-muted-foreground">{say("tools.intro")}</p>

      <ToolForm />

      <ul className="mt-8 space-y-4">
        {tools.map((tool) => (
          <li key={tool.id}>
            <Card>
              <CardHeader className="gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  {/* The name in the mono face, because it is an identifier the model calls
                      by — not a title somebody chose to read. */}
                  <span className="font-mono font-medium">{tool.name}</span>
                  <Badge variant="outline" className="font-mono font-normal">
                    {tool.kind}
                  </Badge>
                  {!tool.enabled && (
                    // Shown only when off, and never absent then: a disabled tool is dropped
                    // before it can be bound to any agent's model, so an agent that lists it
                    // silently cannot call it. Two rows that look identical is how that
                    // becomes unexplainable. The enabled case needs no badge — it is what
                    // every other row already is.
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Badge className="border-amber-500/40 bg-amber-500/15 font-normal text-amber-700 dark:text-amber-300">
                          {say("tools.disabled")}
                        </Badge>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-xs">
                        {say("tools.disabledHint")}
                      </TooltipContent>
                    </Tooltip>
                  )}
                </div>
                <p className="text-sm text-muted-foreground">{tool.description}</p>
              </CardHeader>

              <CardContent>
                <ToolRegistration tool={tool} label={say("tools.registration")} />
                <ToolActions tool={tool} />
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>

      {tools.length === 0 && (
        <Card className="mt-8">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {say("tools.empty")}
          </CardContent>
        </Card>
      )}
    </main>
  );
}
