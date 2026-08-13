import Link from "next/link";
import { notFound } from "next/navigation";

import { ApiFailure } from "@/components/api-failure";
import { ApiError, api, type Agent, type Run } from "@/lib/api";
import { utcStamp } from "@/lib/runs";

import { RunTrigger } from "./run-trigger";

// The run list changes the moment the trigger below is used, and the build must not need a
// running API to compile a page.
export const dynamic = "force-dynamic";

export default async function AgentPage(props: PageProps<"/agents/[id]">) {
  const { id } = await props.params;

  let agent: Agent;
  let runs: Run[];
  try {
    // `getAgent`, not the list filtered in the page: `GET /agents/{id}` exists, and reading
    // an index to find one row is a request that grows with the table.
    //
    // `listRuns(id)` for a sharper version of the same point. The unfiltered list is the
    // newest fifty across every agent, so filtering it here would show this agent nothing at
    // all once fifty newer runs existed elsewhere — and show it as an empty history rather
    // than as a truncation.
    [agent, runs] = await Promise.all([api.getAgent(id), api.listRuns(id)]);
  } catch (thrown) {
    // 404 is not a failure to read the API, it is the API answering: this agent does not
    // exist. `notFound()` renders that, and it throws — deliberately from inside the catch,
    // where nothing will catch it again.
    if (thrown instanceof ApiError && thrown.status === 404) notFound();
    return <ApiFailure title="Agent" error={thrown} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl p-8">
      <Link href="/agents" className="text-sm text-foreground/60 hover:text-foreground">
        ← Agents
      </Link>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">{agent.name}</h1>
        {agent.status !== "active" && (
          // The same badge the list carries, for the same reason and one more: the trigger
          // below answers 409 for an agent in this state, and reading that only after
          // clicking sends the operator looking for a fault in the worker.
          <span
            className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300"
            title="Only an active agent can be run."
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
      <p className="mt-2 text-xs text-foreground/50">
        {agent.provider} · at most {agent.max_iterations} iterations · {agent.tool_ids.length}{" "}
        tool{agent.tool_ids.length === 1 ? "" : "s"}
      </p>

      <div className="mt-6">
        <RunTrigger agentId={agent.id} />
      </div>

      <h2 className="mt-10 mb-3 text-lg font-medium">Runs</h2>
      <ul className="space-y-2">
        {runs.map((run) => (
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

      {runs.length === 0 && (
        <p className="text-sm text-foreground/60">
          This agent has not run yet. The box above is how to start one.
        </p>
      )}
    </main>
  );
}
