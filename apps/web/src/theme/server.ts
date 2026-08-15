/**
 * The request's theme, for server components.
 *
 * Split from `theme.ts` for the reason `i18n/server.ts` is split from `locale.ts`:
 * `next/headers` only resolves inside a request, so a module that imports it cannot be called
 * from a test. What decides the theme is next door, as a pure function over one string; what
 * is left here is reading that string off the request.
 */

import { cookies } from "next/headers";

import { THEME_COOKIE, type Theme, resolveTheme } from "./theme";

/** The theme this request is answered in: the stored choice, or `system`. */
export async function currentTheme(): Promise<Theme> {
  return resolveTheme((await cookies()).get(THEME_COOKIE)?.value);
}
