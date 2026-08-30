"use client";

import { XIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type SubagentEntry, type TopologyNode } from "@/lib/api";
import { type Failure, failureFrom } from "@/lib/forms";
import { sayTriggerType } from "@/lib/topology";

/**
 * The subagents a coordinator delegates to, fetched on demand.
 *
 * `TopologyAgentNode` carries only `subagent_count` (ticket 01: a count is what the node
 * needs, not the list) — so the actual delegations, which User Story 9 asks the panel to
 * show, come from `GET /agents/{id}` the moment a coordinator's node is opened. Every other
 * field the panel shows for an agent is already on the node and needs no fetch.
 *
 * Keyed by `agentId` rather than fetched once in the parent: nothing else on this screen
 * needs it, and fetching only when a coordinator's panel is actually open is one request
 * instead of one per agent in the graph.
 */
type SubagentsFetch =
  | { agentId: string; subagents: SubagentEntry[]; failure?: undefined }
  | { agentId: string; subagents?: undefined; failure: Failure };

/**
 * Fetches by id and depends on nothing else — deliberately not `t`.
 *
 * `useI18n()`'s `t` is a fresh closure on every render (`i18n/context.tsx` builds it inline,
 * unmemoised), so an earlier version of this hook that translated the failure *inside* the
 * effect and put `t` in its dependency array re-ran the fetch on every render the effect's own
 * `setFetched` caused — an unbounded `GET /agents/{id}` loop for as long as the panel stayed
 * open. Storing the untranslated `Failure` and translating it where it is rendered removes the
 * dependency entirely, rather than trying to make `t` stable.
 */
function useSubagents(agentId: string): {
  subagents: SubagentEntry[] | null;
  failure: Failure | null;
} {
  const [fetched, setFetched] = useState<SubagentsFetch | null>(null);

  useEffect(() => {
    let ignore = false;
    api.getAgent(agentId).then(
      (agent) => {
        if (!ignore) setFetched({ agentId, subagents: agent.subagents });
      },
      (thrown) => {
        if (!ignore) setFetched({ agentId, failure: failureFrom(thrown) });
      },
    );
    // Selecting a different node before this resolves must not let the stale response land —
    // the panel would show one agent's subagents under another agent's heading.
    return () => {
      ignore = true;
    };
  }, [agentId]);

  // Not just a guard against the rare race the `ignore` flag already closes: the instant
  // `agentId` changes, `fetched` still holds the *previous* node's result for a render or two,
  // before the new effect's fetch resolves — and showing it here would be a coordinator's
  // subagents listed under a different agent's heading.
  if (fetched === null || fetched.agentId !== agentId) return { subagents: null, failure: null };
  return { subagents: fetched.subagents ?? null, failure: fetched.failure ?? null };
}

function AgentPanelBody({
  node,
  agentNameById,
}: {
  node: Extract<TopologyNode, { kind: "agent" }>;
  agentNameById: Map<string, string>;
}) {
  const { t } = useI18n();
  const { subagents, failure } = useSubagents(node.id);
  const error = failure ? describeFailure(failure, t) : null;

  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium">{node.name}</span>
        {node.status !== "active" && (
          <Badge variant="secondary" className="font-normal">
            {node.status}
          </Badge>
        )}
      </div>
      <p className="font-mono text-xs text-muted-foreground">
        {node.provider}/{node.model}
      </p>

      <dl className="grid grid-cols-2 gap-x-2 gap-y-1 text-xs">
        <dt className="text-muted-foreground">{t("topology.tools")}</dt>
        <dd>{node.tool_count}</dd>
        <dt className="text-muted-foreground">{t("topology.knowledgeBases")}</dt>
        <dd>{node.knowledge_base_count}</dd>
      </dl>

      <div>
        <p className="text-xs font-medium text-muted-foreground">{t("topology.subagents")}</p>
        {error && (
          <p role="alert" className="mt-1 text-xs text-destructive">
            {error}
          </p>
        )}
        {!error && subagents === null && <Skeleton className="mt-1 h-4 w-2/3" />}
        {!error && subagents !== null && subagents.length === 0 && (
          <p className="mt-1 text-xs text-muted-foreground">{t("topology.panel.noSubagents")}</p>
        )}
        {!error && subagents !== null && subagents.length > 0 && (
          <ul className="mt-1 space-y-0.5 text-xs">
            {subagents.map((sub) => (
              <li key={sub.subagent_id}>
                {agentNameById.get(sub.subagent_id) ?? sub.subagent_id}{" "}
                <span className="text-muted-foreground">({sub.alias})</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <Button asChild variant="outline" size="sm" className="w-full">
        <Link href={`/agents/${node.id}`}>{t("topology.panel.openAgent")}</Link>
      </Button>
    </>
  );
}

function TriggerPanelBody({ node }: { node: Extract<TopologyNode, { kind: "trigger" }> }) {
  const { t } = useI18n();
  const typeLabel = sayTriggerType(t, node.type);

  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium">{typeLabel}</span>
        {!node.enabled && (
          <Badge variant="secondary" className="font-normal">
            {t("topology.disabled")}
          </Badge>
        )}
      </div>
      {node.cron_expression && (
        <p className="font-mono text-xs text-muted-foreground">{node.cron_expression}</p>
      )}
      {/* There is no per-trigger page (editing happens on the list itself), so this is the
          "equivalent" edit destination the ticket asks for. */}
      <Button asChild variant="outline" size="sm" className="w-full">
        <Link href="/triggers">{t("topology.panel.openTriggers")}</Link>
      </Button>
    </>
  );
}

/**
 * The summary panel opened by clicking a node (User Stories 8, 9, 11).
 *
 * Stays beside the graph rather than over it — closing it is a local state change in the
 * parent, never a navigation, which is what keeps the operator on `/topology` (ticket 02's
 * own requirement) without this component having to say so itself.
 *
 * `onFocus` is unconditional — always this node, regardless of whatever the graph is currently
 * showing (User Story 10). Re-anchoring focus onto whichever node's panel is open, rather than
 * offering a toggle back to "see everything" from here too, is what keeps a click inside a
 * focused view unambiguous: it narrows the graph to *this* node's neighbourhood, full stop.
 * "See everything" lives beside the graph instead (`topology-graph.tsx`), reachable whether or
 * not a panel happens to be open — the one place a focused view could otherwise strand the
 * operator with no way back.
 */
export function TopologyPanel({
  node,
  agentNameById,
  onClose,
  onFocus,
}: {
  node: TopologyNode;
  agentNameById: Map<string, string>;
  onClose: () => void;
  onFocus: (nodeId: string) => void;
}) {
  const { t } = useI18n();
  const title = node.kind === "agent" ? node.name : sayTriggerType(t, node.type);

  return (
    <Card className="w-72 shrink-0 self-start">
      <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
        <CardTitle className="truncate">{title}</CardTitle>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onClose}
          aria-label={t("topology.panel.close")}
        >
          <XIcon />
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="w-full"
          onClick={() => onFocus(node.id)}
        >
          {t("topology.panel.focusHere")}
        </Button>
        {node.kind === "agent" ? (
          <AgentPanelBody node={node} agentNameById={agentNameById} />
        ) : (
          <TriggerPanelBody node={node} />
        )}
      </CardContent>
    </Card>
  );
}
