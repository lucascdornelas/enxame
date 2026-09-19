"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Agent, type ProviderCatalogue } from "@/lib/api";
import { failureFrom } from "@/lib/forms";
import { useCurrentMember } from "@/lib/use-current-member";

import { AgentForm } from "./agent-form";

/**
 * What an operator does to an agent that already exists: edit it, stop it, or remove it.
 *
 * *Pause and resume.* The gate has been implemented on both sides since Phase 1 and was
 * reachable only by SQL until Phase 2. It is the reversible way to stop an agent that is
 * misbehaving without losing anything.
 *
 * *Archive.* The answer for an agent that is finished with. `runs.agent_id` is
 * `ON DELETE CASCADE`, so deleting one with a history would take every run, step and cost
 * figure attached to it — and the agent somebody reaches for the delete button on is usually
 * the one whose record is worth reading. Archiving hides it from every list, refuses every
 * run, and keeps the history.
 *
 * *Delete.* Offered anyway, because an agent registered by mistake and never run has no
 * history to protect and archiving it would only move the clutter. The API decides which of
 * the two applies: `DELETE` answers 409 `agent_has_runs` when there is anything to lose, and
 * that refusal is shown rather than swallowed.
 *
 * Archiving and deleting are both behind a question; pausing is not. The difference is what a
 * mistaken click costs: a pause is undone by the button next to it, and the other two are not
 * undone at all from here.
 */
export function AgentActions({
  agent,
  tools,
  agents,
  providers,
}: {
  agent: Agent;
  tools: { id: string; name: string }[];
  /** The whole catalogue, which the edit form needs to offer delegation. */
  agents: Agent[];
  providers: ProviderCatalogue;
}) {
  const router = useRouter();
  const { t } = useI18n();
  const { canDelete, canEditTopology } = useCurrentMember();

  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /** Run one write, reporting rather than swallowing whatever the API answered. */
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

  const paused = agent.status === "paused";
  const archived = agent.status === "archived";

  return (
    <>
      <Separator className="my-4" />
      <div className="flex flex-wrap gap-2">
        {canEditTopology && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setEditing((open) => !open)}
            aria-expanded={editing}
          >
            {editing ? t("common.cancel") : t("common.edit")}
          </Button>
        )}

        {!archived && canEditTopology && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              void attempt(() =>
                api.patchAgent(agent.id, {
                  status: paused ? "active" : "paused",
                  // Cleared on the way back to active: a reason left behind describes a
                  // pause that is over, and it is the field an operator reads to find out
                  // why the agent is stopped.
                  paused_reason: paused ? null : t("agents.pausedByHand"),
                }),
              )
            }
            disabled={pending}
          >
            {paused ? t("agents.resume") : t("agents.pause")}
          </Button>
        )}

        {!archived && canEditTopology && (
          <ConfirmButton
            question={t("agents.confirmArchive", { name: agent.name })}
            confirmLabel={t("agents.archive")}
            onConfirm={() => attempt(() => api.patchAgent(agent.id, { status: "archived" }))}
            disabled={pending}
            variant="outline"
          >
            {t("agents.archive")}
          </ConfirmButton>
        )}

        {archived && canEditTopology && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => void attempt(() => api.patchAgent(agent.id, { status: "active" }))}
            disabled={pending}
          >
            {t("agents.unarchive")}
          </Button>
        )}

        {canDelete && (
          <ConfirmButton
            question={t("agents.confirmDelete", { name: agent.name })}
            confirmLabel={t("common.delete")}
            onConfirm={() => attempt(() => api.deleteAgent(agent.id))}
            disabled={pending}
          >
            {t("common.delete")}
          </ConfirmButton>
        )}
      </div>

      {editing && (
        <div className="mt-4">
          <AgentForm
            tools={tools}
            agents={agents}
            providers={providers}
            initial={agent}
            onDone={() => setEditing(false)}
          />
          <p className="mt-2 text-xs text-muted-foreground">{t("agents.editNoVersioning")}</p>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      )}
    </>
  );
}
