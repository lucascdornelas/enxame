"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { api } from "@/lib/api";
import { describeFailure, failureFrom, toolFromDraft, type ToolKind } from "@/lib/forms";

const EXAMPLE_SCHEMA = JSON.stringify(
  { type: "object", properties: { city: { type: "string" } }, required: ["city"] },
  null,
  2,
);

const EXAMPLE_CONFIG = JSON.stringify(
  { method: "GET", url_template: "https://api.example.com/weather/{city}" },
  null,
  2,
);

const EXAMPLE_EXPRESSION = "data[?status == 'late'] | {count: length(@), total: sum(@[].value)}";

/**
 * Register a tool.
 *
 * It calls `api.createTool` rather than `fetch("/api/tools")`: the client is what turns
 * `{"detail": ...}` into a sentence and keeps the status, and a hand-rolled `fetch` here
 * would put a raw JSON body in front of the operator — the exact defect the client was
 * written to remove. The parsing of the two JSON boxes happens in `toolFromDraft`, before
 * any request exists, so a missing brace cannot arrive through the same channel as a 409.
 */
export function ToolForm() {
  const router = useRouter();
  const fieldId = useId();

  const [kind, setKind] = useState<ToolKind>("http");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [inputSchema, setInputSchema] = useState(EXAMPLE_SCHEMA);
  const [config, setConfig] = useState(EXAMPLE_CONFIG);
  const [expression, setExpression] = useState(EXAMPLE_EXPRESSION);
  const [enabled, setEnabled] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    // The button is disabled while a create is in flight; this is the same guard from the
    // other side, for the Enter key and for the click that lands in the same tick as the
    // one that started the request. Two creates from one intent means the second answers
    // 409 for a name the operator submitted once, which reads as the name being taken.
    if (pending) return;

    const built = toolFromDraft({ kind, name, description, inputSchema, config, expression, enabled });
    if (!built.ok) {
      setError(describeFailure(built.failure));
      return;
    }

    setPending(true);
    setError(null);
    try {
      await api.createTool(built.value);
      // The two JSON boxes keep their contents on purpose: tools arrive in families, and
      // the next one usually differs from this one by a path. The name must be cleared —
      // it is the unique column, so leaving it is an invitation to a 409.
      setName("");
      setDescription("");
      // The list is a server component; this is what re-renders it with the new row.
      router.refresh();
    } catch (thrown) {
      setError(describeFailure(failureFrom(thrown)));
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border border-foreground/15 p-4">
      <div>
        <label htmlFor={`${fieldId}-kind`} className="block text-sm font-medium">
          Kind
        </label>
        <p className="text-xs text-foreground/60">
          {kind === "http"
            ? "Calls an external service over HTTPS."
            : "Reshapes data already in this run, without calling anything."}
        </p>
        {/* First, and it decides the rest of the form: the two kinds share a name, a
            description and a switch, and share nothing else. Rendering both sets of fields
            and disabling one would leave an operator filling in boxes that are not part of
            the registration they are making. */}
        <select
          id={`${fieldId}-kind`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={kind}
          onChange={(event) => setKind(event.target.value as ToolKind)}
        >
          <option value="http">http — call a service</option>
          <option value="transform">transform — reshape data</option>
        </select>
      </div>

      <div>
        {/* Real labels rather than placeholders throughout: a placeholder disappears at the
            first keystroke and is not what a screen reader announces as the field's name. */}
        <label htmlFor={`${fieldId}-name`} className="block text-sm font-medium">
          Name
        </label>
        <p className="text-xs text-foreground/60">
          Lowercase letters, digits and underscores. The model calls the tool by this name.
        </p>
        <input
          id={`${fieldId}-name`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono"
          value={name}
          onChange={(event) => setName(event.target.value)}
          // The API's own pattern, so the browser refuses before the request does.
          pattern="[a-z0-9_]{1,64}"
          maxLength={64}
          required
        />
      </div>

      <div>
        <label htmlFor={`${fieldId}-description`} className="block text-sm font-medium">
          Description
        </label>
        <p className="text-xs text-foreground/60">
          Say what it does and when to use it. This text is what the model reads to decide.
        </p>
        <textarea
          id={`${fieldId}-description`}
          className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          rows={3}
          required
        />
      </div>

      {kind === "http" ? (
        <>
          <div>
            <label htmlFor={`${fieldId}-schema`} className="block text-sm font-medium">
              input_schema (JSON Schema)
            </label>
            <textarea
              id={`${fieldId}-schema`}
              className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
              value={inputSchema}
              onChange={(event) => setInputSchema(event.target.value)}
              rows={8}
              spellCheck={false}
            />
          </div>

          <div>
            <label htmlFor={`${fieldId}-config`} className="block text-sm font-medium">
              config
            </label>
            <p className="text-xs text-foreground/60">
              The HTTP call: method, url_template, and optionally headers, body_template, auth,
              response_path. The URL must be https.
            </p>
            <textarea
              id={`${fieldId}-config`}
              className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
              value={config}
              onChange={(event) => setConfig(event.target.value)}
              rows={6}
              spellCheck={false}
            />
          </div>
        </>
      ) : (
        <div>
          <label htmlFor={`${fieldId}-expression`} className="block text-sm font-medium">
            expression (JMESPath)
          </label>
          {/* No input_schema box, and that absence is the design: the platform generates the
              calling convention for this kind, so there is nothing here to write. */}
          <p className="text-xs text-foreground/60">
            Evaluated against <code>{"{\"data\": …}"}</code>. The agent chooses <em>what</em>{" "}
            to transform — an earlier step of the run, by its number, or values inline — and
            this expression is <em>how</em>, fixed for every call.
          </p>
          <textarea
            id={`${fieldId}-expression`}
            className="mt-1 w-full rounded border border-foreground/20 bg-transparent p-2 font-mono text-xs"
            value={expression}
            onChange={(event) => setExpression(event.target.value)}
            rows={4}
            spellCheck={false}
            required
          />
          <p className="mt-1 text-xs text-foreground/60">
            Checked when you submit — the server compiles it with the same library that will
            evaluate it, so an expression accepted here is one that runs.
          </p>
        </div>
      )}

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)}
        />
        {/* Settable here and nowhere else: this phase's API has no update route, so a tool
            registered as disabled stays that way until it is deleted and registered again. */}
        Enabled — a disabled tool is never bound to an agent&apos;s model
      </label>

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
        {pending ? "Creating…" : "Create tool"}
      </button>
    </form>
  );
}
