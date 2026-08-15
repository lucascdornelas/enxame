"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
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
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t("triggers.needAnAgent")}
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardContent>
        <form onSubmit={submit} className="space-y-5">
          {editing && (
            <p className="text-xs text-muted-foreground">{t("triggers.editFixed")}</p>
          )}

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-type`}>{t("triggers.type")}</Label>
            <Select
              value={type}
              onValueChange={(value) => setType(value as TriggerType)}
              disabled={editing}
            >
              <SelectTrigger id={`${fieldId}-type`} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {TYPES.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {t(option.label)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">
              {t(TYPES.find((option) => option.value === type)!.hint)}
            </p>
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-name`}>{t("field.name")}</Label>
            <Input
              id={`${fieldId}-name`}
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-agent`}>{t("triggers.agentToRun")}</Label>
            <Select value={agentId} onValueChange={setAgentId} disabled={editing}>
              <SelectTrigger id={`${fieldId}-agent`} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {agents.map((agent) => (
                  <SelectItem key={agent.id} value={agent.id}>
                    {/* Said in the option itself rather than only after the fact: every run
                        this trigger starts is refused while the agent is paused. */}
                    {agent.status === "paused"
                      ? t("triggers.agentPausedOption", { name: agent.name })
                      : agent.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {type === "cron" && (
            <div className="space-y-4 rounded-md border p-4">
              <div className="space-y-2">
                <Label htmlFor={`${fieldId}-cron`}>{t("field.cronExpression")}</Label>
                <Input
                  id={`${fieldId}-cron`}
                  className="font-mono"
                  value={cronExpression}
                  onChange={(event) => setCronExpression(event.target.value)}
                  spellCheck={false}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${fieldId}-tz`}>{t("field.timezone")}</Label>
                <p className="text-xs text-muted-foreground">{t("triggers.timezoneHint")}</p>
                <Input
                  id={`${fieldId}-tz`}
                  className="font-mono"
                  value={timezone}
                  onChange={(event) => setTimezone(event.target.value)}
                  spellCheck={false}
                />
              </div>
              <Button type="button" size="sm" variant="outline" onClick={showPreview}>
                {t("triggers.preview")}
              </Button>
              {previewError && (
                <p role="alert" className="text-sm text-destructive">
                  {previewError}
                </p>
              )}
              {preview && (
                <ol className="font-mono text-xs tabular-nums text-muted-foreground">
                  {preview.map((when) => (
                    <li key={when}>{when}</li>
                  ))}
                </ol>
              )}
            </div>
          )}

          {type === "agent_completion" && (
            <div className="space-y-4 rounded-md border p-4">
              <div className="space-y-2">
                <Label htmlFor={`${fieldId}-source`}>{t("field.sourceAgent")}</Label>
                <Select value={sourceAgentId} onValueChange={setSourceAgentId}>
                  <SelectTrigger id={`${fieldId}-source`} className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {agents.map((agent) => (
                      <SelectItem key={agent.id} value={agent.id}>
                        {agent.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">{t("triggers.fireWhenEndsAs")}</legend>
                <p className="text-xs text-muted-foreground">
                  {t("triggers.chainFromFailureHint")}
                </p>
                <div className="flex flex-wrap gap-4">
                  {CHAINABLE_STATUSES.map((status) => (
                    <div key={status} className="flex items-center gap-2">
                      <Checkbox
                        id={`${fieldId}-status-${status}`}
                        checked={onStatus.includes(status)}
                        onCheckedChange={(value) => toggleStatus(status, value === true)}
                      />
                      <Label
                        htmlFor={`${fieldId}-status-${status}`}
                        className="font-mono font-normal"
                      >
                        {status}
                      </Label>
                    </div>
                  ))}
                </div>
              </fieldset>
            </div>
          )}

          <div className="space-y-2">
            <Label htmlFor={`${fieldId}-template`}>{t("triggers.inputTemplate")}</Label>
            <p className="text-xs text-muted-foreground">{t(TEMPLATE_HINT[type])}</p>
            <Textarea
              id={`${fieldId}-template`}
              className="font-mono text-xs"
              value={inputTemplate}
              onChange={(event) => setInputTemplate(event.target.value)}
              rows={4}
              required
            />
            <p className="text-xs text-muted-foreground">{t("triggers.placeholderHint")}</p>
          </div>

          <div className="flex items-center gap-2">
            <Checkbox
              id={`${fieldId}-enabled`}
              checked={enabled}
              onCheckedChange={(value) => setEnabled(value === true)}
            />
            <Label htmlFor={`${fieldId}-enabled`} className="font-normal">
              {t("triggers.enabled")}
            </Label>
          </div>

          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}

          {created && (
            <Card className="border-amber-500/40 bg-amber-500/10">
              <CardContent className="space-y-2 text-sm">
                {created.url && (
                  <div>
                    <p className="font-medium">{t("triggers.urlShownOnce")}</p>
                    <code className="mt-1 block overflow-x-auto rounded-md bg-background/60 p-2 font-mono text-xs">
                      {created.url}
                    </code>
                  </div>
                )}
                {/* Still English: `describe_cycle` composes this from agent names and sends
                    no code, so there is nothing here to look up. Closing it means the API
                    sending the cycle as data. */}
                {created.warning && <p>{created.warning}</p>}
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setCreated(null)}
                >
                  {t("common.dismiss")}
                </Button>
              </CardContent>
            </Card>
          )}

          <Button type="submit" disabled={pending}>
            {pending
              ? editing
                ? t("common.saving")
                : t("common.creating")
              : editing
                ? t("common.save")
                : t("triggers.create")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
