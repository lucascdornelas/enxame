"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Tool, type ToolTestResult } from "@/lib/api";
import { blankInputFor, failureFrom, parseJsonObject } from "@/lib/forms";
import { useCurrentMember } from "@/lib/use-current-member";

import { ToolForm } from "./tool-form";

/**
 * The things an operator does to a tool that already exists: try it, edit it, switch it off,
 * remove it.
 *
 * All four are on the screen because the API has all four and none is reachable any other way.
 * `POST /tools/{id}/test` is the path for debugging a registration — it runs the tool alone,
 * so a wrong `url_template` is found here instead of inside a run, minutes later, as a
 * sentence the model wrote about a tool that failed. `DELETE` answers 409 while an agent
 * still holds the tool, which is the database refusing to strip a capability from an agent
 * that lists it: information to show, not an error to swallow.
 */
export function ToolActions({ tool }: { tool: Tool }) {
  const { id, kind, name, input_schema: inputSchema } = tool;
  const router = useRouter();
  const fieldId = useId();
  const { t } = useI18n();
  const { canDelete, canEditTopology } = useCurrentMember();

  const [editing, setEditing] = useState(false);
  const [testing, setTesting] = useState(false);
  // From the schema, computed once: the operator wrote it, then submitted the form that
  // showed it, and asking them to retype the property names to try the tool is asking them
  // to guess at their own registration.
  const [input, setInput] = useState(() => blankInputFor(inputSchema, kind));
  const [result, setResult] = useState<ToolTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function runTest(event: FormEvent) {
    event.preventDefault();
    if (pending) return;

    const parsed = parseJsonObject("input", input);
    if (!parsed.ok) {
      setError(describeFailure(parsed.failure, t));
      setResult(null);
      return;
    }

    setPending(true);
    setError(null);
    setResult(null);
    try {
      // A failed call is a 200 carrying `is_error`, so it lands here rather than in the
      // catch — and it is rendered as a result below. "The service answered 500" is the
      // answer to what this tool does, not a failure to answer.
      setResult(await api.testTool(id, parsed.value));
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  async function toggleEnabled() {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await api.patchTool(id, { enabled: !tool.enabled });
      router.refresh();
    } catch (thrown) {
      // Reported rather than dropped. The kill switch failing silently leaves a tool an
      // operator believes is off, which is the whole thing this button exists to prevent.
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
      await api.deleteTool(id);
      router.refresh();
    } catch (thrown) {
      // Where the 409 arrives: "the tool is in use by an agent", which tells the operator
      // to detach it first rather than that the delete broke.
      setError(describeFailure(failureFrom(thrown), t));
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <Separator className="my-4" />
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setTesting((open) => !open)}
          aria-expanded={testing}
          aria-controls={`${fieldId}-panel`}
        >
          {testing ? t("tools.hideTest") : t("tools.test")}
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
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={toggleEnabled}
            disabled={pending}
          >
            {tool.enabled ? t("tools.disable") : t("tools.enable")}
          </Button>
        )}
        {/* The only irreversible one on this row, and the only one behind a question. */}
        {canDelete && (
          <ConfirmButton
            question={t("tools.confirmDelete", { name })}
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
          <ToolForm initial={tool} onDone={() => setEditing(false)} />
          <p className="mt-2 text-xs text-muted-foreground">{t("tools.editLive")}</p>
        </div>
      )}

      {testing && (
        <form id={`${fieldId}-panel`} onSubmit={runTest} className="mt-4 space-y-2">
          <Label htmlFor={`${fieldId}-input`}>{t("tools.input")}</Label>
          <Textarea
            id={`${fieldId}-input`}
            className="font-mono text-xs"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            rows={5}
            spellCheck={false}
          />
          <Button type="submit" size="sm" disabled={pending}>
            {pending ? t("tools.running") : t("tools.runTool")}
          </Button>
        </form>
      )}

      {result && (
        <div className="mt-4 rounded-md border p-3">
          <p className="text-sm font-medium">
            {result.is_error ? t("tools.reportedError") : t("tools.answered")}
            {result.status_code !== null && (
              <span className="ml-2 font-mono text-xs font-normal tabular-nums text-muted-foreground">
                HTTP {result.status_code}
              </span>
            )}
          </p>
          <pre className="mt-2 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-xs whitespace-pre-wrap">
            {result.content}
          </pre>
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
