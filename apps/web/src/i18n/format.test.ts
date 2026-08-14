/**
 * What changes between languages beyond the words: the shape of a number.
 *
 * The separators are the whole point of these tests. `US$ 0,0043` and `$0.0043` are the same
 * money, and a Portuguese reader shown the second one reads a thousands separator where a
 * decimal point is — which is the one formatting mistake that changes what a figure *says*
 * rather than how it looks.
 *
 * ` ` appears in every Portuguese expectation because that is what `Intl` puts between
 * `US$` and the figure: a non-breaking space, not the one on the keyboard. Written as an
 * escape rather than pasted so the next reader sees it is deliberate — pasted, it looks like
 * an ordinary space and the first person to retype the line gets a failure they cannot see.
 */

import { describe, expect, test } from "vitest";

import { formatCostCents } from "./format";

describe("what a run cost", () => {
  test("a sub-cent figure keeps four decimal places", () => {
    // The reason the function exists: a run costing four tenths of a cent would be `$0.00`
    // under the ordinary format — which reads as free rather than as small.
    expect(formatCostCents("0.4250", "en-US")).toBe("$0.0043");
  });

  test("Portuguese gets its own separators and currency mark", () => {
    expect(formatCostCents("0.4250", "pt-BR")).toBe("US$ 0,0043");
  });

  test("a figure above a cent gets two places, in both languages", () => {
    expect(formatCostCents("123.4500", "en-US")).toBe("$1.23");
    expect(formatCostCents("123.4500", "pt-BR")).toBe("US$ 1,23");
  });

  test("a figure of a few cents is already past the sub-cent form", () => {
    // The threshold is a *dollar* one: 5.72 cents is $0.0572, which is above $0.01 and so
    // gets the ordinary two places. Pinned because the two units are easy to confuse when
    // reading this function, and the answer changes shape at the boundary.
    expect(formatCostCents("5.72", "en-US")).toBe("$0.06");
  });

  test("zero is a real answer and is shown as one", () => {
    expect(formatCostCents("0", "en-US")).toBe("$0.00");
  });

  test("a missing or unreadable figure is a dash, not a zero", () => {
    // `Number("")` is 0, so emptiness has to be checked on its own or an absent cost reads
    // as a run that was free.
    expect(formatCostCents("", "en-US")).toBe("—");
    expect(formatCostCents("whatever", "pt-BR")).toBe("—");
  });

  test("the currency is the dollar in both, because that is what was billed", () => {
    // Not converted and not relabelled: the providers charge in dollars, and showing an
    // operator reais would be inventing an exchange rate this platform does not have.
    expect(formatCostCents("100", "pt-BR")).toContain("US$");
  });
});
