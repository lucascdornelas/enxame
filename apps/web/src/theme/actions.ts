"use server";

/**
 * Storing the operator's choice of palette.
 *
 * A Server Function for the reason `i18n/actions.ts` gives: a cookie cannot be set while a
 * Server Component renders, so writing one is only possible from here or from a route handler
 * — and this way there is no URL to invent, no fetch to write, and the form works with
 * JavaScript disabled.
 */

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import { THEME_COOKIE, isTheme } from "./theme";

/** A year, like the locale's. Nobody re-picks their palette every week. */
const ONE_YEAR_IN_SECONDS = 60 * 60 * 24 * 365;

export async function chooseTheme(formData: FormData): Promise<void> {
  const chosen = formData.get("theme");
  // Ignored rather than refused, like `chooseLocale`: this is a button in a header, and a
  // value that is not a theme means the form was tampered with or the app dropped a theme it
  // used to ship. Neither is worth an error page over an appearance preference.
  if (typeof chosen !== "string" || !isTheme(chosen)) return;

  (await cookies()).set(THEME_COOKIE, chosen, {
    path: "/",
    maxAge: ONE_YEAR_IN_SECONDS,
    sameSite: "lax",
    // Read on the server and nowhere else — the class is stamped in the layout — so the
    // browser has no reason to be able to see it.
    httpOnly: true,
  });

  // The whole tree, because the class is on `<html>` in the layout. Revalidating the current
  // page alone would leave the palette on the element that carries it untouched.
  revalidatePath("/", "layout");
}
