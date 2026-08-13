"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { api, type Agent, type TriggerType } from "@/lib/api";
import {
  CHAINABLE_STATUSES,
  describeFailure,
  failureFrom,
  triggerFromDraft,
  webhookUrl,
} from "@/lib/forms";

const TYPES: { value: TriggerType; label: string; hint: string }[] = [
  { value: "cron", label: "Schedule", hint: "Runs on a cron expression, in a zone you pick." },
  {
    value: "webhook",
    label: "Webhook",
    hint: "Gives you a URL. Anything that POSTs to it starts a run.",
  },
  {
    value: "agent_completion",
    label: "After another agent",
    hint: "Runs when the agent you name finishes.",
  },
  { value: "manual", label: "Manual", hint: "Never fires by itself; you press the button." },
];

const TEMPLATE_HINT: Record<TriggerType, string> = {
  cron: "No payload — a schedule has nothing to interpolate.",
  webhook: "Read the posted body with {{ payload.field }}, including nested paths.",
  agent_completion:
    "Read the previous run with {{ source.output }}, {{ source.status }}, {{ source.error }}.",
  manual: "Read the payload you type when firing with {{ payload.field }}.",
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
export function TriggerForm({ agents }: { agents: Agent[] }) {
  const router = useRouter();
  const fieldId = useId();

  const [type, setType] = useState<TriggerType>("cron");
  const [name, setName] = useState("");
  const [agentId, setAgentId] = useState(agents[0]?.id ?? "");
  const [inputTemplate, setInputTemplate] = useState("");
  const [cronExpression, setCronExpression] = useState("0 8 * * *");
  // The browser's own zone, which is the operator's, and the answer they meant in almost
  // every case. Typed rather than picked from a list of six hundred: the field accepts any
  // IANA name and the API refuses the rest by name.
  const [timezone, setTimezone] = useState(
    Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  const [sourceAgentId, setSourceAgentId] = useState(agents[0]?.id ?? "");
  const [onStatus, setOnStatus] = useState<string[]>(["succeeded"]);
  const [enabled, setEnabled] = useState(true);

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
      setPreviewError(describeFailure(failureFrom(thrown)));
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
      setError(describeFailure(built.failure));
      return;
    }

    setPending(true);
    setError(null);
    try {
      const trigger = await api.createTrigger(built.value);
      setCreated({
        url: trigger.webhook_token
          ? webhookUrl(window.location.origin, trigger.webhook_token)
          : null,
        warning: trigger.cycle_warning,
      });
      setName("");
      setInputTemplate("");
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown)));
    } finally {
      setPending(false);
    }
  }

  if (agents.length === 0) {
    return (
      <p className="rounded border border-foreground/15 p-4 text-sm text-foreground/60">
        Register an agent first — a trigger is a way of starting one.
      </p>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border border-foreground/15 p-4">
      <div>
        <label htmlFor={`${fieldId}-type`} className="block text-sm font-medium">
          Type
        </label>
        <select
          id={`${fieldId}-type`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={type}
          onChange={(event) => setType(event.target.value as TriggerType)}
        >
          {TYPES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <p className="mt-1 text-xs text-foreground/60">
          {TYPES.find((option) => option.value === type)?.hint}
        </p>
      </div>

      <div>
        <label htmlFor={`${fieldId}-name`} className="block text-sm font-medium">
          Name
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
          Agent to run
        </label>
        <select
          id={`${fieldId}-agent`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={agentId}
          onChange={(event) => setAgentId(event.target.value)}
        >
          {agents.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {/* Said in the option itself rather than only after the fact: every run this
                  trigger starts is refused while the agent is paused. */}
              {agent.status === "paused" ? `${agent.name} — paused` : agent.name}
            </option>
          ))}
        </select>
      </div>

      {type === "cron" && (
        <div className="space-y-2 rounded border border-foreground/10 p-3">
          <div>
            <label htmlFor={`${fieldId}-cron`} className="block text-sm font-medium">
              Cron expression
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
              Timezone
            </label>
            <p className="text-xs text-foreground/60">
              An IANA name. 08:00 means 08:00 here, not in UTC.
            </p>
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
            Preview next 5 runs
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
              Agent to follow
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
            <legend className="text-sm font-medium">Fire when it ends as</legend>
            <p className="text-xs text-foreground/60">
              Chaining from a failure is legitimate — an agent that reports errors has nothing
              else to react to.
            </p>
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
          Input template
        </label>
        <p className="text-xs text-foreground/60">{TEMPLATE_HINT[type]}</p>
        <textarea
          id={`${fieldId}-template`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
          value={inputTemplate}
          onChange={(event) => setInputTemplate(event.target.value)}
          rows={4}
          required
        />
        <p className="mt-1 text-xs text-foreground/60">
          A placeholder that is not in the payload resolves to nothing and the run records a
          warning — it does not stop.
        </p>
      </div>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)}
        />
        Enabled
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
              <p className="font-medium">
                This URL is shown once. Copy it now — the only way to see one again is to
                regenerate, which breaks every sender using the old one.
              </p>
              <code className="mt-1 block overflow-x-auto rounded bg-foreground/5 p-2 font-mono text-xs">
                {created.url}
              </code>
            </div>
          )}
          {created.warning && <p>{created.warning}</p>}
          <button
            type="button"
            onClick={() => setCreated(null)}
            className="rounded border border-foreground/20 px-3 py-1 text-xs"
          >
            Dismiss
          </button>
        </div>
      )}

      <button
        type="submit"
        disabled={pending}
        className="rounded bg-foreground px-4 py-2 text-background disabled:opacity-50"
      >
        {pending ? "Creating…" : "Create trigger"}
      </button>
    </form>
  );
}
