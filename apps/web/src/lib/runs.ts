/**
 * What the run screens do that is not markup: place a step, name it, and read its body.
 *
 * It lives here rather than in the timeline component for the reason `forms.ts` gives — the
 * test runner is configured for plain modules under `src`, so logic reachable without a
 * renderer is logic that gets tested — and for one this module has of its own. Merging a
 * live stream into a stored history is the only part of this app that has to be *correct*
 * rather than merely right-looking, because the stream it merges is allowed to repeat
 * itself and to arrive out of order (`api.routes.runs`, module docstring). Asserting that
 * through a rendered `<ol>` would be asserting it through the least reliable available
 * lens.
 */

import type { RunStep } from "./api";

/**
 * Every `StepType` the domain defines (`domain.events.StepType`), not only the three the
 * runtime emits today.
 *
 * The runtime translates a LangGraph message into `text`, `tool_call` and `tool_result` and
 * nothing else so far; `retrieval`, `delegation`, `delegation_result` and `thinking` are
 * named by the domain and reach the timeline the day something emits them. A step type
 * missing from this map is not a defect — `stepLabel` shows the raw name — but it is an
 * operator reading `delegation_result` where the rest of the screen is in sentences, and
 * the map is where that is cheapest to prevent.
 */
export const STEP_LABEL: Record<string, string> = {
  thinking: "runs.stepThinking",
  text: "runs.stepText",
  tool_call: "runs.stepToolCall",
  tool_result: "runs.stepToolResult",
  retrieval: "runs.stepRetrieval",
  delegation: "runs.stepDelegation",
  delegation_result: "runs.stepDelegationResult",
  error: "runs.stepError",
  // Written *about* a run rather than by it: what a trigger fired it with, a placeholder
  // that resolved to nothing, a chain that stopped at the depth limit. Not labelled as an
  // error, because none of them failed.
  note: "runs.stepNote",
};

/**
 * The dictionary key for a step type, or `null` when there is none.
 *
 * `null` rather than a fallback key, and that is the point: this map is a copy of an enum
 * that lives in another repository in another language, so it can fall behind, and a step
 * whose type is not in it must still be legible. The caller shows the raw `delegation_result`
 * — worse than "Delegation result" and far better than a blank, which is what a lookup on a
 * missing key would render as.
 */
export function stepLabel(type: string): string | null {
  return STEP_LABEL[type] ?? null;
}

/**
 * The step's body as it should be read: the model's own words, or the payload as it stands.
 *
 * Keyed on the payload rather than on the type. A `text` step carries `{text}` and a
 * `thinking` step will too, while everything else is a small object whose keys are half the
 * information — `tool_result` carries `is_error` beside its `content`, and hiding that
 * behind the content alone is how a failed call reads as a successful one. The type is not
 * consulted at all, so a `text` step that arrived without its text falls back to showing
 * what it did arrive with instead of rendering an empty box.
 */
export function stepBody(step: RunStep): string {
  const text = step.payload.text;
  if (typeof text === "string") return text;
  return JSON.stringify(step.payload, null, 2);
}

/**
 * A step frame's `data`, or `null` for anything that is not one.
 *
 * Written because `JSON.parse` inside an `EventSource` listener throws into the browser's
 * event loop: nothing on the page catches it, nothing on the page says anything, and the
 * timeline simply stops gaining that step. The ordinal is checked rather than assumed
 * because it is load-bearing three times over — it is React's key, the deduplication key,
 * and the sort key — and a step that arrives without one would take an arbitrary position
 * in the list and collide with every other such step.
 */
export function parseStep(data: string): RunStep | null {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    return null;
  }
  if (value === null || typeof value !== "object") return null;

  const step = value as Partial<RunStep>;
  if (typeof step.ordinal !== "number" || !Number.isFinite(step.ordinal)) return null;
  if (typeof step.type !== "string") return null;
  if (step.payload === null || typeof step.payload !== "object") return null;

  return {
    // Not checked the way the ordinal is, and the asymmetry is deliberate: a step with no
    // ordinal cannot be placed at all, while a step with no key merely cannot be a parent.
    // Dropping it would lose a step over a field it does not need to be legible.
    id: typeof step.id === "string" ? step.id : "",
    parent_step_id: typeof step.parent_step_id === "string" ? step.parent_step_id : null,
    ordinal: step.ordinal,
    iteration: typeof step.iteration === "number" ? step.iteration : 0,
    type: step.type,
    payload: step.payload,
    duration_ms: typeof step.duration_ms === "number" ? step.duration_ms : null,
  };
}

/**
 * The history with one more step in it, in ordinal order, or the history unchanged.
 *
 * Not an append, and the difference is the backend's. The stream delivers a step published
 * past a gap the bus left immediately and hands over the missing one at the end, so a
 * timeline that appended would show step 7 above step 5 for ever — and the same ordering is
 * what a reconnection produces, since the resumed stream replays from the last id the
 * browser held rather than from where the list happens to end.
 *
 * Returning `steps` itself for a duplicate is deliberate: the stream repeats a step by
 * design, and a new array on every repeat is a re-render of the whole list for a change
 * that is not one.
 *
 * The list is assumed sorted, which it is by induction: the API returns a run's steps in
 * ordinal order, and this is the only thing that adds to them.
 */
export function mergeStep(steps: RunStep[], arriving: RunStep): RunStep[] {
  const at = steps.findIndex((step) => step.ordinal >= arriving.ordinal);
  if (at === -1) return [...steps, arriving];
  if (steps[at].ordinal === arriving.ordinal) return steps;
  return [...steps.slice(0, at), arriving, ...steps.slice(at)];
}

