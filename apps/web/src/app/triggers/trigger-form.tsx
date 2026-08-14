"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import type { MessageKey } from "@/i18n/dictionaries";
import { describeFailure } from "@/i18n/errors";
import { api, type Agent, type Trigger, type TriggerType } from "@/lib/api";
import { CHAINABLE_STATUSES, failureFrom, triggerFromDraft, webhookUrl } from "@/lib/forms";

/** The four types, and the two keys that word each one. Order is the order on screen. */
const TYPES: { value: TriggerType; label: MessageKey; hint: MessageKey }[] = [
  { value: "cron", label: "triggers.typeCron", hint: "triggers.typeCronHint" },
  { value: "webhook", label: "triggers.typeWebhook", hint: "triggers.typeWebhookHint" },
  { value: "agent_completion", label: "triggers.typeChained", hint: "triggers.typeChainedHint" },
  { value: "manual", label: "triggers.typeManual", hint: "triggers.typeManualHint" },
];

const TEMPLATE_HINT: Record<TriggerType, MessageKey> = {
  cron: "triggers.templateHintCron",
  webhook: "triggers.templateHintWebhook",
  agent_completion: "triggers.templateHintChained",
  manual: "triggers.templateHintManual",
};

/**
 * Register a trigger.
 *
 * Two things here are not ornament.
 *
 * *The preview.* A cron expression is written wrong quietly and often — `0 8 * * *` and
 * `8 0 * * *` both look plausible — and nothing else in the product turns that into a
 * visible mistake before the first fire, which may be a month away. It is computed by the
 * API rather than in the browser: a second implementation of the schedule would be a second
 * thing to be wrong, and the failure it could not catch is the one that matters.
 *
 * *The token, shown once.* The create response is the only time the URL exists in a readable
 * form. It stays on screen until the operator dismisses it, and says plainly that the only
 * way to see one again is to regenerate — which breaks every sender configured with the old
 * one.
 */
