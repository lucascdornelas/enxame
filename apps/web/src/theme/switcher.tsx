/**
 * The theme switcher: one button per state, in the header.
 *
 * A server component with a form and no client JavaScript, exactly like `LocaleSwitcher` — and
 * for a stronger reason here. The palette is decided by a class on `<html>` that the server
 * writes, so a client component toggling it would be a second writer of the same fact, and the
 * two would disagree for one paint on every navigation.
 *
 * Three buttons rather than a cycling toggle. A single button that rotates through the states
 * cannot say what it will do next, and `system` is invisible in it: an operator who has never
 * chosen would see a control whose current position they cannot read.
 *
 * The labels are translated, unlike the locale switcher's — "light" and "dark" are words about
 * the interface, not names of themselves.
 */

import { type Dictionary, t } from "@/i18n/dictionaries";

import { chooseTheme } from "./actions";
import { THEMES, type Theme } from "./theme";

const LABELS: Record<Theme, Parameters<typeof t>[1]> = {
  system: "theme.system",
  light: "theme.light",
  dark: "theme.dark",
};

export function ThemeSwitcher({ theme, dictionary }: { theme: Theme; dictionary: Dictionary }) {
  return (
    <form action={chooseTheme} className="flex items-center gap-2">
      <span className="text-xs text-foreground/40">{t(dictionary, "nav.theme")}</span>
      {THEMES.map((option) => (
        <button
          key={option}
          type="submit"
          name="theme"
          value={option}
          // Disabled rather than hidden, like the locale's: three labels with one greyed out
          // says which state is on, which a control offering only the others does not.
          disabled={option === theme}
          className={
            option === theme
              ? "text-xs text-foreground/70"
              : "text-xs text-foreground/50 underline underline-offset-4 hover:text-foreground"
          }
        >
          {t(dictionary, LABELS[option])}
        </button>
      ))}
    </form>
  );
}