/** One step of a run, with whatever a delegation ran underneath it. */
export type StepNode = { step: RunStep; children: RunStep[] };

/**
 * A flat history as the tree it describes: the run's own steps, each carrying the steps a
 * delegation took under it.
 *
 * One level deep and no more, which is not a simplification but the rule: `MAX_DELEGATION_DEPTH`
 * is 1, refused at registration and asserted again when the graph is built. A recursive shape
 * here would be a structure this system cannot produce, and the first reader to see it would
 * reasonably assume it could.
 *
 * **Nothing is ever dropped.** A step whose parent is not in the list — because the stream
 * delivered it first, or because the parent is a step this build filtered out — is shown at the
 * top level rather than held back for a parent that may never arrive. A timeline missing a step
 * is worse than a timeline showing one at the wrong indent, because only one of the two is
 * visible to the person reading it.
 *
 * Two passes, so arrival order does not decide the shape: the first collects the run's own
 * steps, the second places everything else. The top level is re-sorted at the end because an
 * orphan found in the second pass belongs where its ordinal says, not after everything.
 */
export function nestSteps(steps: RunStep[]): StepNode[] {
  const nodes = new Map<string, StepNode>();
  const top: StepNode[] = [];

  for (const step of steps) {
    if (step.parent_step_id !== null) continue;
    const node: StepNode = { step, children: [] };
    top.push(node);
    // An empty key is what a frame published before the executor stamped one looks like. It
    // is a legible step and it is nobody's parent, so it goes in the list and not in the map,
    // where a second one would silently take its place.
    if (step.id !== "") nodes.set(step.id, node);
  }

  for (const step of steps) {
    if (step.parent_step_id === null) continue;
    const parent = nodes.get(step.parent_step_id);
    if (parent) parent.children.push(step);
    else top.push({ step, children: [] });
  }

  return top.sort((a, b) => a.step.ordinal - b.step.ordinal);
}

/**
 * An API timestamp as a fixed-width UTC stamp.
 *
 * UTC rather than the reader's zone because this text is rendered on the server and is not
 * re-rendered in the browser: a local time here would be the *container's* local time,
 * presented as the operator's. Phase 2 can do better with a client component; showing the
 * zone is what keeps this one from being quietly wrong.
 */
export function utcStamp(iso: string): string {
  const at = new Date(iso);
  // An unparseable date would otherwise render as the words "Invalid Date" where a time
  // should be. The string the API sent is at least the truth about what arrived.
  if (Number.isNaN(at.getTime())) return iso;
  return `${at.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

/**
 * The outcomes a month's runs can have, in the order a strip of them is read.
 *
 * Terminal states first and in descending order of "worth looking at", then the two live ones
 * last. It is not the enum's order and it is not alphabetical: a bar is read left to right, and
 * the failures are what the operator opened the screen for.
 */
export const RUN_OUTCOMES = [
  "succeeded",
  "failed",
  "exhausted",
  "cancelled",
  "running",
  "pending",
] as const;

export type RunOutcome = (typeof RUN_OUTCOMES)[number];

/** One band of a run strip: an outcome, how many runs had it, and how wide that is. */
export type RunBand = { outcome: RunOutcome; count: number; share: number };

/**
 * A month's runs as proportional bands, for the strip on the dashboard.
 *
 * Here rather than in the component because it is arithmetic with two edge cases that are
 * worth pinning: a month with no runs at all, and a status the API grew that this build has
 * no band for. The component that draws it should be a list of divs and nothing else.
 *
 * **Zero-count outcomes are dropped**, not drawn at zero width. A band of width 0 is invisible
 * but still in the DOM, where it collects the border every sibling has and shows up as a
 * hairline of the wrong colour.
 *
 * **An unknown status is counted but not drawn**, which is a deliberate asymmetry: the total
 * has to stay the truth about how many runs there were, and inventing a colour for a status
 * this build has never heard of would put a confident band on a screen over a guess.
 */
export function runBands(runs: Record<string, number>): { bands: RunBand[]; total: number } {
  const total = Object.values(runs).reduce((sum, count) => sum + (count || 0), 0);
  if (total === 0) return { bands: [], total: 0 };

  const bands = RUN_OUTCOMES.map((outcome) => ({
    outcome,
    count: runs[outcome] ?? 0,
    share: (runs[outcome] ?? 0) / total,
  })).filter((band) => band.count > 0);

  return { bands, total };
}

/**
 * How an outcome should read, in one place because three components ask.
 *
 * `ok` is the ordinary case and deliberately not a colour: a screen where success is green
 * teaches an operator to stop seeing green, and then the one red thing has to compete with it.
 * `bad` is the palette's `destructive`, `warn` is the amber this interface has used for "worth
 * a look, not broken" since Phase 4, and `quiet` is for the states that are not outcomes yet.
 *
 * A status this build has never heard of answers `quiet` rather than raising: a run carrying a
 * word from a newer API should render as a run, in the colour that claims least.
 */
export type OutcomeTone = "ok" | "bad" | "warn" | "quiet";

const TONES: Record<RunOutcome, OutcomeTone> = {
  succeeded: "ok",
  failed: "bad",
  exhausted: "warn",
  cancelled: "quiet",
  running: "quiet",
  pending: "quiet",
};

export function outcomeTone(status: string): OutcomeTone {
  return TONES[status as RunOutcome] ?? "quiet";
}

/** The dictionary key naming an outcome, plural, as a legend reads it. */
export function outcomeLabelKey(outcome: RunOutcome): string {
  return `outcome.${outcome}`;
}
