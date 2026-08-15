/**
 * Which palette a request is answered in, and how that is decided.
 *
 * The same shape as `i18n/locale.ts`, deliberately: a cookie, a pure resolver, and a server
 * component that writes the cookie through a Server Function. Two preferences that behave the
 * same way should be built the same way, and the alternative here — `next-themes` — is a
 * dependency to solve a problem this app already solved once for language.
 *
 * **Three states, two classes.** `light` and `dark` are choices somebody made and each stamps
 * a class on `<html>`; `system` records that no choice was made and stamps nothing, leaving
 * the `prefers-color-scheme` block in `globals.css` to answer. That is why the light choice
 * needs a class of its own: without one, "light" and "system" would be identical markup, and
 * an operator who picked light on a machine set to dark would get dark.
 *
 * **The class comes from the server, so there is no flash.** For `light` and `dark` that is
 * exact. For `system` there is nothing to flash *to*: the media query is evaluated by the
 * browser before the first paint, with no JavaScript in the path.
 *
 * Free of `next/headers` and of React, like `locale.ts`, which is what makes the whole
 * decision testable without a request.
 */

export const THEMES = ["system", "light", "dark"] as const;

export type Theme = (typeof THEMES)[number];

/**
 * What an operator gets before they have chosen.
 *
 * `system` rather than a palette, because it is what the interface did for four phases: the
 * only dark styling this app ever had was a `prefers-color-scheme` block, and defaulting to
 * either fixed palette would change the appearance of every existing instance on upgrade.
 */
export const DEFAULT_THEME: Theme = "system";

/** The cookie the switcher writes. Named like `NEXT_LOCALE`, which Next itself established. */
export const THEME_COOKIE = "NEXT_THEME";

export function isTheme(value: string | undefined | null): value is Theme {
  return THEMES.includes(value as Theme);
}

/**
 * The theme to answer in: the operator's stored choice, or none.
 *
 * A stored value this build no longer ships is ignored rather than refused, for the reason
 * `resolveLocale` gives: a cookie outlives a release, and nobody set this one by hand.
 */
export function resolveTheme(cookie: string | undefined): Theme {
  return isTheme(cookie) ? cookie : DEFAULT_THEME;
}

/**
 * The class to put on `<html>`, which is empty for `system`.
 *
 * Empty rather than `"system"`: a class nothing in the stylesheet selects would be markup that
 * looks meaningful and is not, and the next person to read `globals.css` would go looking for
 * a `.system` rule that was never written.
 */
export function themeClass(theme: Theme): string {
  return theme === "system" ? "" : theme;
}
