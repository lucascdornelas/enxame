/**
 * Loading a dictionary and looking a message up in it.
 *
 * **Flat keys, dotted by hand.** `"agents.title"` is one entry in one object, not a nested
 * tree. A tree needs a path walker to read and a recursive comparison to check for parity,
 * and it buys grouping that a naming convention already gives. Flat also makes the key type
 * below possible, which is the part that actually catches mistakes.
 *
 * **The key type is the real check.** `MessageKey` is derived from the English file, and
 * `pt-BR.json` is typed as a full record of those keys — so a translation that forgets one
 * fails `tsc`, before any test runs. The parity test in `dictionaries.test.ts` covers the
 * other direction (a key that exists only in Portuguese) and survives anyone loosening the
 * type later.
 *
 * **No `import 'server-only'`.** Both halves of the app read messages: server components
 * call `getDictionary`, client components receive the loaded dictionary through the provider
 * in `context.tsx`. Every string in both files is destined for the screen anyway, so there is
 * nothing here to keep off the client bundle.
 */

import enUS from "./en-US.json";
import ptBR from "./pt-BR.json";
import type { Locale } from "./locale";

/** Every message this interface can show, named by the English file. */
export type MessageKey = keyof typeof enUS;

export type Dictionary = Record<MessageKey, string>;

/**
 * The loaded dictionaries.
 *
 * Imported statically rather than through `import()` per locale. The dynamic form is what
 * the Next guide shows and it pays off for dozens of languages and large files; two files of
 * a few kilobytes make it a code split that costs a promise and saves nothing measurable.
 * `getDictionary` stays `async` regardless, so switching back is a change to this object
 * alone.
 */
const DICTIONARIES: Record<Locale, Dictionary> = {
  "en-US": enUS,
  "pt-BR": ptBR,
};

export async function getDictionary(locale: Locale): Promise<Dictionary> {
  return DICTIONARIES[locale];
}

/**
 * A message, with `{placeholders}` filled in from `values`.
 *
 * Two fallbacks, both deliberately visible. An unknown key renders as the key, and a
 * placeholder nobody supplied stays in its braces — because the alternative to both is a
 * screen that looks finished and says less than it should. A blank label is a layout
 * decision as far as anyone reading it can tell; `agents.title` on screen is a bug report
 * writing itself.
 */
export function t(
  dictionary: Dictionary,
  key: MessageKey,
  values?: Record<string, string | number>,
): string {
  const message = dictionary[key] ?? key;
  if (!values) return message;
  return message.replace(/\{([a-z_]+)\}/g, (placeholder, name: string) => {
    const value = values[name];
    return value === undefined ? placeholder : String(value);
  });
}
