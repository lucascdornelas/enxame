import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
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
      // Archived agents included, and shown greyed out below. Hiding them entirely would
      // make "where did my agent go?" a question with no answer on this screen — and this is
      // the only screen that can bring one back.
      api.listAgents({ includeArchived: true }),
      api.listTools(),
      api.listProviders(),
    ]);
  } catch (thrown) {
    return <ApiFailure title={say("nav.agents")} error={thrown} />;
  }
  const byId = new Map(tools.map((tool) => [tool.id, tool]));

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{say("nav.agents")}</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">{say("agents.intro")}</p>

      <AgentForm
        tools={tools.map((tool) => ({ id: tool.id, name: tool.name }))}
        providers={providers}
      />

      <ul className="mt-8 space-y-3">
        {agents.map((agent) => (
          <li
            key={agent.id}
            // Dimmed rather than hidden: an archived agent is still in this list, and the
            // difference between "put away" and "not there" is what stops somebody
            // registering a second agent under a name they cannot use.
            className={`rounded border border-foreground/15 p-4 ${
              agent.status === "archived" ? "opacity-60" : ""
            }`}
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{agent.name}</span>
              {agent.status !== "active" && (
                // The run route refuses anything that is not active, so a paused agent
                // rejects every trigger with `agent_paused`. Reading that on the run rather
                // than here would send the operator looking for a fault in the worker.
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
                  {agent.status}
                </span>
              )}
              {/* The provider is shown beside the model now that there is more than one of
                  them: `model` is a free string on the API's side, so an agent can carry an
                  identifier that names no provider at all, and the pair is what says which
                  client a run will build. */}
              <span className="ml-auto font-mono text-xs text-foreground/60">
                {agent.provider}/{agent.model}
              </span>
            </div>

            <p className="mt-2 text-sm whitespace-pre-wrap text-foreground/70">{agent.objective}</p>

            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
              {agent.tool_ids.length === 0 && (
                <span className="text-foreground/50">{say("agents.noTools")}</span>
              )}
              {agent.tool_ids.map((toolId) => {
                const tool = byId.get(toolId);
                // A tool that is switched off is still attached, and `AgentOut` keeps it in
                // the list for exactly this: an agent silently missing a capability is
                // indistinguishable from one that never had it, and re-enabling is then the
                // repair nobody can find.
                return (
                  <span
                    key={toolId}
                    className={`rounded px-2 py-0.5 font-mono ${
                      tool?.enabled === false
                        ? "bg-amber-500/20 text-amber-700 dark:text-amber-300"
                        : "bg-foreground/10"
                    }`}
                    title={tool?.enabled === false ? say("agents.toolDisabled") : undefined}
                  >
                    {tool?.name ?? toolId}
                  </span>
                );
              })}
            </div>

            <Link
              href={`/agents/${agent.id}`}
              className="mt-3 inline-block text-sm underline underline-offset-4"
            >
              {say("common.open")}
            </Link>

            <AgentActions
              agent={agent}
              tools={tools.map((tool) => ({ id: tool.id, name: tool.name }))}
              providers={providers}
            />
          </li>
        ))}
      </ul>

      {agents.length === 0 && (
        <p className="mt-8 text-sm text-foreground/60">{say("agents.empty")}</p>
      )}
    </main>
  );
}
