"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api } from "@/lib/api";
import { failureFrom } from "@/lib/forms";

/**
 * Let a paused agent run again.
 *
 * Through `POST /agents/{id}/resume` rather than a `PATCH` setting the status, and the
 * difference is the point: resuming a *cost* pause also records an override for the month.
 * Without it the operator's decision would last exactly one run — the month's spend does not
 * go down, so the next run finds the same excess and pauses the agent again.
 *
 * A component of its own because it is the only interactive thing on an otherwise
 * server-rendered page, and the alternative is making the whole agent screen a client
 * component to hold one button's pending state.
 */
export function ResumeButton({ agentId }: { agentId: string }) {
  const router = useRouter();
  const { t } = useI18n();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function resume() {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await api.resumeAgent(agentId);
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <Button type="button" size="sm" variant="outline" onClick={resume} disabled={pending}>
        {pending ? t("common.saving") : t("agents.resume")}
      </Button>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </>
  );
}
