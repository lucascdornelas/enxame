import { describe, expect, test } from "vitest";

import { DEFAULT_THEME, THEMES, isTheme, resolveTheme, themeClass } from "./theme";

describe("resolving a stored choice", () => {
  test("each theme the app ships is honoured", () => {
    for (const theme of THEMES) {
      expect(resolveTheme(theme)).toBe(theme);
    }
  });

  test("no cookie means no choice was made", () => {
    expect(resolveTheme(undefined)).toBe("system");
    expect(resolveTheme(undefined)).toBe(DEFAULT_THEME);
  });

  test("a value this build no longer ships falls back rather than raising", () => {
    // A cookie outlives a release, and nobody set this one by hand — the same argument
    // `resolveLocale` makes about a dropped locale.
    expect(resolveTheme("solarized")).toBe("system");
    expect(resolveTheme("")).toBe("system");
  });
});

describe("what reaches the html element", () => {
  test("a choice is a class", () => {
    expect(themeClass("light")).toBe("light");
    expect(themeClass("dark")).toBe("dark");
  });

  test("system stamps nothing at all", () => {
    // The whole mechanism rests on this: with no class, the `prefers-color-scheme` block in
    // `globals.css` decides, and `:root:not(.light)` is what lets an explicit light choice
    // beat a dark operating system. A class named `system` would select nothing and read as
    // though it did.
    expect(themeClass("system")).toBe("");
  });
});

describe("isTheme", () => {
  test("guards against anything that is not one of the three", () => {
    expect(isTheme("dark")).toBe(true);
    expect(isTheme("Dark")).toBe(false);
    expect(isTheme(undefined)).toBe(false);
    expect(isTheme(null)).toBe(false);
  });
});
