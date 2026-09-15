import { ArrowLeftIcon } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ApiFailure } from "@/components/api-failure";
import { Card, CardContent } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { t } from "@/i18n/dictionaries";
import { formatCostCents } from "@/i18n/format";
import { messages } from "@/i18n/server";
import { ApiError, api, type Run } from "@/lib/api";
import { utcStamp } from "@/lib/runs";

import { PromoteRunDialog } from "./promote-run-dialog";
import { RunFeedbackCard } from "./run-feedback";
import { Timeline } from "./timeline";

// A run that is still going is different every second, so nothing about this page may be
// prerendered or reused.
export const dynamic = "force-dynamic";

export default async function RunPage(props: PageProps<"/runs/[id]">) {
  const { id } = await props.params;
  // The locale is passed to the formatters rather than left to `Intl` to resolve: on the
  // server it would resolve the container's, which is nobody's.
  const { locale, dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
    t(dictionary, key, values);

  let run: Run;
  try {
    run = await api.getRun(id);
  } catch (thrown) {
    // The run id is in the URL and a person can type one. 404 is the API saying there is no
    // such run, which is Next's not-found page rather than this app's "could not read the
    // API" screen — that one says the stack is down, and would be a lie here.
    if (thrown instanceof ApiError && thrown.status === 404) notFound();
    return <ApiFailure title={say("runs.one")} error={thrown} />;
  }

  const initialFeedback = await api.getRunFeedback(id).catch(() => null);
  const knowledgeBases = await api.listKnowledgeBases().catch(() => []);

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <Link
        href={`/agents/${run.agent_id}`}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeftIcon className="size-3.5" />
        {say("runs.agent")}
      </Link>

      <div className="mt-3 flex flex-wrap items-baseline gap-3">
        <h1 className="font-mono text-2xl font-semibold tracking-tight">{run.id.slice(0, 8)}</h1>
        <span className="font-mono text-xs tabular-nums text-muted-foreground">
          {utcStamp(run.created_at)}
        </span>
        {/* Cost last and in the same breath as the tokens it was computed from, because the
            two are one fact: a figure without its tokens cannot be checked, and tokens
            without a figure are what this page showed while `cost_cents` had no writer. */}
        <span className="ml-auto font-mono text-xs tabular-nums text-muted-foreground">
          {say("runs.tokens", { input: run.input_tokens, output: run.output_tokens })}
          {run.cache_read_tokens > 0 &&
            ` · ${say("runs.cachedTokens", { cached: run.cache_read_tokens })}`}{" "}
          ·{" "}
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="text-foreground">{formatCostCents(run.cost_cents, locale)}</span>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">{say("runs.costHint")}</TooltipContent>
          </Tooltip>
        </span>
      </div>

      {run.parent_run_id && (
        // The link back up the chain. Without it a pipeline of five runs is five unrelated
        // rows in a list, and the list is where somebody looks after it has misbehaved.
        <p className="mt-2 text-xs text-muted-foreground">
          {say("runs.chainLink", { depth: run.chain_depth })} ·{" "}
          <Link href={`/runs/${run.parent_run_id}`} className="underline underline-offset-2">
            {say("runs.theRunThatStartedIt")}
          </Link>
        </p>
      )}

      <p className="mt-4 text-sm whitespace-pre-wrap text-muted-foreground">{run.input}</p>

      {run.error && (
        <Card className="mt-4 border-destructive/40">
          <CardContent className="space-y-1">
            <p className="text-sm font-medium text-destructive">{say("runs.endedOnError")}</p>
            <p className="text-sm whitespace-pre-wrap text-foreground/80">{run.error}</p>
          </CardContent>
        </Card>
      )}

      {run.output && (
        <Card className="mt-4">
          <CardContent className="space-y-1">
            <p className="text-xs text-muted-foreground">{say("runs.output")}</p>
            <p className="text-sm whitespace-pre-wrap">{run.output}</p>
          </CardContent>
        </Card>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <RunFeedbackCard
          runId={run.id}
          initialFeedback={initialFeedback}
          isTerminal={run.status !== "pending" && run.status !== "running"}
        />
      </div>

      {run.status !== "pending" && run.status !== "running" && (
        <div className="mt-3 flex justify-end">
          <PromoteRunDialog
            run={run}
            feedback={initialFeedback}
            knowledgeBases={knowledgeBases}
          />
        </div>
      )}

      {/* The steps read here are the whole stored history, so a finished run is complete
          without the stream ever being opened — which is what `initialStatus` decides. */}
      <Timeline runId={run.id} initialSteps={run.steps} initialStatus={run.status} />
    </main>
  );
}
