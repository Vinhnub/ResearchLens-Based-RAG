"use client";

import React from "react";
import { useLanguage } from "../i18n/LanguageContext";
import type { UILocale } from "../types/api";

interface LanguageSwitcherProps {
  onLocaleChange?: (locale: UILocale) => void;
}

export function LanguageSwitcher({ onLocaleChange }: LanguageSwitcherProps) {
  const { locale, setLocale, t } = useLanguage();

  const handleSelect = (next: UILocale) => {
    setLocale(next);
    onLocaleChange?.(next);
  };

  return (
    <div
      role="group"
      aria-label={t.languageLabel}
      style={{
        display: "inline-flex",
        borderRadius: "8px",
        border: "1px solid #d1d5db",
        overflow: "hidden",
      }}
    >
      <button
        type="button"
        onClick={() => handleSelect("en")}
        aria-pressed={locale === "en"}
        style={{
          padding: "6px 12px",
          fontSize: "13px",
          fontWeight: locale === "en" ? 600 : 400,
          backgroundColor: locale === "en" ? "#111827" : "#ffffff",
          color: locale === "en" ? "#ffffff" : "#374151",
          border: "none",
          cursor: "pointer",
        }}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => handleSelect("vi")}
        aria-pressed={locale === "vi"}
        style={{
          padding: "6px 12px",
          fontSize: "13px",
          fontWeight: locale === "vi" ? 600 : 400,
          backgroundColor: locale === "vi" ? "#111827" : "#ffffff",
          color: locale === "vi" ? "#ffffff" : "#374151",
          border: "none",
          cursor: "pointer",
        }}
      >
        Tiếng Việt
      </button>
    </div>
  );
}
