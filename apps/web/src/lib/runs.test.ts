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
import {
  mergeStep,
  nestSteps,
  outcomeTone,
  parseStep,
  runBands,
  stepBody,
  stepLabel,
  utcStamp,
} from "./runs";

function step(ordinal: number, overrides: Partial<RunStep> = {}): RunStep {
  return {
    // Derived from the ordinal so a test can name a parent without carrying a table of keys.
    // The real ones are UUIDs the database assigned; nothing here parses them.
    id: `step-${ordinal}`,
    parent_step_id: null,
    ordinal,
    iteration: 1,
    type: "text",
    payload: { text: `step ${ordinal}` },
    duration_ms: 12,
    ...overrides,
  };
}

/** A step of a subagent's, written under the delegation at `parent`. */
function nested(ordinal: number, parent: number, overrides: Partial<RunStep> = {}): RunStep {
  return step(ordinal, { parent_step_id: `step-${parent}`, ...overrides });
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
    // A missing duration is a step that ran, not a step that cannot be placed — and a missing
    // key is a step that is nobody's parent, which is what almost every step is.
    const parsed = parseStep(JSON.stringify({ ordinal: 2, type: "text", payload: {} }));

    expect(parsed).toEqual({
      id: "",
      parent_step_id: null,
      ordinal: 2,
      iteration: 0,
      type: "text",
      payload: {},
      duration_ms: null,
    });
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
      // A key, not a sentence: the wording moved to the dictionaries, and what this file
      // still owns is that every type the domain defines has one.
      expect(stepLabel(type)).toMatch(/^runs\.step/);
    }
  });

  test("a type this app has never heard of has no key, so the caller can show it raw", () => {
    // `null` rather than a fallback key: a lookup on a key no dictionary has would render a
    // blank where the step type belongs, and `handoff` on screen is the useful answer.
    expect(stepLabel("handoff")).toBeNull();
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

  test("a retrieval step payload preserves query and hits with source_run_id", () => {
    const retrieval = step(1, {
      type: "retrieval",
      payload: {
        query: "how to configure custom domain",
        hits: [
          {
            document: "Domain Guide.md",
            score: 0.94,
            excerpt: "Set CNAME record in DNS.",
            source_run_id: "0192f0c0-1234-7000-8000-000000000001",
          },
        ],
      },
    });

    const parsed = parseStep(JSON.stringify(retrieval));
    expect(parsed).not.toBeNull();
    const payload = parsed?.payload as { hits: Array<{ source_run_id: string }> };
    expect(payload.hits[0].source_run_id).toBe("0192f0c0-1234-7000-8000-000000000001");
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

describe("runBands", () => {
  test("a month's outcomes become proportional bands", () => {
    const { bands, total } = runBands({ succeeded: 3, failed: 1 });

    expect(total).toBe(4);
    expect(bands).toEqual([
      { outcome: "succeeded", count: 3, share: 0.75 },
      { outcome: "failed", count: 1, share: 0.25 },
    ]);
  });

  test("outcomes are ordered by what is worth looking at, not by the enum", () => {
    const { bands } = runBands({ pending: 1, cancelled: 1, failed: 1, succeeded: 1 });

    expect(bands.map((band) => band.outcome)).toEqual([
      "succeeded",
      "failed",
      "cancelled",
      "pending",
    ]);
  });

  test("an outcome with no runs is dropped rather than drawn at zero width", () => {
    // A zero-width band is invisible and still in the DOM, where it takes the border every
    // sibling has and renders as a hairline of the wrong colour.
    const { bands } = runBands({ succeeded: 2, failed: 0, exhausted: 0 });

    expect(bands.map((band) => band.outcome)).toEqual(["succeeded"]);
  });

  test("a month with no runs has nothing to draw", () => {
    expect(runBands({})).toEqual({ bands: [], total: 0 });
    expect(runBands({ succeeded: 0 })).toEqual({ bands: [], total: 0 });
  });

  test("a status this build has no band for is counted but not drawn", () => {
    // The total has to stay the truth about how many runs there were. Inventing a colour for
    // a status nothing here has heard of would put a confident band over a guess.
    const { bands, total } = runBands({ succeeded: 1, teleported: 3 });

    expect(total).toBe(4);
    expect(bands).toEqual([{ outcome: "succeeded", count: 1, share: 0.25 }]);
  });
});

describe("outcomeTone", () => {
  test("each outcome has the tone the interface reads it in", () => {
    expect(outcomeTone("succeeded")).toBe("ok");
    expect(outcomeTone("failed")).toBe("bad");
    expect(outcomeTone("exhausted")).toBe("warn");
    expect(outcomeTone("cancelled")).toBe("quiet");
  });

  test("a status from a newer API renders as the quietest one", () => {
    // A run carrying a word this build has never heard of is still a run. Raising here would
    // take out the screen; claiming a colour would state something nobody checked.
    expect(outcomeTone("teleported")).toBe("quiet");
  });
});


describe("nesting a delegation's steps under it", () => {
  test("a run with no delegation is the same list, one level deep", () => {
    const tree = nestSteps([step(1), step(2), step(3)]);

    expect(ordinals(tree.map((node) => node.step))).toEqual([1, 2, 3]);
    expect(tree.every((node) => node.children.length === 0)).toBe(true);
  });

  test("a subagent's steps hang from the delegation and leave the top level", () => {
    const tree = nestSteps([step(1), nested(2, 1), nested(3, 1), step(4)]);

    expect(ordinals(tree.map((node) => node.step))).toEqual([1, 4]);
    expect(ordinals(tree[0].children)).toEqual([2, 3]);
  });

  test("two delegations at once keep their own steps", () => {
    // What `ToolNode` produces from one reply asking for both: the ordinals interleave, so
    // position says nothing about which block a step belongs to.
    const tree = nestSteps([
      step(1),
      step(2),
      nested(3, 1),
      nested(4, 2),
      nested(5, 1),
    ]);

    expect(ordinals(tree[0].children)).toEqual([3, 5]);
    expect(ordinals(tree[1].children)).toEqual([4]);
  });

  test("a step whose parent has not arrived is shown rather than held back", () => {
    // The stream is allowed to deliver out of order, and a step nobody can see is worse than
    // a step at the wrong indent: only one of the two is visible to whoever is reading.
    const tree = nestSteps([step(1), nested(3, 2)]);

    expect(ordinals(tree.map((node) => node.step))).toEqual([1, 3]);
  });

  test("an orphan lands where its ordinal says, not after everything", () => {
    const tree = nestSteps([nested(1, 99), step(2), step(3)]);

    expect(ordinals(tree.map((node) => node.step))).toEqual([1, 2, 3]);
  });

  test("a step with no key of its own is still a step, and is nobody's parent", () => {
    // What a frame published before the executor stamped a key looks like. Two of them must
    // not collapse into one, which is what indexing the empty string would do.
    const tree = nestSteps([step(1, { id: "" }), step(2, { id: "" }), nested(3, 1)]);

    expect(ordinals(tree.map((node) => node.step))).toEqual([1, 2, 3]);
  });

  test("the history it is given is left alone", () => {
    // React state, and the caller holds it. Sorting or splicing the array in place would
    // reorder a list something else is rendering from.
    const history = [step(1), nested(2, 1)];

    nestSteps(history);

    expect(ordinals(history)).toEqual([1, 2]);
  });
});
