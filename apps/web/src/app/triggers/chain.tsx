import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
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
export async function ChainView({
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

  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1], values?: Parameters<typeof t>[2]) =>
    t(dictionary, key, values);
  const cycles = findChainCycles(edges);

  return (
    <Card className="mt-8">
      <CardContent>
        <h2 className="text-sm font-medium">{say("triggers.chain")}</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          {say("triggers.chainIntro", { depth: maxChainDepth })}
        </p>

        <ul className="mt-4 space-y-1.5 text-sm">
          {edges.map((edge) => (
            <li key={edge.triggerId} className="flex flex-wrap items-center gap-2">
              <span>{edge.from}</span>
              <span aria-hidden className="text-muted-foreground">
                →
              </span>
              <span>{edge.to}</span>
              <span className="font-mono text-xs text-muted-foreground">
                {say("triggers.onStatuses", { statuses: edge.onStatus.join(", ") })}
              </span>
              {!edge.enabled && (
                <Badge variant="outline" className="font-normal text-muted-foreground">
                  {say("triggers.disabledBadge")}
                </Badge>
              )}
            </li>
          ))}
        </ul>

        {cycles.map((cycle) => (
          <p
            key={cycle}
            className="mt-4 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm"
          >
            {say("triggers.loopWarning", { cycle })}
          </p>
        ))}
      </CardContent>
    </Card>
  );
}
