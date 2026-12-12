"use client";

import { createContext, useContext, useEffect, useMemo } from "react";

import { useUiStore, type Lang } from "@/store/useUiStore";

import en from "./en.json";
import ne from "./ne.json";

export type TranslationKey = keyof typeof en;

const DICTIONARIES: Record<Lang, Record<TranslationKey, string>> = {
  en,
  ne,
};

export type Translate = (
  key: TranslationKey,
  vars?: Record<string, string | number>,
) => string;

interface I18nValue {
  lang: Lang;
  t: Translate;
}

const I18nContext = createContext<I18nValue | null>(null);

function interpolate(template: string, vars?: Record<string, string | number>) {
  if (!vars) {
    return template;
  }
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = vars[name];
    return value === undefined ? match : String(value);
  });
}

export function translate(lang: Lang, key: TranslationKey, vars?: Record<string, string | number>) {
  const dictionary = DICTIONARIES[lang] ?? DICTIONARIES.en;
  const template = dictionary[key] ?? DICTIONARIES.en[key] ?? key;
  return interpolate(template, vars);
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const lang = useUiStore((state) => state.lang);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const value = useMemo<I18nValue>(
    () => ({
      lang,
      t: (key, vars) => translate(lang, key, vars),
    }),
    [lang],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useT(): I18nValue {
  const context = useContext(I18nContext);
  if (context === null) {
    throw new Error("useT must be used inside I18nProvider");
  }
  return context;
}

export const dictionaries = DICTIONARIES;
