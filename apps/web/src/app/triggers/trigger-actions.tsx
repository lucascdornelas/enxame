"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Agent, type Trigger } from "@/lib/api";
import { failureFrom, parseJsonObject, webhookUrl } from "@/lib/forms";
import { useCurrentMember } from "@/lib/use-current-member";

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
  const { canDelete, canEditTopology } = useCurrentMember();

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
    <>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setFiring((open) => !open)}
          aria-expanded={firing}
        >
          {firing ? t("common.cancel") : t("triggers.fireNow")}
        </Button>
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
        {canEditTopology && (
          <Button type="button" size="sm" variant="outline" onClick={toggle} disabled={pending}>
            {enabled ? t("triggers.disable") : t("triggers.enable")}
          </Button>
        )}
        {type === "webhook" && canEditTopology && (
          // Behind a question because it is irreversible in the way that matters: the old URL
          // stops working the moment the new one exists, and whatever was calling it fails
          // silently until somebody notices.
          <ConfirmButton
            question={t("triggers.confirmRegenerate", { name })}
            confirmLabel={t("triggers.regenerateToken")}
            onConfirm={regenerate}
            disabled={pending}
            variant="outline"
          >
            {t("triggers.regenerateToken")}
          </ConfirmButton>
        )}
        {canDelete && (
          <ConfirmButton
            question={t("triggers.confirmDelete", { name })}
            confirmLabel={t("common.delete")}
            onConfirm={remove}
            disabled={pending}
          >
            {t("common.delete")}
          </ConfirmButton>
        )}
      </div>

      {editing && (
        <div className="mt-4">
          <TriggerForm agents={agents} initial={trigger} onDone={() => setEditing(false)} />
        </div>
      )}

      {firing && (
        <form onSubmit={fire} className="mt-4 space-y-2">
          <Label htmlFor={`${fieldId}-payload`} className="text-xs text-muted-foreground">
            {t("triggers.payloadLabel")}
          </Label>
          <Textarea
            id={`${fieldId}-payload`}
            className="font-mono text-xs"
            value={payload}
            onChange={(event) => setPayload(event.target.value)}
            rows={4}
            spellCheck={false}
          />
          <Button type="submit" size="sm" disabled={pending}>
            {pending ? t("triggers.firing") : t("triggers.fire")}
          </Button>
        </form>
      )}

      {rotatedUrl && (
        <Card className="mt-4 border-amber-500/40 bg-amber-500/10">
          <CardContent className="space-y-2 text-sm">
            <p className="font-medium">{t("triggers.newUrlOnce")}</p>
            <code className="block overflow-x-auto rounded-md bg-background/60 p-2 font-mono text-xs">
              {rotatedUrl}
            </code>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setRotatedUrl(null)}
            >
              {t("common.dismiss")}
            </Button>
          </CardContent>
        </Card>
      )}

      {note && <p className="mt-3 text-sm text-muted-foreground">{note}</p>}
      {error && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      )}
    </>
  );
}
