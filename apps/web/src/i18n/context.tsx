"use client";

/**
 * The dictionary, reachable from a client component without threading it through props.
 *
 * The alternative — passing `dictionary` down from each page — was tried on paper and is
 * worse here for one specific reason: the forms are three and four components deep, and
 * `tool-actions`, `base-actions` and `trigger-actions` are rendered from list items that
 * would each have to forward it. Every one of those props exists only to be forwarded again,
 * and forgetting one is a component that cannot render a word.
 *
 * The provider is fed once, in the root layout, from the server's resolved locale. Nothing
 * here fetches or decides anything: the decision was made on the server, and this is the
 * value travelling to the client with the rest of the tree.
 */

import { createContext, useContext, type ReactNode } from "react";

import { type Dictionary, type MessageKey, t } from "./dictionaries";
import { type Locale } from "./locale";

type I18n = { locale: Locale; dictionary: Dictionary };

const I18nContext = createContext<I18n | null>(null);

export function I18nProvider({ value, children }: { value: I18n; children: ReactNode }) {
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/**
 * The translate function and the active locale.
 *
 * Throws when there is no provider above it, rather than falling back to English. A missing
 * provider is a wiring mistake in the layout — one that would otherwise show every screen in
 * English on a Portuguese instance and look like a translation problem, which is the wrong
 * place to go looking.
 */
export function useI18n(): {
  locale: Locale;
  t: (key: MessageKey, values?: Record<string, string | number>) => string;
} {
  const context = useContext(I18nContext);
  if (context === null) {
    throw new Error("useI18n needs an <I18nProvider>, which the root layout is supposed to render");
  }
  return {
    locale: context.locale,
    t: (key, values) => t(context.dictionary, key, values),
  };
}
