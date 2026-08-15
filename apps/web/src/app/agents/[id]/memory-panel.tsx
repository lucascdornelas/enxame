"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Agent } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import { utcStamp } from "@/lib/runs";

/**
 * What the agent has learned across its runs (§5.3), and the two levers over it.
 *
 * The gap this closes was the second item on the Phase 3 verification's list of what to do
 * next. `AgentOut` has published the summary since that phase and `PATCH` has been able to
 * clear it — but no screen showed it, and this is **prompt content the operator never
 * wrote**: it is prepended to the system prompt of every run. An agent that learned
 * something wrong behaves oddly for a reason nobody can see, and the repair (clearing it)
 * was reachable only by hand-written HTTP.
 *
 * Two levers because they are two intentions. Switching memory off stops the learning *and*
 * stops the stored summary being read; clearing it forgets what was learned and carries on
 * learning. Neither is the other, and an agent that learned one wrong fact usually wants the
 * second.
 */
export function MemoryPanel({ agent }: { agent: Agent }) {
  const router = useRouter();
  const { t } = useI18n();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function attempt(write: () => Promise<unknown>) {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await write();
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <Card className="mt-8">
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-sm font-medium">{t("agents.memory")}</h2>
          {agent.memory_enabled ? (
            <Badge variant="outline" className="font-normal text-muted-foreground">
              {t("agents.memoryOn")}
            </Badge>
          ) : (
            // Loud when off, because a switched-off memory is a silent behaviour change: the
            // stored summary stops reaching the model and nothing on a run says so.
            <Badge className="border-amber-500/40 bg-amber-500/15 font-normal text-amber-700 dark:text-amber-300">
              {t("agents.memoryOff")}
            </Badge>
          )}

          <Button
            type="button"
            size="sm"
            variant="outline"
            className="ml-auto"
            onClick={() =>
              void attempt(() =>
                api.patchAgent(agent.id, { memory_enabled: !agent.memory_enabled }),
              )
            }
            disabled={pending}
          >
            {agent.memory_enabled ? t("agents.memoryTurnOff") : t("agents.memoryTurnOn")}
          </Button>

          <ConfirmButton
            question={t("agents.confirmForget")}
            confirmLabel={t("agents.memoryForget")}
            // `null` is the reset the API documents: it clears the summary, the run count
            // and the timestamp together, so the agent does not report a summary of seven
            // runs where there is none.
            onConfirm={() => attempt(() => api.patchAgent(agent.id, { memory_summary: null }))}
            disabled={pending || agent.memory_summary === null}
          >
            {t("agents.memoryForget")}
          </ConfirmButton>
        </div>

        {agent.memory_summary === null ? (
          <p className="text-sm text-muted-foreground">{t("agents.memoryEmpty")}</p>
        ) : (
          <>
            <p className="font-mono text-xs tabular-nums text-muted-foreground">
              {t("agents.memoryBuiltFrom", { runs: agent.memory_summary_runs })}
              {agent.memory_updated_at && ` · ${utcStamp(agent.memory_updated_at)}`}
            </p>
            {/* Shown as it is stored, whitespace and all: it is text a model wrote and a model
                reads, and reflowing it would show something other than what the next run gets. */}
            <pre className="overflow-x-auto rounded-md bg-muted p-3 text-sm whitespace-pre-wrap">
              {agent.memory_summary}
            </pre>
          </>
        )}

        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
