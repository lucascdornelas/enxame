import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { api, type Agent, type Trigger } from "@/lib/api";
import { nextRunLabel } from "@/lib/forms";

import { ChainView } from "./chain";
import { TriggerActions } from "./trigger-actions";
import { TriggerForm } from "./trigger-form";

// The list changes whenever this page's own form is used, and the schedule column changes
// once a minute without anybody touching it. A prerendered copy would be wrong before it
// was shown.
export const dynamic = "force-dynamic";

const TYPE_BLURB: Record<string, string> = {
  cron: "Runs on a schedule.",
  webhook: "Runs when an external system posts to its URL.",
  agent_completion: "Runs when another agent finishes.",
  manual: "Runs only when somebody fires it.",
};

function agentName(agents: Agent[], id: string | null): string {
  if (id === null) return "—";
  return agents.find((agent) => agent.id === id)?.name ?? id;
}

/**
 * Whether this trigger will actually do anything if it fires.
 *
 * Offered in the same spirit as the provider select on the agent form: the interface should
 * say what it knows rather than let the operator find out from a failed run. A trigger
 * pointing at a paused agent is registered, enabled, scheduled — and every fire of it is
 * refused.
 */
function pausedTarget(agents: Agent[], trigger: Trigger): boolean {
  return agents.find((agent) => agent.id === trigger.agent_id)?.status === "paused";
}

export default async function TriggersPage() {
  let triggers: Trigger[];
  let agents: Agent[];
  try {
    [triggers, agents] = await Promise.all([api.listTriggers(), api.listAgents()]);
  } catch (thrown) {
    // The form is left off deliberately, as on the tools page: a screen that cannot list is
    // a screen that cannot show what a create did.
    return <ApiFailure title="Triggers" error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">Triggers</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">
        A trigger starts a run without anybody clicking: on a schedule, when an external
        system posts to a URL, or when another agent finishes.
      </p>

      <TriggerForm agents={agents} />

      <ChainView triggers={triggers} agents={agents} />

      <ul className="mt-8 space-y-3">
        {triggers.map((trigger) => (
          <li key={trigger.id} className="rounded border border-foreground/15 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-foreground/10 px-2 py-0.5 text-xs">{trigger.type}</span>
              <span className="font-medium">{trigger.name}</span>
              {trigger.enabled ? (
                <span className="rounded bg-foreground/5 px-2 py-0.5 text-xs text-foreground/60">
                  enabled
                </span>
              ) : (
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
                  disabled
                </span>
              )}
              {pausedTarget(agents, trigger) && (
                // Loud, and never absent: the trigger is otherwise indistinguishable from a
                // working one right up to the moment somebody asks why it produced nothing.
                <span
                  className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300"
                  title="Every run this trigger starts is refused while the agent is paused."
                >
                  target agent is paused
                </span>
              )}
            </div>

            <p className="mt-2 text-sm text-foreground/70">{TYPE_BLURB[trigger.type]}</p>

            <dl className="mt-3 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              <div className="flex gap-2">
                <dt className="text-foreground/60">Agent</dt>
                <dd>
                  <Link
                    href={`/agents/${trigger.agent_id}`}
                    className="underline underline-offset-2"
                  >
                    {agentName(agents, trigger.agent_id)}
                  </Link>
                </dd>
              </div>
              {trigger.type === "cron" && (
                <>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">Schedule</dt>
                    <dd className="font-mono">
                      {trigger.cron_expression} · {trigger.timezone}
                    </dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">Next run</dt>
                    <dd className="font-mono">{nextRunLabel(trigger)}</dd>
                  </div>
                </>
              )}
              {trigger.type === "agent_completion" && (
                <>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">Follows</dt>
                    <dd>{agentName(agents, trigger.source_agent_id)}</dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">On status</dt>
                    <dd className="font-mono">{(trigger.on_status ?? []).join(", ")}</dd>
                  </div>
                </>
              )}
              <div className="flex gap-2">
                <dt className="text-foreground/60">Last run</dt>
                <dd className="font-mono">{trigger.last_run_at ?? "never"}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-foreground/60">Runs it produced</dt>
                <dd>
                  <Link
                    href={`/agents/${trigger.agent_id}`}
                    className="underline underline-offset-2"
                  >
                    see the agent&apos;s history
                  </Link>
                </dd>
              </div>
            </dl>

            <details className="mt-3">
              <summary className="cursor-pointer text-xs text-foreground/60">
                Input template
              </summary>
              <pre className="mt-2 overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
                {trigger.input_template}
              </pre>
            </details>

            <TriggerActions
              id={trigger.id}
              name={trigger.name}
              type={trigger.type}
              enabled={trigger.enabled}
            />
          </li>
        ))}
      </ul>

      {triggers.length === 0 && (
        <p className="mt-8 text-sm text-foreground/60">
          No triggers yet. Every run so far was started by hand.
        </p>
      )}
    </main>
  );
}
