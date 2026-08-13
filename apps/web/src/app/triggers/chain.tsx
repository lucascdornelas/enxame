import type { Agent, Trigger } from "@/lib/api";
import { chainEdges, findChainCycles } from "@/lib/chains";

/**
 * The pipeline, drawn as the links it is made of.
 *
 * A chain that exists only as rows in a table is illegible exactly when somebody needs to
 * read it — after it has done something wrong. Two agents and one link is obvious; five
 * agents and a branch is not, and neither is a loop, which the list view cannot show at all
 * because a loop is a property of the whole graph rather than of any one row.
 *
 * The depth limit is on screen for the same reason it is in `.env.example`: in this phase it
 * is the only thing that stops a loop, and a limit nobody can see is a limit nobody accounts
 * for.
 */
export function ChainView({
  triggers,
  agents,
  maxChainDepth = 5,
}: {
  triggers: Trigger[];
  agents: Agent[];
  maxChainDepth?: number;
}) {
  const edges = chainEdges(triggers, agents);
  if (edges.length === 0) return null;

  const cycles = findChainCycles(edges);

  return (
    <section className="mt-8 rounded border border-foreground/15 p-4">
      <h2 className="text-sm font-medium">Chain</h2>
      <p className="mt-1 text-xs text-foreground/60">
        Each link starts a new run of the agent on the right when the one on the left
        finishes. A run more than {maxChainDepth} links deep does not start another — that
        limit is the only thing stopping a loop in this version.
      </p>

      <ul className="mt-3 space-y-1 text-sm">
        {edges.map((edge) => (
          <li key={edge.triggerId} className="flex flex-wrap items-center gap-2">
            <span>{edge.from}</span>
            <span aria-hidden className="text-foreground/40">
              →
            </span>
            <span>{edge.to}</span>
            <span className="font-mono text-xs text-foreground/60">
              on {edge.onStatus.join(", ")}
            </span>
            {!edge.enabled && (
              <span className="rounded bg-foreground/10 px-2 py-0.5 text-xs text-foreground/60">
                disabled
              </span>
            )}
          </li>
        ))}
      </ul>

      {cycles.map((cycle) => (
        <p
          key={cycle}
          className="mt-3 rounded border border-amber-500/40 bg-amber-500/10 p-2 text-sm"
        >
          This is a loop: {cycle}. It is allowed — an agent that reprocesses until a check
          passes is one on purpose — but nothing stops it except the depth limit above.
        </p>
      ))}
    </section>
  );
}
