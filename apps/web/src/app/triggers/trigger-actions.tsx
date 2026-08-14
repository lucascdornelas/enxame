"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Agent, type Trigger } from "@/lib/api";
import { failureFrom, parseJsonObject, webhookUrl } from "@/lib/forms";

import { TriggerForm } from "./trigger-form";

/**
 * What an operator does to a trigger that already exists.
 *
 * *Fire it.* The main way a trigger is debugged: the same template resolves against a
 * payload typed here exactly as it would against a real delivery, and the run records what
 * it was fired with. Without it, testing a schedule means waiting for it.
 *
 * *Switch it off.* Disabling is the reversible half of deleting, and the one that matters
 * for a webhook — the endpoint answers 404 while disabled, so a misbehaving sender is
 * stopped without invalidating a URL somebody else has to reconfigure.
 *
 * *Regenerate the token.* Destructive on purpose, so it asks first. The design puts the
 * credential in the URL, where it passes through access logs and proxies; a secret that
 * cannot be rotated stops being one the first time that matters.
 */
export function TriggerActions({ trigger, agents }: { trigger: Trigger; agents: Agent[] }) {
  const { id, name, type, enabled } = trigger;
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  const [editing, setEditing] = useState(false);
  const [firing, setFiring] = useState(false);
  const [payload, setPayload] = useState("{}");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [rotatedUrl, setRotatedUrl] = useState<string | null>(null);

  async function fire(event: FormEvent) {
    event.preventDefault();
    if (pending) return;

    const parsed = parseJsonObject("payload", payload);
    if (!parsed.ok) {
      setError(describeFailure(parsed.failure, t));
      return;
    }

    setPending(true);
    setError(null);
    setNote(null);
    try {
      const { run_id } = await api.fireTrigger(id, parsed.value);
      setNote(t("triggers.startedRun", { runId: run_id }));
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function toggle() {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await api.patchTrigger(id, { enabled: !enabled });
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function regenerate() {
    if (pending) return;
    if (
      !window.confirm(t("triggers.confirmRegenerate", { name }))
    ) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      const { webhook_token } = await api.regenerateTriggerToken(id);
      setRotatedUrl(webhookUrl(window.location.origin, webhook_token));
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function remove() {
    if (pending) return;
    if (
      !window.confirm(t("triggers.confirmDelete", { name }))
    ) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      await api.deleteTrigger(id);
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mt-3 space-y-2">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setFiring((open) => !open)}
          className="rounded border border-foreground/20 px-3 py-1 text-sm"
        >
          {firing ? t("common.cancel") : t("triggers.fireNow")}
        </button>
        <button
          type="button"
          onClick={() => setEditing((open) => !open)}
          className="rounded border border-foreground/20 px-3 py-1 text-sm"
          aria-expanded={editing}
        >
          {editing ? t("common.cancel") : t("common.edit")}
        </button>
        <button
          type="button"
          onClick={toggle}
          disabled={pending}
          className="rounded border border-foreground/20 px-3 py-1 text-sm disabled:opacity-50"
        >
          {enabled ? t("triggers.disable") : t("triggers.enable")}
        </button>
        {type === "webhook" && (
          <button
            type="button"
            onClick={regenerate}
            disabled={pending}
            className="rounded border border-foreground/20 px-3 py-1 text-sm disabled:opacity-50"
          >
            {t("triggers.regenerateToken")}
          </button>
        )}
        <button
          type="button"
          onClick={remove}
          disabled={pending}
          className="rounded border border-red-500/40 px-3 py-1 text-sm text-red-600 disabled:opacity-50 dark:text-red-400"
        >
          {t("common.delete")}
        </button>
      </div>

      {editing && (
        <TriggerForm agents={agents} initial={trigger} onDone={() => setEditing(false)} />
      )}

      {firing && (
        <form onSubmit={fire} className="space-y-2">
          <label htmlFor={`${fieldId}-payload`} className="block text-xs text-foreground/60">
            {t("triggers.payloadLabel")}
          </label>
          <textarea
            id={`${fieldId}-payload`}
            className="w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
            value={payload}
            onChange={(event) => setPayload(event.target.value)}
            rows={4}
            spellCheck={false}
          />
          <button
            type="submit"
            disabled={pending}
            className="rounded bg-foreground px-3 py-1 text-sm text-background disabled:opacity-50"
          >
            {pending ? t("triggers.firing") : t("triggers.fire")}
          </button>
        </form>
      )}

      {rotatedUrl && (
        <div className="rounded border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <p className="font-medium">{t("triggers.newUrlOnce")}</p>
          <code className="mt-1 block overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
            {rotatedUrl}
          </code>
          <button
            type="button"
            onClick={() => setRotatedUrl(null)}
            className="mt-2 rounded border border-foreground/20 px-3 py-1 text-xs"
          >
            {t("common.dismiss")}
          </button>
        </div>
      )}

      {note && <p className="text-sm text-foreground/70">{note}</p>}
      {error && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
