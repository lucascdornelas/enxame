/**
 * The forms' behaviour, which is everything about them that is not markup: what a malformed
 * field says, how that differs from what a refusal says, and what a valid draft turns into.
 *
 * Assertions are on whole values rather than on fragments. `toThrow("...")` and `toContain`
 * match substrings, and every message here is a substring of a longer one that would be
 * wrong in a way such an assertion could not see — a failure reported against the wrong
 * field still contains the reason, and a raw API body still contains the detail.
 */

import { describe, expect, test } from "vitest";

import { ApiError } from "./api";
import {
  blankInputFor,
  describeFailure,
  failureFrom,
  parseJsonObject,
  toolFromDraft,
  type Failure,
  type Parsed,
  type ToolDraft,
} from "./forms";

/** A draft that would be accepted, so each test can spoil exactly one thing about it. */
function draft(overrides: Partial<ToolDraft> = {}): ToolDraft {
  return {
    name: "weather",
    description: "Reads the current temperature for a city.",
    inputSchema: '{"type":"object","properties":{"city":{"type":"string"}}}',
    config: '{"method":"GET","url_template":"https://example.test/{city}"}',
    enabled: true,
    ...overrides,
  };
}

function accepted<T>(result: Parsed<T>): T {
  if (!result.ok) throw new Error(`expected acceptance, got ${describeFailure(result.failure)}`);
  return result.value;
}

function rejected<T>(result: Parsed<T>): Failure {
  if (result.ok) throw new Error(`expected a failure, got ${JSON.stringify(result.value)}`);
  return result.failure;
}

/** The failing field's name, and a check that the failure was blamed on a field at all. */
function blamedField(result: Parsed<unknown>): string {
  const failure = rejected(result);
  expect(failure.source).toBe("field");
  return failure.source === "field" ? failure.field : "";
}

describe("parsing a JSON field", () => {
  test("an object comes back as an object", () => {
    expect(parseJsonObject("config", '{"method":"GET"}')).toEqual({
      ok: true,
      value: { method: "GET" },
    });
  });

  test("a syntax error is reported against the field that holds it", () => {
    const failure = rejected(parseJsonObject("input_schema", '{"type":'));

    // The parser's wording is V8's; the field, the source and the category are ours, and a
    // regular expression pins the reason to a place rather than to a message.
    expect(failure).toMatchObject({ source: "field", field: "input_schema" });
    expect(failure.source === "field" && failure.problem).toMatch(/^is not valid JSON: \S/);
  });

  test("valid JSON that is not an object is still the field's problem", () => {
    // Each of these parses. Sending one earns a 422, which reads as the server refusing a
    // form the operator has no reason to think was wrong.
    expect(parseJsonObject("config", "[1, 2]")).toEqual({
      ok: false,
      failure: { source: "field", field: "config", problem: "must be a JSON object, not an array" },
    });
    expect(parseJsonObject("config", "3")).toEqual({
      ok: false,
      failure: { source: "field", field: "config", problem: "must be a JSON object, not a number" },
    });
    expect(parseJsonObject("config", "null")).toEqual({
      ok: false,
      failure: { source: "field", field: "config", problem: "must be a JSON object, not null" },
    });
    expect(parseJsonObject("config", '"{}"')).toEqual({
      ok: false,
      failure: { source: "field", field: "config", problem: "must be a JSON object, not a string" },
    });
  });
});

describe("building a tool from a draft", () => {
  test("a good draft becomes the body the API documents", () => {
    expect(accepted(toolFromDraft(draft()))).toEqual({
      kind: "http",
      name: "weather",
      description: "Reads the current temperature for a city.",
      input_schema: { type: "object", properties: { city: { type: "string" } } },
      config: { method: "GET", url_template: "https://example.test/{city}" },
      enabled: true,
    });
  });

  test("the name is trimmed, because the API's pattern has no room for a space", () => {
    const tool = accepted(toolFromDraft(draft({ name: "  weather \n", description: " reads it " })));

    expect(tool.name).toBe("weather");
    expect(tool.description).toBe("reads it");
  });

  test("a malformed schema is a field failure, and no body is produced", () => {
    expect(blamedField(toolFromDraft(draft({ inputSchema: "{" })))).toBe("input_schema");
  });

  test("a malformed config is named as config, not as the schema", () => {
    expect(blamedField(toolFromDraft(draft({ config: "{oops}" })))).toBe("config");
  });

  test("when both fields are malformed the first box on the screen is the one reported", () => {
    expect(blamedField(toolFromDraft(draft({ inputSchema: "{", config: "{" })))).toBe("input_schema");
  });

  test("a disabled tool stays disabled in the body", () => {
    expect(accepted(toolFromDraft(draft({ enabled: false }))).enabled).toBe(false);
  });
});

describe("sorting a thrown value", () => {
  test("an ApiError is the server refusing, with its status kept", () => {
    expect(failureFrom(new ApiError(409, "a tool with that name already exists"))).toEqual({
      source: "server",
      status: 409,
      detail: "a tool with that name already exists",
    });
  });

  test("anything else is the request not arriving", () => {
    expect(failureFrom(new TypeError("fetch failed"))).toEqual({
      source: "transport",
      detail: "fetch failed",
    });
  });

  test("a thrown non-error still reads as something", () => {
    expect(failureFrom("boom")).toEqual({ source: "transport", detail: "boom" });
  });
});

describe("what the operator is shown", () => {
  test("a field failure names the box to fix", () => {
    expect(
      describeFailure({
        source: "field",
        field: "config",
        problem: "must be a JSON object, not an array",
      }),
    ).toBe("config must be a JSON object, not an array");
  });

  test("a refusal is marked as the server's, with the status in the sentence", () => {
    expect(
      describeFailure({ source: "server", status: 409, detail: "the tool is in use by an agent" }),
    ).toBe("Rejected by the server (HTTP 409): the tool is in use by an agent");
  });

  test("a request that never arrived is not reported as a refusal", () => {
    expect(describeFailure({ source: "transport", detail: "fetch failed" })).toBe(
      "The request did not complete: fetch failed",
    );
  });
});

describe("the test box's starting value", () => {
  test("every property is offered, typed the way the schema declares it", () => {
    const blank = blankInputFor({
      type: "object",
      properties: {
        city: { type: "string" },
        days: { type: "integer" },
        metric: { type: "boolean" },
        tags: { type: "array" },
        extra: { type: "object" },
        guess: {},
      },
    });

    expect(JSON.parse(blank)).toEqual({
      city: "",
      days: 0,
      metric: false,
      tags: [],
      extra: {},
      guess: "",
    });
  });

  test("a schema with no usable properties still gives a valid starting point", () => {
    // Refused at registration, but reachable by whoever writes to the database by hand —
    // and a crash here would take out the whole list, not just one box.
    expect(blankInputFor({ type: "object" })).toBe("{}");
    expect(blankInputFor({ properties: [] })).toBe("{}");
    expect(blankInputFor({ properties: null })).toBe("{}");
  });
});
