"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useI18n } from "@/i18n/context";
import { describeFailure } from "@/i18n/errors";
import { api, type Tool, type ToolTestResult } from "@/lib/api";
import { blankInputFor, failureFrom, parseJsonObject } from "@/lib/forms";

import { ToolForm } from "./tool-form";

/**
 * The two things an operator does to a tool that already exists: try it, and remove it.
 *
 * Both are on the screen because the API has both and neither is reachable any other way.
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
    // A tool is deleted by one click on a row among rows, and nothing brings it back.
    if (!window.confirm(t("tools.confirmDelete", { name }))) return;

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
    <div className="mt-3 border-t border-foreground/10 pt-3">
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setTesting((open) => !open)}
          className="rounded border border-foreground/20 px-3 py-1 text-sm"
          aria-expanded={testing}
          aria-controls={`${fieldId}-panel`}
        >
          {testing ? t("tools.hideTest") : t("tools.test")}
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
          onClick={toggleEnabled}
          disabled={pending}
          className="rounded border border-foreground/20 px-3 py-1 text-sm disabled:opacity-50"
        >
          {tool.enabled ? t("tools.disable") : t("tools.enable")}
        </button>
        <button
          type="button"
          onClick={remove}
          disabled={pending}
          className="rounded border border-red-600/40 px-3 py-1 text-sm text-red-600 disabled:opacity-50 dark:text-red-400"
        >
          {t("common.delete")}
        </button>
      </div>

      {editing && (
        <div className="mt-3">
          <ToolForm initial={tool} onDone={() => setEditing(false)} />
          <p className="mt-2 text-xs text-foreground/50">{t("tools.editLive")}</p>
        </div>
      )}

      {testing && (
        <form id={`${fieldId}-panel`} onSubmit={runTest} className="mt-3 space-y-2">
          <label htmlFor={`${fieldId}-input`} className="block text-sm font-medium">
            {t("tools.input")}
          </label>
          <textarea
            id={`${fieldId}-input`}
            className="w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            rows={5}
            spellCheck={false}
          />
          <button
            type="submit"
            disabled={pending}
            className="rounded bg-foreground px-3 py-1 text-sm text-background disabled:opacity-50"
          >
            {pending ? t("tools.running") : t("tools.runTool")}
          </button>
        </form>
      )}

      {result && (
        <div className="mt-3 rounded border border-foreground/15 p-3">
          <p className="text-sm font-medium">
            {result.is_error ? t("tools.reportedError") : t("tools.answered")}
            {result.status_code !== null && (
              <span className="ml-2 font-normal text-foreground/60">
                HTTP {result.status_code}
              </span>
            )}
          </p>
          <pre className="mt-2 max-h-64 overflow-auto rounded bg-foreground/5 p-2 font-mono text-xs whitespace-pre-wrap">
            {result.content}
          </pre>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
