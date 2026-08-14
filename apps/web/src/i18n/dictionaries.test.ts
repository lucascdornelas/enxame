/**
 * The two dictionaries, and the rules that keep them from drifting apart.
 *
 * The parity test is the one that earns its place. A missing key is invisible in the way
 * that matters: the screen renders, nothing throws, and the operator reading Portuguese
 * finds one English sentence among thirty — or, worse, the raw key. Nobody files that as a
 * bug, and nobody notices it in review either, because the diff that caused it only touched
 * one of the two files.
 */

import { describe, expect, test } from "vitest";

import enUS from "./en-US.json";
import ptBR from "./pt-BR.json";
import { DEFAULT_LOCALE, LOCALES, isLocale, resolveLocale } from "./locale";
import { getDictionary, t } from "./dictionaries";

describe("the dictionaries", () => {
  test("both hold exactly the same keys", () => {
    expect(Object.keys(ptBR).sort()).toEqual(Object.keys(enUS).sort());
  });

  test("no entry is blank", () => {
    // An empty string is worse than a missing key: `t` falls back on a missing one and shows
    // the identifier, which is at least visible. An empty one renders as nothing at all.
    for (const [locale, dictionary] of [
      ["en-US", enUS],
      ["pt-BR", ptBR],
    ] as const) {
      for (const [key, value] of Object.entries(dictionary)) {
        expect(value.trim(), `${locale}.${key}`).not.toBe("");
      }
    }
  });

  test("a placeholder in one language appears in the other", () => {
    // `{count}` dropped from a translation is a sentence that silently loses its number.
    const placeholders = (text: string) => (text.match(/\{[a-z_]+\}/g) ?? []).sort();
    for (const [key, english] of Object.entries(enUS)) {
      const translated = (ptBR as Record<string, string>)[key];
      expect(placeholders(translated), key).toEqual(placeholders(english));
    }
  });
});

describe("looking a message up", () => {
  test("a known key is the translated sentence", () => {
    expect(t(ptBR, "nav.agents")).toBe("Agentes");
    expect(t(enUS, "nav.agents")).toBe("Agents");
  });

  test("an unknown key renders as itself rather than as nothing", () => {
    // The fallback is deliberately ugly. A blank space where a label belongs is a layout
    // that looks intentional; the identifier on screen is a bug report writing itself.
    expect(t(enUS, "nav.nonexistent" as never)).toBe("nav.nonexistent");
  });

  test("a placeholder is replaced by what the caller passed", () => {
    expect(t(enUS, "error.serverRefusal", { status: 409, detail: "nope" })).toBe(
      "Rejected by the server (HTTP 409): nope",
    );
  });

  test("a placeholder nobody passed is left visible", () => {
    // Left as `{detail}` rather than blanked, for the reason the unknown key is: a sentence
    // missing its second half reads as finished, and this one does not.
    expect(t(enUS, "error.serverRefusal", { status: 409 })).toBe(
      "Rejected by the server (HTTP 409): {detail}",
    );
  });
});

describe("choosing the locale", () => {
  test("the cookie decides when it names a locale we have", () => {
    expect(resolveLocale("pt-BR", "en-US,en;q=0.9")).toBe("pt-BR");
  });

  test("a cookie naming something else falls through to the browser's preference", () => {
    // Not an error: a cookie survives a release that drops a locale, and an operator whose
    // stored choice no longer exists should get their next best language, not a 500.
    expect(resolveLocale("fr-CA", "pt-BR,pt;q=0.9")).toBe("pt-BR");
  });

  test("the browser's preference is read by language, not only by exact tag", () => {
    // `pt-PT` is not a locale this app has, and answering English to a Portuguese speaker
    // over a region subtag would be the wrong half of the tag to insist on.
    expect(resolveLocale(undefined, "pt-PT,pt;q=0.9,en;q=0.8")).toBe("pt-BR");
  });

  test("quality values are respected rather than the order of the header", () => {
    expect(resolveLocale(undefined, "pt;q=0.4,en-US;q=0.9")).toBe("en-US");
  });

  test("no cookie and no header is the default", () => {
    expect(resolveLocale(undefined, null)).toBe(DEFAULT_LOCALE);
  });

  test("a header naming nothing we have is the default", () => {
    expect(resolveLocale(undefined, "ja,ko;q=0.9")).toBe(DEFAULT_LOCALE);
  });

  test("only the locales the app ships are locales", () => {
    expect(LOCALES.every(isLocale)).toBe(true);
    expect(isLocale("pt")).toBe(false);
    expect(isLocale("")).toBe(false);
  });
});

describe("loading a dictionary", () => {
  test("each locale loads its own", async () => {
    expect((await getDictionary("pt-BR"))["nav.agents"]).toBe("Agentes");
    expect((await getDictionary("en-US"))["nav.agents"]).toBe("Agents");
  });
});
