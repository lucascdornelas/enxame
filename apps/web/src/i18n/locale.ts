/**
 * Which language a request is answered in, and how that is decided.
 *
 * The choice lives in a cookie rather than in the URL. The canonical Next answer is a
 * `[lang]` segment above the root layout, and it was rejected for this app: it moves every
 * page file, rewrites every `href`, and buys a shareable per-language URL that nobody here
 * needs — an operator opens their own instance and reads it in their own language.
 *
 * What that costs, stated once so it is not rediscovered: without a segment in the path, no
 * page can be statically rendered per locale. Every screen in this app is already
 * `force-dynamic` because it reads a live API, so the cost today is zero. It is the sentence
 * to re-read on the day somebody wants a cached page.
 *
 * This module is deliberately free of `next/headers` and of React. It is pure functions over
 * two strings, which is what makes the whole decision testable without a request.
 */

export const LOCALES = ["en-US", "pt-BR"] as const;

export type Locale = (typeof LOCALES)[number];

/**
 * What an operator gets before they have chosen, and when nothing can be inferred.
 *
 * English rather than Portuguese although the author writes Portuguese: this is the language
 * the source, the API's sentences and the logs are already in, so it is the one where an
 * untranslated string is least surprising.
 */
export const DEFAULT_LOCALE: Locale = "en-US";

/** The cookie the switcher writes. The name Next itself uses, so nothing else claims it. */
export const LOCALE_COOKIE = "NEXT_LOCALE";

export function isLocale(value: string | undefined | null): value is Locale {
  return LOCALES.includes(value as Locale);
}

/** One `Accept-Language` entry: the tag, and how much the browser wants it. */
type Preference = { tag: string; quality: number };

/**
 * Parse `Accept-Language` into preferences, best first.
 *
 * Sorting by `q` rather than trusting the header's order is not pedantry: a browser
 * configured with Portuguese second writes `pt;q=0.4,en-US;q=0.9`, and reading positionally
 * would hand that user Portuguese against their stated preference.
 */
function preferences(header: string): Preference[] {
  return header
    .split(",")
    .map((part) => {
      const [tag, ...parameters] = part.trim().split(";");
      const quality = parameters
        .map((parameter) => parameter.trim())
        .find((parameter) => parameter.startsWith("q="));
      const parsed = quality ? Number.parseFloat(quality.slice(2)) : 1;
      return { tag: tag.trim(), quality: Number.isFinite(parsed) ? parsed : 0 };
    })
    .filter((preference) => preference.tag !== "" && preference.quality > 0)
    .sort((a, b) => b.quality - a.quality);
}

/** The language half of a tag: `pt-PT` and `pt` both answer `pt`. */
function language(tag: string): string {
  return tag.split("-")[0]!.toLowerCase();
}

/**
 * The locale to answer in: the operator's stored choice, then the browser's, then English.
 *
 * A stored choice this build no longer ships is ignored rather than refused. A cookie
 * outlives a release, and an operator whose locale was dropped should quietly get their next
 * best language instead of an error naming a cookie they never set by hand.
 */
export function resolveLocale(cookie: string | undefined, acceptLanguage: string | null): Locale {
  if (isLocale(cookie)) return cookie;
  if (!acceptLanguage) return DEFAULT_LOCALE;

  for (const preference of preferences(acceptLanguage)) {
    const exact = LOCALES.find((locale) => locale.toLowerCase() === preference.tag.toLowerCase());
    if (exact) return exact;
    // By language, so `pt-PT` reaches `pt-BR`. Region is the half to give up on: the
    // alternative is answering a Portuguese speaker in English over a subtag.
    const byLanguage = LOCALES.find((locale) => language(locale) === language(preference.tag));
    if (byLanguage) return byLanguage;
  }
  return DEFAULT_LOCALE;
}
