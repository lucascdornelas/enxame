/**
 * What stands between what an operator typed and what the API client sends.
 *
 * Two different things stop a submission and they are not the same news. A brace missing
 * from the JSON Schema box is something to fix in the box below the message; a 409 is the
 * server saying no to a form that was written correctly. The drafted forms reported both
 * from one `catch`, because `JSON.parse` was called inside the same `try` as the request —
 * so "you typed this wrong" and "the server refused this" arrived through the same channel,
 * worded the same way, and the operator was left to guess which had happened.
 *
 * Hence the shape here: a failure is a value carrying its `source` before it is a sentence,
 * the parsing happens in a pure function that runs *before* any request can be made, and
 * the sentence is composed in one place rather than in each form — three forms wording the
 * same refusal three ways is the other half of the same problem.
 *
 * This module is also where the tools screen's behaviour lives, rather than in the
 * component that renders it. Not for tidiness: the test runner is configured for plain
 * modules under `src`, so logic reachable without a renderer is logic that gets tested,
 * and the alternative — pulling in a DOM environment and a rendering library to reach four
 * pure functions through a form element — buys assertions about markup that no one asked
 * for. What is left in the component is the part that would only ever be asserted by
 * rendering it anyway.
 */

import { ApiError, type ToolCreate } from "./api";

/** Why a submission did not go through — and, the point of the type, whose problem it is. */
export type Failure =
  | { source: "field"; field: string; problem: string }
  | { source: "server"; status: number; detail: string }
  | { source: "transport"; detail: string };

/** What the operator reads. One wording per source, so the three forms cannot drift. */
export function describeFailure(failure: Failure): string {
  switch (failure.source) {
    case "field":
      // Named first because the field is where the fix is, and the box is on the screen.
      return `${failure.field} ${failure.problem}`;
    case "server":
      // The status is in the text, not only on the error object: 409 "already exists" and
      // 422 "url must be absolute" are both refusals, and the number is what tells an
      // operator whether to change the name or the value.
      return `Rejected by the server (HTTP ${failure.status}): ${failure.detail}`;
    case "transport":
      return `The request did not complete: ${failure.detail}`;
  }
}

/** Sort a thrown value into a failure. `ApiError` is the only one that answered at all. */
export function failureFrom(error: unknown): Failure {
  if (error instanceof ApiError) {
    return { source: "server", status: error.status, detail: error.message };
  }
  // Everything else is the request never arriving — a dropped connection, a DNS failure,
  // the proxy route itself throwing. Deliberately not reported as a server refusal: there
  // is no status to show, and telling an operator the server rejected something it never
  // received sends them to edit a form that was fine.
  return { source: "transport", detail: error instanceof Error ? error.message : String(error) };
}

export type Parsed<T> = { ok: true; value: T } | { ok: false; failure: Failure };

/** The article-and-noun for a JSON value that should have been an object. */
function describeJson(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "an array";
  return `a ${typeof value}`;
}

/**
 * A textarea holding JSON, as the object the API expects — or which field is wrong and why.
 *
 * The type check is not redundant with the API's. `JSON.parse("3")` succeeds, and sending
 * `input_schema: 3` earns a 422 that the operator then has to read as a server refusal
 * when the value never left the browser in a usable state. Rejecting it here keeps the
 * failure attached to the box that holds it.
 */
export function parseJsonObject(field: string, text: string): Parsed<Record<string, unknown>> {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (error) {
    // The parser's own complaint is kept: it carries the position, which is the only part
    // of "this is not valid JSON" that helps in a forty-line schema.
    const reason = error instanceof Error ? error.message : String(error);
    return { ok: false, failure: { source: "field", field, problem: `is not valid JSON: ${reason}` } };
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return {
      ok: false,
      failure: { source: "field", field, problem: `must be a JSON object, not ${describeJson(value)}` },
    };
  }
  return { ok: true, value: value as Record<string, unknown> };
}

/** A tool registration as the form holds it: every field a string, because every field is a box. */
export type ToolDraft = {
  name: string;
  description: string;
  inputSchema: string;
  config: string;
  enabled: boolean;
};

/**
 * The draft as a request body, or the first field that stopped it.
 *
 * Pure, and that is the guarantee: there is no request in this function to make before the
 * parsing has happened. `kind` is fixed because `CONFIG_BY_KIND` has one entry — `transform`
 * is Phase 3, and a select box offering a kind the API answers 422 for is worse than no
 * select box. The names are trimmed because the API's pattern is `^[a-z0-9_]{1,64}$`: a
 * trailing space pasted with the name is a 422 about a regular expression, for a mistake
 * nothing on the screen shows.
 */
export function toolFromDraft(draft: ToolDraft): Parsed<ToolCreate> {
  const inputSchema = parseJsonObject("input_schema", draft.inputSchema);
  if (!inputSchema.ok) return inputSchema;
  const config = parseJsonObject("config", draft.config);
  if (!config.ok) return config;

  return {
    ok: true,
    value: {
      kind: "http",
      name: draft.name.trim(),
      description: draft.description.trim(),
      input_schema: inputSchema.value,
      config: config.value,
      enabled: draft.enabled,
    },
  };
}

/**
 * A starting point for the test box: the schema's own property names, ready to be filled in.
 *
 * A tool is tested by whoever registered it, against a schema they wrote and can no longer
 * see once the form has been submitted, so an empty `{}` asks them to retype it from memory.
 * Values are typed rather than all-empty-string so that a number field does not arrive at
 * the executor as `""`, which the target service reports as its own error and which then
 * reads as the tool being broken.
 *
 * Written defensively though `validate_input_schema` refuses a stored schema this loose:
 * the value comes back from a database that a person can also write to.
 */
export function blankInputFor(inputSchema: Record<string, unknown>): string {
  const properties = inputSchema.properties;
  if (properties === null || typeof properties !== "object" || Array.isArray(properties)) {
    return "{}";
  }

  const blank: Record<string, unknown> = {};
  for (const [name, definition] of Object.entries(properties as Record<string, unknown>)) {
    const type =
      definition !== null && typeof definition === "object"
        ? (definition as { type?: unknown }).type
        : undefined;
    blank[name] = blankFor(type);
  }
  return JSON.stringify(blank, null, 2);
}

function blankFor(type: unknown): unknown {
  switch (type) {
    case "number":
    case "integer":
      return 0;
    case "boolean":
      return false;
    case "array":
      return [];
    case "object":
      return {};
    default:
      // Including an unknown type: `graph.tools._build_model` falls back to `str` for
      // anything it does not recognise, so a string is what the run would have expected.
      return "";
  }
}
