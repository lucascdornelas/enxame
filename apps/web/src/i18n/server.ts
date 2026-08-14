/**
 * The request's locale and dictionary, for server components.
 *
 * Split from `locale.ts` on purpose: `next/headers` only resolves inside a request, so a
 * module that imports it cannot be called from a test or from a client component. Everything
 * that decides *which* locale is next door, as pure functions over two strings; what is left
 * here is reading those two strings off the request.
 *
 * No `import 'server-only'`, for the plain reason that the package is not a dependency here
 * and adding one to state something the compiler already enforces is not worth the line:
 * `next/headers` itself fails the build when a client component reaches for it.
 */

import { cookies, headers } from "next/headers";

import { type Dictionary, getDictionary } from "./dictionaries";
import { LOCALE_COOKIE, type Locale, resolveLocale } from "./locale";

/** The locale this request is answered in: the stored choice, then the browser's, then English. */
export async function currentLocale(): Promise<Locale> {
  const [cookieStore, headerList] = await Promise.all([cookies(), headers()]);
  return resolveLocale(
    cookieStore.get(LOCALE_COOKIE)?.value,
    headerList.get("accept-language"),
  );
}

/**
 * The locale and its dictionary, which is what a screen actually needs.
 *
 * Both together because every caller wants both: the dictionary to write words with, and the
 * locale to format dates and numbers with. Returning only the dictionary would have each
 * page resolve the locale a second time to reach `Intl`, and the two answers could differ if
 * anyone ever cached one of them.
 */
export async function messages(): Promise<{ locale: Locale; dictionary: Dictionary }> {
  const locale = await currentLocale();
  return { locale, dictionary: await getDictionary(locale) };
}