export function TriggerForm({
  agents,
  initial,
  onDone,
}: {
  agents: Agent[];
  /** The trigger being edited, or absent when this is a registration. */
  initial?: Trigger;
  onDone?: () => void;
}) {
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();

  // `type` and `agent_id` are seeded and then fixed. The API refuses both on a patch, and
  // for a reason worth repeating on the screen: the runs this trigger already produced are
  // attached to it, so changing either would leave a history describing something that never
  // happened. Delete and register again is the honest way.
  const editing = initial !== undefined;
  const [type, setType] = useState<TriggerType>(initial?.type ?? "cron");
  const [name, setName] = useState(initial?.name ?? "");
  const [agentId, setAgentId] = useState(initial?.agent_id ?? agents[0]?.id ?? "");
  const [inputTemplate, setInputTemplate] = useState(initial?.input_template ?? "");
  const [cronExpression, setCronExpression] = useState(initial?.cron_expression ?? "0 8 * * *");
  // The browser's own zone, which is the operator's, and the answer they meant in almost
  // every case. Typed rather than picked from a list of six hundred: the field accepts any
  // IANA name and the API refuses the rest by name.
  // `useState` with an initialiser, which runs during the server render too — where
  // `resolvedOptions()` answers the *container's* zone, not the reader's. The two disagree
  // and React reconciles to the client's value on hydration, so what an operator sees is
  // right; what a server-rendered page briefly holds is not. A stored trigger's own zone is
  // used when there is one, which is the case that matters for an edit.
  const [timezone, setTimezone] = useState(
    initial?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone ?? "UTC",
  );
  const [sourceAgentId, setSourceAgentId] = useState(
    initial?.source_agent_id ?? agents[0]?.id ?? "",
  );
  const [onStatus, setOnStatus] = useState<string[]>(initial?.on_status ?? ["succeeded"]);
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);

  const [preview, setPreview] = useState<string[] | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [created, setCreated] = useState<{ url: string | null; warning: string | null } | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function showPreview() {
    setPreview(null);
    setPreviewError(null);
    try {
      const { occurrences } = await api.previewCron(cronExpression, timezone);
      setPreview(occurrences);
    } catch (thrown) {
      setPreviewError(describeFailure(failureFrom(thrown), t));
    }
  }

  function toggleStatus(status: string, checked: boolean) {
    setOnStatus((current) =>
      checked ? [...current, status] : current.filter((item) => item !== status),
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    // The same double-submit guard the other forms carry, from the other side: the button is
    // disabled while a create is in flight, and this catches the Enter key landing in the
    // same tick.
    if (pending) return;

    const built = triggerFromDraft({
      name,
      type,
      agentId,
      inputTemplate,
      cronExpression,
      timezone,
      sourceAgentId,
      onStatus,
      enabled,
    });
    if (!built.ok) {
      setError(describeFailure(built.failure, t));
      return;
    }

    setPending(true);
    setError(null);
    try {
      if (initial) {
        // Named field by field, which is also the list of what the API's `TriggerPatch`
        // accepts. `type`, `agent_id` and `source_agent_id` define what this trigger *is*;
        // the runs it already produced are attached to it, so changing one would leave a
        // history describing something that never happened.
        await api.patchTrigger(initial.id, {
          name: built.value.name,
          input_template: built.value.input_template,
          cron_expression: built.value.cron_expression,
          timezone: built.value.timezone,
          on_status: built.value.on_status,
          enabled: built.value.enabled,
        });
        onDone?.();
      } else {
        const trigger = await api.createTrigger(built.value);
        setCreated({
          url: trigger.webhook_token
            ? webhookUrl(window.location.origin, trigger.webhook_token)
            : null,
          warning: trigger.cycle_warning,
        });
        setName("");
        setInputTemplate("");
      }
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  if (agents.length === 0) {
    return (
      <p className="rounded border border-foreground/15 p-4 text-sm text-foreground/60">
        {t("triggers.needAnAgent")}
      </p>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border border-foreground/15 p-4">
      {editing && <p className="text-xs text-foreground/50">{t("triggers.editFixed")}</p>}

      <div>
        <label htmlFor={`${fieldId}-type`} className="block text-sm font-medium">
          {t("triggers.type")}
        </label>
        <select
          id={`${fieldId}-type`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={type}
          onChange={(event) => setType(event.target.value as TriggerType)}
          disabled={editing}
        >
          {TYPES.map((option) => (
            <option key={option.value} value={option.value}>
              {t(option.label)}
            </option>
          ))}
        </select>
        <p className="mt-1 text-xs text-foreground/60">
          {t(TYPES.find((option) => option.value === type)!.hint)}
        </p>
      </div>

      <div>
        <label htmlFor={`${fieldId}-name`} className="block text-sm font-medium">
          {t("field.name")}
        </label>
        <input
          id={`${fieldId}-name`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={name}
          onChange={(event) => setName(event.target.value)}
          required
        />
      </div>

      <div>
        <label htmlFor={`${fieldId}-agent`} className="block text-sm font-medium">
          {t("triggers.agentToRun")}
        </label>
        <select
          id={`${fieldId}-agent`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={agentId}
          onChange={(event) => setAgentId(event.target.value)}
          disabled={editing}
        >
          {agents.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {/* Said in the option itself rather than only after the fact: every run this
                  trigger starts is refused while the agent is paused. */}
              {agent.status === "paused"
                ? t("triggers.agentPausedOption", { name: agent.name })
                : agent.name}
            </option>
          ))}
        </select>
      </div>

      {type === "cron" && (
        <div className="space-y-2 rounded border border-foreground/10 p-3">
          <div>
            <label htmlFor={`${fieldId}-cron`} className="block text-sm font-medium">
              {t("field.cronExpression")}
            </label>
            <input
              id={`${fieldId}-cron`}
              className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono"
              value={cronExpression}
              onChange={(event) => setCronExpression(event.target.value)}
              spellCheck={false}
            />
          </div>
          <div>
            <label htmlFor={`${fieldId}-tz`} className="block text-sm font-medium">
              {t("field.timezone")}
            </label>
            <p className="text-xs text-foreground/60">{t("triggers.timezoneHint")}</p>
            <input
              id={`${fieldId}-tz`}
              className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono"
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
              spellCheck={false}
            />
          </div>
          <button
            type="button"
            onClick={showPreview}
            className="rounded border border-foreground/20 px-3 py-1 text-sm"
          >
            {t("triggers.preview")}
          </button>
          {previewError && (
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">
              {previewError}
            </p>
          )}
          {preview && (
            <ol className="font-mono text-xs text-foreground/70">
              {preview.map((when) => (
                <li key={when}>{when}</li>
              ))}
            </ol>
          )}
        </div>
      )}

      {type === "agent_completion" && (
        <div className="space-y-2 rounded border border-foreground/10 p-3">
          <div>
            <label htmlFor={`${fieldId}-source`} className="block text-sm font-medium">
              {t("field.sourceAgent")}
            </label>
            <select
              id={`${fieldId}-source`}
              className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
              value={sourceAgentId}
              onChange={(event) => setSourceAgentId(event.target.value)}
            >
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </div>
          <fieldset>
            <legend className="text-sm font-medium">{t("triggers.fireWhenEndsAs")}</legend>
            <p className="text-xs text-foreground/60">{t("triggers.chainFromFailureHint")}</p>
            <div className="mt-1 flex flex-wrap gap-3">
              {CHAINABLE_STATUSES.map((status) => (
                <label key={status} className="flex items-center gap-1 text-sm">
                  <input
                    type="checkbox"
                    checked={onStatus.includes(status)}
                    onChange={(event) => toggleStatus(status, event.target.checked)}
                  />
                  {status}
                </label>
              ))}
            </div>
          </fieldset>
        </div>
      )}

      <div>
        <label htmlFor={`${fieldId}-template`} className="block text-sm font-medium">
          {t("triggers.inputTemplate")}
        </label>
        <p className="text-xs text-foreground/60">{t(TEMPLATE_HINT[type])}</p>
        <textarea
          id={`${fieldId}-template`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
          value={inputTemplate}
          onChange={(event) => setInputTemplate(event.target.value)}
          rows={4}
          required
        />
        <p className="mt-1 text-xs text-foreground/60">{t("triggers.placeholderHint")}</p>
      </div>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)}
        />
        {t("triggers.enabled")}
      </label>

      {error && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}

      {created && (
        <div className="space-y-2 rounded border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          {created.url && (
            <div>
              <p className="font-medium">{t("triggers.urlShownOnce")}</p>
              <code className="mt-1 block overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
                {created.url}
              </code>
            </div>
          )}
          {/* Still English: `describe_cycle` composes this from agent names and sends no
              code, so there is nothing here to look up. Closing it means the API sending
              the cycle as data. */}
          {created.warning && <p>{created.warning}</p>}
          <button
            type="button"
            onClick={() => setCreated(null)}
            className="rounded border border-foreground/20 px-3 py-1 text-xs"
          >
            {t("common.dismiss")}
          </button>
        </div>
      )}

      <button
        type="submit"
        disabled={pending}
        className="rounded bg-foreground px-4 py-2 text-background disabled:opacity-50"
      >
        {pending
          ? editing
            ? t("common.saving")
            : t("common.creating")
          : editing
            ? t("common.save")
            : t("triggers.create")}
      </button>
    </form>
  );
}
