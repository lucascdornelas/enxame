import Link from "next/link";
import { notFound } from "next/navigation";

import { ApiFailure } from "@/components/api-failure";
import { t } from "@/i18n/dictionaries";
import { formatCostCents } from "@/i18n/format";
import { messages } from "@/i18n/server";
import { ApiError, api, type Agent, type RunPage } from "@/lib/api";
import { utcStamp } from "@/lib/runs";

import { MemoryPanel } from "./memory-panel";
import { ResumeButton } from "./resume-button";
import { RunTrigger } from "./run-trigger";

// The run list changes the moment the trigger below is used, and the build must not need a
// running API to compile a page.
export const dynamic = "force-dynamic";

export default async function AgentPage(props: PageProps<"/agents/[id]">) {
  const { id } = await props.params;
  // Paging is in the URL rather than in client state, and the page stays a server
  // component. A "load more" button would mean shipping the list, the cursor and a fetch to
  // the browser to reproduce a read this side already does — and the URL version is
  // shareable, survives a reload, and works with the back button for free.
  const cursor = (await props.searchParams).cursor;
  const { locale, dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
    t(dictionary, key, values);

  let agent: Agent;
  let page: RunPage;
  try {
    // `getAgent`, not the list filtered in the page: `GET /agents/{id}` exists, and reading
    // an index to find one row is a request that grows with the table.
    //
    // `listRuns({agentId})` for a sharper version of the same point. The list is a page of
    // the newest runs across every agent, so narrowing it here would show this agent nothing
    // at all once a page of newer runs existed elsewhere — and show it as an empty history
    // rather than as a truncation. The filter belongs to the query.
    [agent, page] = await Promise.all([
      api.getAgent(id),
      api.listRuns({ agentId: id, cursor: typeof cursor === "string" ? cursor : undefined }),
    ]);
  } catch (thrown) {
    // 404 is not a failure to read the API, it is the API answering: this agent does not
    // exist. `notFound()` renders that, and it throws — deliberately from inside the catch,
    // where nothing will catch it again.
    if (thrown instanceof ApiError && thrown.status === 404) notFound();
    return <ApiFailure title={say("agents.one")} error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <Link href="/agents" className="text-sm text-foreground/60 hover:text-foreground">
        ← {say("nav.agents")}
      </Link>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">{agent.name}</h1>
        {agent.status !== "active" && (
          // The same badge the list carries, for the same reason and one more: the trigger
          // below answers 409 for an agent in this state, and reading that only after
          // clicking sends the operator looking for a fault in the worker.
          <span
            className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300"
            title={say("agents.onlyActiveRuns")}
          >
            {agent.status}
          </span>
        )}
        <span className="ml-auto font-mono text-xs text-foreground/60">{agent.model}</span>
      </div>

      <p className="mt-2 text-sm whitespace-pre-wrap text-foreground/70">{agent.objective}</p>
      {agent.guidance && (
        <p className="mt-2 text-sm whitespace-pre-wrap text-foreground/60">{agent.guidance}</p>
      )}
      {/* The month's spend against the ceiling, and the reason it is stopped if it is. Both
          here rather than on the list: this is the screen somebody opens after a run, and the
          spend is a SUM the list deliberately does not compute per row. */}
      {agent.month_to_date_cents !== null && (
        <p className="mt-2 text-xs text-foreground/60">
          {say("agents.spentThisMonth")}:{" "}
          <span className="font-mono">
            {agent.monthly_cap_cents === null
              ? say("agents.noCap", {
                  spent: formatCostCents(agent.month_to_date_cents, locale),
                })
              : say("agents.ofCap", {
                  spent: formatCostCents(agent.month_to_date_cents, locale),
                  cap: formatCostCents(agent.monthly_cap_cents, locale),
                })}
          </span>
        </p>
      )}

      {agent.status === "paused" && (
        <div className="mt-3 rounded border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <p>
            {agent.paused_reason === "monthly_cost_cap"
              ? say("agents.pausedByCap")
              : say("agents.pausedBecause", { reason: agent.paused_reason ?? "—" })}
          </p>
          {agent.paused_reason === "monthly_cost_cap" && (
            <p className="mt-1 text-xs text-foreground/60">{say("agents.resumeCapHint")}</p>
          )}
          <div className="mt-2">
            <ResumeButton agentId={agent.id} />
          </div>
        </div>
      )}

      <p className="mt-2 text-xs text-foreground/50">
        {say("agents.summaryLine", {
          provider: agent.provider,
          iterations: agent.max_iterations,
          tools: agent.tool_ids.length,
        })}
      </p>

      <div className="mt-6">
        <RunTrigger agentId={agent.id} />
      </div>

      <MemoryPanel agent={agent} />

      <h2 className="mt-10 mb-3 text-lg font-medium">{say("agents.runs")}</h2>
      <ul className="space-y-2">
        {page.items.map((run) => (
          <li key={run.id} className="rounded border border-foreground/15 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-3">
              {/* `Link`, not `<a>`: an anchor reloads the document, which throws away the
                  app's state and re-downloads the bundle on a click between two screens of
                  the same app. */}
              <Link href={`/runs/${run.id}`} className="font-mono underline underline-offset-4">
                {run.id.slice(0, 8)}
              </Link>
              <span className="rounded bg-foreground/10 px-2 py-0.5 text-xs">{run.status}</span>
              <span className="ml-auto text-xs text-foreground/50">
                {utcStamp(run.created_at)}
              </span>
            </div>
            <p className="mt-2 truncate text-foreground/70">{run.input}</p>
          </li>
        ))}
      </ul>

      {/* Forward only, plus a way back to the top. Cursors name a position and the API
          issues them in one direction, so "previous" would need a stack of them in the URL —
          and jumping to the newest is the move somebody actually wants after paging down. */}
      {(page.next_cursor || cursor) && (
        <div className="mt-4 flex items-center gap-4 text-sm">
          {page.next_cursor && (
            <Link
              href={`/agents/${agent.id}?cursor=${encodeURIComponent(page.next_cursor)}`}
              className="underline underline-offset-4"
            >
              {say("agents.olderRuns")} →
            </Link>
          )}
          {cursor && (
            <Link href={`/agents/${agent.id}`} className="text-foreground/60 underline underline-offset-4">
              ← {say("agents.newest")}
            </Link>
          )}
        </div>
      )}

      {page.items.length === 0 && (
        <p className="text-sm text-foreground/60">
          {cursor ? say("agents.noOlderRuns") : say("agents.neverRan")}
        </p>
      )}
    </main>
  );
}
