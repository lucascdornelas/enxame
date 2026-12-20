"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ChevronRight } from "lucide-react";

import { ConfirmButton } from "@/components/confirm-button";
import { RunStatusBadge } from "@/components/run-status";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { useI18n } from "@/i18n/context";
import type { MessageKey } from "@/i18n/dictionaries";
import { describeFailure } from "@/i18n/errors";
import { formatCostCents } from "@/i18n/format";
import { api, isRunFinished, type RunStep, type SearchHit } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import { mergeStep, nestSteps, parseStep, stepBody, stepLabel } from "@/lib/runs";

/** What the connection is doing, which is not the same question as what the run is doing. */
type Connection = "live" | "reconnecting" | "closed";

/**
 * One run as it happens: the stored history, then whatever the stream adds to it.
 *
 * The `EventSource` is left to reconnect by itself, and that is the whole of the error
 * handling. The draft closed the stream on the first error — which turns a dropped Wi-Fi
 * packet into a timeline that never updates again, and throws away the one mechanism that
 * would have recovered it: the browser reconnects on its own, sends back the last frame's
 * `id`, and the API resumes from there. What is left to do here is say which of the two
 * error states the stream is in, because they are not the same news. A browser that stops
 * reconnecting has been refused (a 404, or a body that is not an event stream), and nothing
 * further will arrive without a reload.
 */
