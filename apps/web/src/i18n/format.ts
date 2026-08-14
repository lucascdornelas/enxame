/**
 * The parts of a screen that change with the language without being words.
 *
 * **Only money is here, and the omission is deliberate.** The plan for this phase assumed
 * timestamps needed locale formatting too, and reading the code disproved it:
 * `lib/runs.ts:utcStamp` renders a fixed-width UTC stamp on purpose, because these pages are
 * server-rendered and a "local" time there is the *container's* local time presented as the
 * operator's. Reshaping it per locale would trade an unambiguous timestamp for an ambiguous
 * one and fix nothing — `2026-08-12 09:30:00 UTC` reads the same in both languages. The day
 * a client component can show the reader's own zone, that is where the question returns.
 *
 * **The locale is a parameter, never read from the environment.** `Intl` with no locale
 * argument resolves the *process's*, which on the server is the container's and in the
 * browser is the reader's — the same value formatted two ways across a hydration boundary.
 * Passing it in is what makes the two sides agree by construction.
 */

import type { Locale } from "./locale";

/**
 * What a run cost, as a person reads it in their own language.
 *
 * The API publishes `cost_cents` as a decimal *string* — the column is `NUMERIC(12,4)` and
 * the arithmetic behind it is exact, so serialising through a JSON number would round a
 * figure that is exact on both sides of the wire. Nothing here does arithmetic on it beyond
 * the one division into dollars.
 *
 * Dollars, in both languages, because dollars are what the provider billed. Showing a
 * Brazilian operator reais would mean inventing an exchange rate this platform does not have
 * and cannot get right; `US$` is `pt-BR`'s own way of writing the currency it is.
 */
export function formatCostCents(cents: string, locale: Locale): string {
  const value = Number(cents);
  // Covers the empty string, a non-numeric value, and infinity. `Number("")` is 0, so the
  // emptiness has to be checked separately or a missing figure reads as nothing spent.
  if (cents.trim() === "" || !Number.isFinite(value)) return "—";

  const dollars = value / 100;
  // Four places below a cent, two above. Every run costs a fraction of a cent, and the
  // ordinary two-decimal format shows all of them as zero — which reads as free rather than
  // as small, and is exactly the number an operator opened the page to see. Zero itself is a
  // real answer (nothing billed yet) and keeps the ordinary shape.
  const places = dollars !== 0 && Math.abs(dollars) < 0.01 ? 4 : 2;

  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: places,
    maximumFractionDigits: places,
  }).format(dollars);
}

/**
 * A size a person can compare at a glance.
 *
 * Through `Intl` rather than `toFixed` because the decimal separator is not shared: `2.0 KB`
 * is `2,0 KB` in Portuguese, and a reader of that language parses the point as a thousands
 * separator — so the untranslated form does not merely look foreign, it reads as a different
 * number. The units stay as they are; `B`, `KB` and `MB` are not translated in either.
 */
export function formatBytes(bytes: number, locale: Locale): string {
  const decimal = (value: number) =>
    new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(
      value,
    );

  if (bytes < 1024) return `${new Intl.NumberFormat(locale).format(bytes)} B`;
  if (bytes < 1024 * 1024) return `${decimal(bytes / 1024)} KB`;
  return `${decimal(bytes / (1024 * 1024))} MB`;
}

/**
 * A similarity as a percentage.
 *
 * The scale is cosine similarity with a floor at 0.3, so two decimal places of a fraction is
 * the same information with more punctuation in it. `style: "percent"` also puts the sign
 * where each language puts it — which is not the same place.
 */
export function formatScore(score: number, locale: Locale): string {
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(
    score,
  );
}
