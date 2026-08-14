/**
 * The language switcher: one button per locale, in the header.
 *
 * A server component with a form, and no client JavaScript at all. A `<select>` that submits
 * on change would need `"use client"`, a router refresh and an event handler to do the same
 * job — and this is two choices, which is fewer than a select is worth.
 *
 * Each language is written in its own name (`English`, `Português`) rather than translated,
 * which is what every language picker does: somebody looking for Portuguese is looking for
 * the word "Português", not for whatever the current language calls it.
 */

import { chooseLocale } from "./actions";
import { type Dictionary, t } from "./dictionaries";
import { LOCALES, type Locale } from "./locale";

const NATIVE_NAMES: Record<Locale, string> = {
  "en-US": "English",
  "pt-BR": "Português",
};

export function LocaleSwitcher({
  locale,
  dictionary,
}: {
  locale: Locale;
  dictionary: Dictionary;
}) {
  return (
    <form action={chooseLocale} className="ml-auto flex items-center gap-2">
      <span className="text-xs text-foreground/40">{t(dictionary, "nav.language")}</span>
      {LOCALES.map((option) => (
        <button
          key={option}
          type="submit"
          name="locale"
          value={option}
          // The active one is disabled rather than hidden: two names with one greyed out
          // says which language is on, which a single button offering the other does not.
          disabled={option === locale}
          className={
            option === locale
              ? "text-xs text-foreground/70"
              : "text-xs text-foreground/50 underline underline-offset-4 hover:text-foreground"
          }
        >
          {NATIVE_NAMES[option]}
        </button>
      ))}
    </form>
  );
}
