"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api } from "@/lib/api";
import { failureFrom } from "@/lib/forms";

/**
 * Start a run by hand, and say so when the API will not.
 *
 * Through `api.runAgent` rather than a `fetch` for the reason the two forms in Task 22 give,
 * and with more at stake here: this endpoint has two refusals an operator cannot diagnose
 * from anywhere else on the screen. A 409 means the agent is not active — a paused agent
 * looks exactly like a working one until it is asked to run — and a 503 means the broker did
 * not accept the task, in which case the run is already recorded as failed and resubmitting
 * is the right move. The draft's `if (!response.ok) return;` turned both into a button that
 * did nothing.
 */
export function RunTrigger({ agentId }: { agentId: string }) {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    // As on the other two forms: a second click while the first is in flight starts a
    // second run, and a run costs provider tokens.
    if (pending) return;

    setPending(true);
    setError(null);
    try {
      const run = await api.runAgent(agentId, input.trim());
      // Not `router.refresh()`: the run has been accepted and nothing has executed yet, so
      // the place to be is the timeline that will show it happening. `pending` is left set
      // — the navigation replaces this screen, and clearing it would re-enable the button
      // for the moment in between.
      router.push(`/runs/${run.id}`);
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-2 rounded border border-foreground/15 p-4">
      <label htmlFor={`${fieldId}-input`} className="block text-sm font-medium">
        {t("agents.runNow")}
      </label>
      <p className="text-xs text-foreground/60">{t("agents.runInputHint")}</p>
      <textarea
        id={`${fieldId}-input`}
        className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
        value={input}
        onChange={(event) => setInput(event.target.value)}
        rows={3}
        required
      />

      {error && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={pending}
        className="rounded bg-foreground px-4 py-2 text-background disabled:opacity-50"
      >
        {pending ? t("agents.starting") : t("agents.runNow")}
      </button>
    </form>
  );
}