export function Timeline({
  runId,
  initialSteps,
  initialStatus,
}: {
  runId: string;
  initialSteps: RunStep[];
  initialStatus: string;
}) {
  const router = useRouter();
  const { t, locale } = useI18n();
  const [steps, setSteps] = useState<RunStep[]>(initialSteps);
  const [status, setStatus] = useState(initialStatus);
  const [connection, setConnection] = useState<Connection>("live");
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Decided once, at mount, and deliberately not re-derived from the prop. The effect below
  // depends on what it reads, so reading `initialStatus` there would tear down the
  // `EventSource` and build a new one every time a re-render carried a new value — losing
  // the frames in between and replaying the history to no purpose. A run that was finished
  // when this page was rendered never becomes live again, so there is nothing to re-decide.
  const [follow] = useState(() => !isRunFinished(initialStatus));

  useEffect(() => {
    if (!follow) return;

    const source = new EventSource(`/api/stream/${runId}`);

    source.addEventListener("step", (event) => {
      // A frame that will not parse is dropped rather than thrown: an exception raised in
      // here reaches nothing that can report it, and the rest of the run still arrives.
      const step = parseStep((event as MessageEvent).data);
      if (step) setSteps((current) => mergeStep(current, step));
    });
    source.addEventListener("status", (event) => {
      setStatus((JSON.parse((event as MessageEvent).data) as { status: string }).status);
    });
    source.addEventListener("done", (event) => {
      setStatus((JSON.parse((event as MessageEvent).data) as { status: string }).status);
      source.close();
      setConnection("closed");
      // The run's output and its error are on the page around this component, rendered by
      // the server when the run had neither. This is the moment they exist.
      router.refresh();
    });

    source.onopen = () => setConnection("live");
    source.onerror = () => {
      // `CLOSED` means the browser has given up — it does not retry a refusal, only a
      // dropped connection. Anything else is a retry already under way.
      setConnection(source.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
    };

    return () => source.close();
  }, [runId, follow, router]);

  const waiting = !isRunFinished(status);
  const tree = nestSteps(steps);

  // What each delegation cost, keyed by the *step* the subagent's work hangs from.
  //
  // The figure is on the `delegation_result`, which is a sibling of the delegation rather
  // than part of its block — §4.6 puts it there because it is the summary of the answer, and
  // the answer is what came back, not what happened inside. Pairing them by the id of the
  // tool call is the only way that stays right when a coordinator delegates twice to the
  // same alias in one reply, which is exactly when a reader most needs the two apart.
  const byCall = new Map<string, string>();
  for (const node of tree) {
    if (node.step.type === "delegation") {
      byCall.set(String(node.step.payload.tool_use_id ?? ""), node.step.id);
    }
  }
  const costs = new Map<string, number>();
  for (const node of tree) {
    if (node.step.type !== "delegation_result") continue;
    const owner = byCall.get(String(node.step.payload.tool_use_id ?? ""));
    const cost = node.step.payload.cost_cents;
    if (owner !== undefined && typeof cost === "number") costs.set(owner, cost);
  }

  async function cancel() {
    if (cancelling) return;
    setCancelling(true);
    setError(null);
    try {
      const run = await api.cancelRun(runId);
      // Taken from the response rather than waited for on the stream: a cancelled run's
      // worker is killed, so there may be no `done` frame coming at all.
      setStatus(run.status);
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setCancelling(false);
    }
  }

  return (
    <section className="mt-8">
      <div className="flex flex-wrap items-center gap-3">
        <RunStatusBadge status={status} />
        {waiting && connection === "reconnecting" && (
          <span className="text-xs text-amber-700 dark:text-amber-300">
            {t("runs.reconnecting")}
          </span>
        )}
        {waiting && connection === "closed" && (
          <span className="text-xs text-destructive">{t("runs.notFollowing")}</span>
        )}
        {waiting && (
          <div className="ml-auto">
            <ConfirmButton
              question={t("runs.confirmCancel")}
              confirmLabel={t("runs.cancel")}
              onConfirm={cancel}
              disabled={cancelling}
            >
              {cancelling ? t("runs.cancelling") : t("runs.cancel")}
            </ConfirmButton>
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}

      <ol className="mt-4 space-y-2">
        {tree.map((node) => (
          <li key={node.step.ordinal}>
            <StepCard step={node.step} />
            {node.children.length > 0 && (
              <Collapsible className="mt-2 ml-3 border-l pl-4">
                <CollapsibleTrigger className="group flex w-full items-center gap-2 py-1 text-xs text-muted-foreground hover:text-foreground">
                  <ChevronRight
                    className="size-3.5 transition-transform group-data-[state=open]:rotate-90"
                    aria-hidden
                  />
                  <span className="font-medium text-foreground">
                    {String(node.step.payload.alias ?? "")}
                  </span>
                  <span className="tabular-nums">
                    {t("runs.delegatedSteps", { count: node.children.length })}
                  </span>
                  {costs.get(node.step.id) !== undefined && (
                    <span className="ml-auto font-mono tabular-nums">
                      {formatCostCents(String(costs.get(node.step.id)), locale)}
                    </span>
                  )}
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <ol className="mt-2 space-y-2">
                    {node.children.map((child) => (
                      <li key={child.ordinal}>
                        <StepCard step={child} />
                      </li>
                    ))}
                  </ol>
                </CollapsibleContent>
              </Collapsible>
            )}
          </li>
        ))}
      </ol>

      {steps.length === 0 && (
        <Card className="mt-4">
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {waiting ? t("runs.nothingYet") : t("runs.noSteps")}
          </CardContent>
        </Card>
      )}
    </section>
  );
}

/**
 * One step, at either level of the tree.
 *
 * Extracted rather than duplicated inside the collapsible block: a subagent's step is a step
 * of the same kind, and two copies of this markup would be two places for the shape of a step
 * to drift — with the nested copy being the one nobody looks at, because it is collapsed.
 */
function StepCard({ step }: { step: RunStep }) {
  const { t } = useI18n();

  const isMemoryCall =
    step.type === "tool_call" && step.payload.name === "record_contact_memory";
  const isMemoryResult =
    step.type === "tool_result" &&
    typeof step.payload.content === "string" &&
    step.payload.content.includes('"status": "recorded"');

  const isRetrieval = step.type === "retrieval";
  const retrievalHits =
    isRetrieval && Array.isArray(step.payload.hits)
      ? (step.payload.hits as SearchHit[])
      : null;
  const hasPromotedHits = Boolean(
    retrievalHits && retrievalHits.some((h) => Boolean(h && h.source_run_id))
  );

  let borderClass = "";
  if (isMemoryCall || isMemoryResult) {
    borderClass = "border-purple-500/30 bg-purple-500/[0.03]";
  } else if (hasPromotedHits) {
    borderClass = "border-emerald-500/30 bg-emerald-500/[0.03]";
  }

  return (
    <Card className={`py-3 ${borderClass}`}>
      <CardContent className="px-4">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span className="font-mono tabular-nums">#{step.ordinal}</span>
          <span className="tabular-nums">{t("runs.iteration", { number: step.iteration })}</span>
          <span className="font-medium text-foreground">
            {/* The raw type when the dictionary has no word for it: a step written by a newer
                API is still legible as `delegation_result`, and a blank is not. */}
            {stepLabel(step.type) === null ? step.type : t(stepLabel(step.type) as MessageKey)}
          </span>
          {(isMemoryCall || isMemoryResult) && (
            <span className="rounded bg-purple-500/10 px-1.5 py-0.5 text-[10px] font-medium text-purple-700 dark:text-purple-300">
              {t("contacts.title")}
            </span>
          )}
          {hasPromotedHits && (
            <span className="rounded bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
              {t("runs.promotedCasePrecedent")}
            </span>
          )}
          {step.duration_ms !== null && (
            <span className="ml-auto font-mono tabular-nums">
              {t("runs.duration", { ms: step.duration_ms })}
            </span>
          )}
        </div>

        {isRetrieval && retrievalHits ? (
          <RetrievalStepView
            query={typeof step.payload.query === "string" ? step.payload.query : undefined}
            hits={retrievalHits}
          />
        ) : (
          <pre className="mt-2 overflow-x-auto font-mono text-sm whitespace-pre-wrap">
            {stepBody(step)}
          </pre>
        )}
      </CardContent>
    </Card>
  );
}

function RetrievalStepView({
  query,
  hits,
}: {
  query?: string;
  hits: SearchHit[];
}) {
  const { t } = useI18n();

  return (
    <div className="mt-2 space-y-2">
      {typeof query === "string" && (
        <p className="font-mono text-xs text-muted-foreground">
          <span className="font-semibold text-foreground/80">{t("runs.retrievalQuery")}:</span>{" "}
          {query}
        </p>
      )}
      {hits.length === 0 ? (
        <p className="text-xs italic text-muted-foreground">
          {t("knowledge.noHits", { query: query ?? "" })}
        </p>
      ) : (
        <div className="space-y-2">
          {hits.map((hit, index) => (
            <div
              key={index}
              className={`rounded border p-2.5 text-xs transition-colors ${
                hit.source_run_id
                  ? "border-emerald-500/30 bg-emerald-500/[0.04]"
                  : "border-border bg-muted/30"
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-medium text-foreground">{hit.document}</span>
                {typeof hit.score === "number" && (
                  <span className="font-mono text-muted-foreground tabular-nums">
                    {t("runs.retrievalScore")}: {(hit.score * 100).toFixed(1)}%
                  </span>
                )}
                {hit.source_run_id && (
                  <Link
                    href={`/runs/${hit.source_run_id}`}
                    className="ml-auto inline-flex items-center gap-1 hover:underline"
                    title={t("runs.viewOriginRun")}
                  >
                    <Badge
                      variant="outline"
                      className="cursor-pointer border-emerald-500/40 bg-emerald-500/10 text-[10px] font-medium text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                    >
                      {t("runs.promotedCase")} #{hit.source_run_id.slice(0, 8)}
                    </Badge>
                  </Link>
                )}
              </div>
              <pre className="mt-1.5 overflow-x-auto font-mono text-xs whitespace-pre-wrap text-foreground/80">
                {hit.excerpt}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
