"use server";

/**
 * Storing the operator's choice of language.
 *
 * A Server Function rather than a route handler, and not by preference: a cookie cannot be
 * set while a Server Component renders (the response headers are already on their way), so
 * writing one is only possible from here or from a route handler. A Server Function is the
 * cheaper of the two — no URL to invent, no fetch to write, and the form works with
 * JavaScript disabled.
 */

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import { LOCALE_COOKIE, isLocale } from "./locale";

/** A year. Long enough that nobody re-picks their language every week. */
const ONE_YEAR_IN_SECONDS = 60 * 60 * 24 * 365;

export async function chooseLocale(formData: FormData): Promise<void> {
  const chosen = formData.get("locale");
  // Ignored rather than refused. This is a button in a header: a value that is not a locale
  // means the form was tampered with or the app shipped a locale it then dropped, and
  // neither is worth an error page over a language preference.
  if (typeof chosen !== "string" || !isLocale(chosen)) return;

  (await cookies()).set(LOCALE_COOKIE, chosen, {
    path: "/",
    maxAge: ONE_YEAR_IN_SECONDS,
    sameSite: "lax",
    // Read on the server and nowhere else — `resolveLocale` runs in the layout — so the
    // browser has no reason to be able to see it.
    httpOnly: true,
  });

  // The whole tree, because the language is in the layout: revalidating the current page
  // alone would translate the page and leave the navigation above it in the old language.
  revalidatePath("/", "layout");
}
