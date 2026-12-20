import { SmartphoneIcon } from "lucide-react";
import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Agent, type ProviderCatalogue, type Tool } from "@/lib/api";

import { AgentActions } from "./agent-actions";
import { AgentForm } from "./agent-form";

// As on the tools screen: the list changes from the form beside it, and the build should not
// need a running API to compile a page.
export const dynamic = "force-dynamic";

export default async function AgentsPage() {
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1]) => t(dictionary, key);

  let agents: Agent[];
  let tools: Tool[];
  let providers: ProviderCatalogue;
  try {
    // In parallel: the form needs the tool catalogue to offer checkboxes, the list needs it
    // to turn each agent's `tool_ids` into names, and the form needs the providers to offer
    // only the ones this deployment holds a key for. One round trip either way.
    //
    // Fetched here rather than in the client component: `/providers` is a plain read that a
    // server component can make before the page is sent, and doing it in an effect would
    // render a provider box with nothing in it first — which is a select an operator can
    // reach and change before it knows what the choices are.
    [agents, tools, providers] = await Promise.all([
      // Archived agents included, and shown dimmed below. Hiding them entirely would make
      // "where did my agent go?" a question with no answer on this screen — and this is the
      // only screen that can bring one back.
      api.listAgents({ includeArchived: true }),
      api.listTools(),
      api.listProviders(),
    ]);
  } catch (thrown) {
    return <ApiFailure title={say("nav.agents")} error={thrown} />;
  }
  const byId = new Map(tools.map((tool) => [tool.id, tool]));

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <div className="flex flex-wrap items-center justify-between gap-4 mb-8">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{say("nav.agents")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{say("agents.intro")}</p>
        </div>
        <Button variant="outline" size="sm" asChild className="gap-2">
          <Link href="/channels/simulator">
            <SmartphoneIcon className="size-4" />
            <span>{say("channels.simulatorShortcut")}</span>
          </Link>
        </Button>
      </div>

      <AgentForm
        tools={tools.map((tool) => ({ id: tool.id, name: tool.name }))}
        agents={agents}
        providers={providers}
      />

      <ul className="mt-8 space-y-4">
        {agents.map((agent) => (
          <li key={agent.id}>
            <Card
              // Dimmed rather than hidden: an archived agent is still in this list, and the
              // difference between "put away" and "not there" is what stops somebody
              // registering a second agent under a name they cannot use.
              className={agent.status === "archived" ? "opacity-60" : undefined}
            >
              <CardHeader className="gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    href={`/agents/${agent.id}`}
                    className="font-medium underline-offset-4 hover:underline"
                  >
                    {agent.name}
                  </Link>
                  {agent.status !== "active" && (
                    // The run route refuses anything that is not active, so a paused agent
                    // rejects every trigger with `agent_paused`. Reading that on the run rather
                    // than here would send the operator looking for a fault in the worker.
                    <Badge variant="secondary" className="font-normal">
                      {agent.status}
                    </Badge>
                  )}
                  {/* The provider beside the model now that there is more than one of them:
                      `model` is a free string on the API's side, so an agent can carry an
                      identifier that names no provider at all, and the pair is what says which
                      client a run will build. */}
                  <span className="ml-auto font-mono text-xs text-muted-foreground">
                    {agent.provider}/{agent.model}
                  </span>
                </div>
                <p className="text-sm whitespace-pre-wrap text-muted-foreground">
                  {agent.objective}
                </p>
              </CardHeader>

              <CardContent>
                <div className="flex flex-wrap items-center gap-1.5">
                  {agent.tool_ids.length === 0 && (
                    <span className="text-xs text-muted-foreground">{say("agents.noTools")}</span>
                  )}
                  {agent.tool_ids.map((toolId) => {
                    const tool = byId.get(toolId);
                    // A tool that is switched off is still attached, and `AgentOut` keeps it
                    // in the list for exactly this: an agent silently missing a capability is
                    // indistinguishable from one that never had it, and re-enabling is then
                    // the repair nobody can find.
                    const withheld = tool?.enabled === false;
                    const badge = (
                      <Badge
                        variant={withheld ? "default" : "outline"}
                        className={`font-mono font-normal ${
                          withheld
                            ? "border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-300"
                            : ""
                        }`}
                      >
                        {tool?.name ?? toolId}
                      </Badge>
                    );
                    return withheld ? (
                      <Tooltip key={toolId}>
                        <TooltipTrigger asChild>{badge}</TooltipTrigger>
                        <TooltipContent className="max-w-xs">
                          {say("agents.toolDisabled")}
                        </TooltipContent>
                      </Tooltip>
                    ) : (
                      <span key={toolId}>{badge}</span>
                    );
                  })}
                </div>

                <AgentActions
                  agent={agent}
                  tools={tools.map((tool) => ({ id: tool.id, name: tool.name }))}
                  agents={agents}
                  providers={providers}
                />
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>

      {agents.length === 0 && (
        <Card className="mt-8">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {say("agents.empty")}
          </CardContent>
        </Card>
      )}
    </main>
  );
}
