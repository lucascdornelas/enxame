/**
 * The run screens' behaviour, and above all the merge.
 *
 * The stream this merges is allowed to repeat a step and to deliver steps out of order —
 * that is the guarantee `api.routes.runs` documents, not a defect to be defended against
 * here — so the cases below are the ones a live run actually produces: a gap the bus left,
 * filled at the end; the same step arriving twice; a reconnection replaying from an id the
 * browser held. Assertions are on whole arrays rather than on lengths, because a merge that
 * put a step in the wrong place keeps the count right.
 */

import { describe, expect, test } from "vitest";

import type { RunStep } from "./api";
import { formatCostCents, mergeStep, parseStep, stepBody, stepLabel, utcStamp } from "./runs";

function step(ordinal: number, overrides: Partial<RunStep> = {}): RunStep {
  return {
    ordinal,
    iteration: 1,
    type: "text",
    payload: { text: `step ${ordinal}` },
    duration_ms: 12,
    ...overrides,
  };
}

const ordinals = (steps: RunStep[]) => steps.map((s) => s.ordinal);

describe("merging a step into the history", () => {
  test("a step past the end is appended", () => {
    expect(ordinals(mergeStep([step(1), step(2)], step(3)))).toEqual([1, 2, 3]);
  });

  test("a step the bus skipped lands where it belongs, not where it arrived", () => {
    // The backend delivers 3 live, loses 2, and hands 2 over in the flush before `done`.
    const afterGap = mergeStep([step(1), step(3)], step(2));

    expect(ordinals(afterGap)).toEqual([1, 2, 3]);
  });

  test("the first step of a run that arrives after a later one goes first", () => {
    expect(ordinals(mergeStep([step(4)], step(1)))).toEqual([1, 4]);
  });

  test("a step already in the history is dropped", () => {
    expect(ordinals(mergeStep([step(1), step(2)], step(2)))).toEqual([1, 2]);
  });

  test("a duplicate hands back the same array, so nothing re-renders", () => {
    const history = [step(1), step(2)];

    expect(mergeStep(history, step(2))).toBe(history);
  });

  test("a step that is not a duplicate hands back a new array", () => {
    const history = [step(1)];

    expect(mergeStep(history, step(2))).not.toBe(history);
  });

  test("the duplicate that is kept is the one already shown", () => {
    // Same ordinal, different body: the two are the same step, seen twice. Replacing the
    // shown one would repaint it for no reason, and the stored copy is the one the flush
    // sends, so preferring the arrival would mean the last word going to the bus.
    const history = [step(1, { payload: { text: "stored" } })];

    expect(mergeStep(history, step(1, { payload: { text: "republished" } }))[0].payload).toEqual({
      text: "stored",
    });
  });

  test("a whole run arriving in reverse still reads in order", () => {
    const history = [step(5), step(4), step(3), step(2), step(1)].reduce(mergeStep, [] as RunStep[]);

    expect(ordinals(history)).toEqual([1, 2, 3, 4, 5]);
  });
});

describe("parsing a step frame", () => {
  test("a frame the API wrote comes back as a step", () => {
    expect(parseStep(JSON.stringify(step(7)))).toEqual(step(7));
  });

  test("a body that is not JSON is not a step", () => {
    expect(parseStep("<html>502</html>")).toBeNull();
  });

  test("JSON that is not an object is not a step", () => {
    expect(parseStep("7")).toBeNull();
    expect(parseStep("null")).toBeNull();
  });

  test("a step with no ordinal is refused rather than placed arbitrarily", () => {
    // The ordinal is the key, the sort and the deduplication at once. A step without one
    // would collide with every other such step and take a position it has no claim to.
    expect(parseStep(JSON.stringify({ type: "text", payload: {}, iteration: 1 }))).toBeNull();
    expect(parseStep(JSON.stringify({ ...step(1), ordinal: "3" }))).toBeNull();
  });

  test("a step with no type is refused", () => {
    expect(parseStep(JSON.stringify({ ...step(1), type: 3 }))).toBeNull();
  });

  test("a step with no payload object is refused", () => {
    expect(parseStep(JSON.stringify({ ...step(1), payload: "text" }))).toBeNull();
  });

  test("the fields that are only shown fall back rather than refusing the step", () => {
    // A missing duration is a step that ran, not a step that cannot be placed.
    const parsed = parseStep(JSON.stringify({ ordinal: 2, type: "text", payload: {} }));

    expect(parsed).toEqual({ ordinal: 2, iteration: 0, type: "text", payload: {}, duration_ms: null });
  });
});

describe("naming a step", () => {
  test("every type the domain defines has a sentence", () => {
    // The list is `domain.events.StepType`, copied. Four of these are emitted by nothing
    // yet, which is why the copy is easy to let fall behind.
    for (const type of [
      "thinking",
      "text",
      "tool_call",
      "tool_result",
      "retrieval",
      "delegation",
      "delegation_result",
      "error",
    ]) {
      expect(stepLabel(type)).not.toBe(type);
      expect(stepLabel(type)).not.toBe("");
    }
  });

  test("a type this app has never heard of is shown as it arrived", () => {
    expect(stepLabel("handoff")).toBe("handoff");
  });
});

describe("reading a step's body", () => {
  test("a reply is the text the model wrote, not JSON around it", () => {
    expect(stepBody(step(1, { payload: { text: "It was delivered." } }))).toBe("It was delivered.");
  });

  test("anything else is the payload, so a failed call still shows that it failed", () => {
    const body = stepBody(
      step(1, { type: "tool_result", payload: { is_error: true, content: "boom" } }),
    );

    expect(JSON.parse(body)).toEqual({ is_error: true, content: "boom" });
  });

  test("a reply with no text falls back to what did arrive", () => {
    expect(stepBody(step(1, { payload: { note: "no text here" } }))).toContain("no text here");
  });
});

describe("timestamps", () => {
  test("an API timestamp is shown in UTC, and says so", () => {
    expect(utcStamp("2026-08-12T09:30:00+00:00")).toBe("2026-08-12 09:30:00 UTC");
  });

  test("an offset is converted rather than trimmed off", () => {
    expect(utcStamp("2026-08-12T09:30:00-03:00")).toBe("2026-08-12 12:30:00 UTC");
  });

  test("something that is not a date is shown as it arrived", () => {
    expect(utcStamp("whenever")).toBe("whenever");
  });
});

describe("what a run cost, as the footer shows it", () => {
  test("a sub-cent run keeps enough places to be a number rather than a zero", () => {
    // The common case by far, and the one a naive two-decimal format destroys: every run
    // this platform makes costs a fraction of a cent, and "$0.00" reads as free.
    expect(formatCostCents("0.4250")).toBe("$0.0043");
    expect(formatCostCents("0.0005")).toBe("$0.0000");
  });

  test("a run that cost real money is shown to the cent", () => {
    expect(formatCostCents("123.4500")).toBe("$1.23");
    expect(formatCostCents("1000")).toBe("$10.00");
  });

  test("nothing spent is nothing spent", () => {
    expect(formatCostCents("0")).toBe("$0.00");
  });

  test("a value the API could not produce is shown as unknown rather than as zero", () => {
    // `cost_cents` is published as a string because the column is exact, so a non-numeric
    // value means something upstream is wrong — and "$0.00" would report that as free.
    expect(formatCostCents("")).toBe("—");
    expect(formatCostCents("not a number")).toBe("—");
  });
});
