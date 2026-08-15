import Link from "next/link";

import { ApiFailure } from "@/components/api-failure";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { t, type MessageKey } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type Agent, type Trigger } from "@/lib/api";
import { nextRunLabel } from "@/lib/forms";

import { ChainView } from "./chain";
import { TriggerActions } from "./trigger-actions";
import { TriggerForm } from "./trigger-form";
import { TriggerTemplate } from "./trigger-template";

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
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{say("nav.triggers")}</h1>
      <p className="mt-1 mb-8 text-sm text-muted-foreground">{say("triggers.intro")}</p>

      <TriggerForm agents={agents} />

      <ChainView triggers={triggers} agents={agents} />

      <ul className="mt-8 space-y-4">
        {triggers.map((trigger) => (
          <li key={trigger.id}>
            <Card>
              <CardHeader className="gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{trigger.name}</span>
                  <Badge variant="outline" className="font-mono font-normal">
                    {trigger.type}
                  </Badge>
                  {/* Only the off state gets a badge. A trigger that is on is what every
                      other row already is, and a badge on every row is a badge nobody
                      reads — leaving the one that means "this fires nothing" to compete. */}
                  {!trigger.enabled && (
                    <Badge className="border-amber-500/40 bg-amber-500/15 font-normal text-amber-700 dark:text-amber-300">
                      {say("triggers.disabledBadge")}
                    </Badge>
                  )}
                  {pausedTarget(agents, trigger) && (
                    // Loud, and never absent: the trigger is otherwise indistinguishable from
                    // a working one right up to the moment somebody asks why it produced
                    // nothing.
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Badge className="border-amber-500/40 bg-amber-500/15 font-normal text-amber-700 dark:text-amber-300">
                          {say("triggers.pausedTarget")}
                        </Badge>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-xs">
                        {say("triggers.pausedTargetHint")}
                      </TooltipContent>
                    </Tooltip>
                  )}
                </div>
                <p className="text-sm text-muted-foreground">{say(TYPE_BLURB[trigger.type])}</p>
              </CardHeader>

              <CardContent>
                <dl className="grid gap-x-6 gap-y-1.5 text-xs sm:grid-cols-2">
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">{say("field.agent")}</dt>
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
                        <dt className="text-muted-foreground">{say("triggers.schedule")}</dt>
                        <dd className="font-mono">
                          {trigger.cron_expression} · {trigger.timezone}
                        </dd>
                      </div>
                      <div className="flex gap-2">
                        <dt className="text-muted-foreground">{say("triggers.nextRun")}</dt>
                        <dd className="font-mono tabular-nums">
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
                        <dt className="text-muted-foreground">{say("triggers.follows")}</dt>
                        <dd>{agentName(agents, trigger.source_agent_id)}</dd>
                      </div>
                      <div className="flex gap-2">
                        <dt className="text-muted-foreground">{say("field.onStatus")}</dt>
                        <dd className="font-mono">{(trigger.on_status ?? []).join(", ")}</dd>
                      </div>
                    </>
                  )}
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">{say("triggers.lastRun")}</dt>
                    <dd className="font-mono tabular-nums">
                      {trigger.last_run_at ?? say("triggers.never")}
                    </dd>
                  </div>
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">{say("triggers.runsProduced")}</dt>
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

                <TriggerTemplate
                  template={trigger.input_template}
                  label={say("triggers.inputTemplate")}
                />
                <TriggerActions trigger={trigger} agents={agents} />
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>

      {triggers.length === 0 && (
        <Card className="mt-8">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {say("triggers.empty")}
          </CardContent>
        </Card>
      )}
    </main>
  );
}
