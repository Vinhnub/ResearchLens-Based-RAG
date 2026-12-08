import type { UILocale } from "../types/api";
import { enDictionary } from "./dictionaries/en";
import { viDictionary } from "./dictionaries/vi";
import type { TranslationDictionary } from "./types";

export const DEFAULT_LOCALE: UILocale = "en";

export const dictionaries: Record<UILocale, TranslationDictionary> = {
  en: enDictionary,
  vi: viDictionary,
};

export function resolveLocale(input?: string | null): UILocale {
  if (!input) return DEFAULT_LOCALE;
  return input.toLowerCase().startsWith("vi") ? "vi" : "en";
}

export function translate(locale: UILocale): TranslationDictionary {
  return dictionaries[locale] ?? dictionaries[DEFAULT_LOCALE];
}

export type { TranslationDictionary };
