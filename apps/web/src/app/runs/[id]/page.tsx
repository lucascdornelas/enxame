import Link from "next/link";
import { notFound } from "next/navigation";

import { ApiFailure } from "@/components/api-failure";
import { formatCostCents } from "@/i18n/format";
import { currentLocale } from "@/i18n/server";
import { ApiError, api, type Run } from "@/lib/api";
import { utcStamp } from "@/lib/runs";

import { Timeline } from "./timeline";

// A run that is still going is different every second, so nothing about this page may be
// prerendered or reused.
export const dynamic = "force-dynamic";

export default async function RunPage(props: PageProps<"/runs/[id]">) {
  const { id } = await props.params;
  // Passed to the formatter rather than left to `Intl` to resolve: on the server it would
  // resolve the container's locale, which is nobody's.
  const locale = await currentLocale();

  let run: Run;
  try {
    run = await api.getRun(id);
  } catch (thrown) {
    // The run id is in the URL and a person can type one. 404 is the API saying there is no
    // such run, which is Next's not-found page rather than this app's "could not read the
    // API" screen — that one says the stack is down, and would be a lie here.
    if (thrown instanceof ApiError && thrown.status === 404) notFound();
    return <ApiFailure title="Run" error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <Link
        href={`/agents/${run.agent_id}`}
        className="text-sm text-foreground/60 hover:text-foreground"
      >
        ← Agent
      </Link>

      <div className="mt-2 flex flex-wrap items-baseline gap-3">
        <h1 className="font-mono text-2xl font-semibold">{run.id.slice(0, 8)}</h1>
        <span className="text-xs text-foreground/50">{utcStamp(run.created_at)}</span>
        {/* Cost last and in the same breath as the tokens it was computed from, because the
            two are one fact: a figure without its tokens cannot be checked, and tokens
            without a figure are what this page showed while `cost_cents` had no writer. */}
        <span className="ml-auto text-xs text-foreground/50">
          {run.input_tokens} in · {run.output_tokens} out
          {run.cache_read_tokens > 0 && ` · ${run.cache_read_tokens} cached`} ·{" "}
          <span
            className="text-foreground/70"
            title="Priced from the tokens above at this model's published rates. A model with no entry in the price table reports zero."
          >
            {formatCostCents(run.cost_cents, locale)}
          </span>
        </span>
      </div>

      {run.parent_run_id && (
        // The link back up the chain. Without it a pipeline of five runs is five unrelated
        // rows in a list, and the list is where somebody looks after it has misbehaved.
        <p className="mt-2 text-xs text-foreground/60">
          Link {run.chain_depth} of a chain ·{" "}
          <Link
            href={`/runs/${run.parent_run_id}`}
            className="underline underline-offset-2"
          >
            the run that started it
          </Link>
        </p>
      )}

      <p className="mt-3 text-sm whitespace-pre-wrap text-foreground/70">{run.input}</p>

      {run.error && (
        <div className="mt-4 rounded border border-red-600/40 p-3">
          <p className="text-sm font-medium text-red-600 dark:text-red-400">
            The run ended on an error
          </p>
          <p className="mt-1 text-sm whitespace-pre-wrap text-foreground/70">{run.error}</p>
        </div>
      )}

      {run.output && (
        <div className="mt-4 rounded border border-foreground/15 p-3">
          <p className="text-xs text-foreground/60">Output</p>
          <p className="mt-1 text-sm whitespace-pre-wrap">{run.output}</p>
        </div>
      )}

      {/* The steps read here are the whole stored history, so a finished run is complete
          without the stream ever being opened — which is what `initialStatus` decides. */}
      <Timeline runId={run.id} initialSteps={run.steps} initialStatus={run.status} />
    </main>
  );
}
