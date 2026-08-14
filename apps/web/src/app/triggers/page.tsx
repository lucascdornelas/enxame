import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { t, type MessageKey } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Agent, type Trigger } from "@/lib/api";
import { nextRunLabel } from "@/lib/forms";

import { ChainView } from "./chain";
import { TriggerActions } from "./trigger-actions";
import { TriggerForm } from "./trigger-form";

// The list changes whenever this page's own form is used, and the schedule column changes
// once a minute without anybody touching it. A prerendered copy would be wrong before it
// was shown.
export const dynamic = "force-dynamic";

const TYPE_BLURB: Record<string, MessageKey> = {
  cron: "triggers.blurbCron",
  webhook: "triggers.blurbWebhook",
  agent_completion: "triggers.blurbChained",
  manual: "triggers.blurbManual",
};

const NEXT_RUN: Record<string, MessageKey> = {
  disabled: "triggers.nextDisabled",
  onDelivery: "triggers.nextOnDelivery",
  notScheduled: "triggers.nextNotScheduled",
};

function agentName(agents: Agent[], id: string | null): string {
  // An em dash rather than a word: there is nothing to translate about "no agent named", and
  // this column is read as a table.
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
  const { dictionary } = await messages();
  const say = (key: MessageKey, values?: Parameters<typeof t>[2]) => t(dictionary, key, values);

  let triggers: Trigger[];
  let agents: Agent[];
  try {
    [triggers, agents] = await Promise.all([api.listTriggers(), api.listAgents()]);
  } catch (thrown) {
    // The form is left off deliberately, as on the tools page: a screen that cannot list is
    // a screen that cannot show what a create did.
    return <ApiFailure title={say("nav.triggers")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{say("nav.triggers")}</h1>
      <p className="mt-2 mb-6 text-sm text-foreground/60">{say("triggers.intro")}</p>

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
                  {say("triggers.enabledBadge")}
                </span>
              ) : (
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
                  {say("triggers.disabledBadge")}
                </span>
              )}
              {pausedTarget(agents, trigger) && (
                // Loud, and never absent: the trigger is otherwise indistinguishable from a
                // working one right up to the moment somebody asks why it produced nothing.
                <span
                  className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300"
                  title={say("triggers.pausedTargetHint")}
                >
                  {say("triggers.pausedTarget")}
                </span>
              )}
            </div>

            <p className="mt-2 text-sm text-foreground/70">{say(TYPE_BLURB[trigger.type])}</p>

            <dl className="mt-3 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              <div className="flex gap-2">
                <dt className="text-foreground/60">{say("field.agent")}</dt>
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
                    <dt className="text-foreground/60">{say("triggers.schedule")}</dt>
                    <dd className="font-mono">
                      {trigger.cron_expression} · {trigger.timezone}
                    </dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">{say("triggers.nextRun")}</dt>
                    <dd className="font-mono">
                      {(() => {
                        const next = nextRunLabel(trigger);
                        return next.kind === "at" ? next.when : say(NEXT_RUN[next.kind]);
                      })()}
                    </dd>
                  </div>
                </>
              )}
              {trigger.type === "agent_completion" && (
                <>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">{say("triggers.follows")}</dt>
                    <dd>{agentName(agents, trigger.source_agent_id)}</dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-foreground/60">{say("field.onStatus")}</dt>
                    <dd className="font-mono">{(trigger.on_status ?? []).join(", ")}</dd>
                  </div>
                </>
              )}
              <div className="flex gap-2">
                <dt className="text-foreground/60">{say("triggers.lastRun")}</dt>
                <dd className="font-mono">{trigger.last_run_at ?? say("triggers.never")}</dd>
              </div>
              <div className="flex gap-2">
                <dt className="text-foreground/60">{say("triggers.runsProduced")}</dt>
                <dd>
                  <Link
                    href={`/agents/${trigger.agent_id}`}
                    className="underline underline-offset-2"
                  >
                    {say("triggers.seeHistory")}
                  </Link>
                </dd>
              </div>
            </dl>

            <details className="mt-3">
              <summary className="cursor-pointer text-xs text-foreground/60">
                {say("triggers.inputTemplate")}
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
        <p className="mt-8 text-sm text-foreground/60">{say("triggers.empty")}</p>
      )}
    </main>
  );
}
