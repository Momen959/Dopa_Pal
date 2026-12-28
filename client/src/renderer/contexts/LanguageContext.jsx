import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../services/api';
import { LANGUAGE_OPTIONS, translations } from '../locales';

const LanguageContext = createContext();
const RTL_LANGS = new Set(['ar', 'fa', 'ur', 'he']);
const SUPPORTED_CODES = new Set(LANGUAGE_OPTIONS.map(o => o.code));

/**
 * FR-ONB-16 / AC-ACC-08 fix: detect the system locale once instead of defaulting
 * blindly to 'ar' while the database defaults to 'en'.
 */
export function detectSystemLanguage() {
  if (typeof navigator === 'undefined') return 'en';
  const candidates = [...(navigator.languages || []), navigator.language].filter(Boolean);
  for (const tag of candidates) {
    const base = String(tag).toLowerCase().split('-')[0];
    if (SUPPORTED_CODES.has(base)) return base;
  }
  return 'en';
}

export function LanguageProvider({ children }) {
  const [lang, setLang] = useState(() => {
    try {
      const stored = localStorage.getItem('dopapal_lang');
      if (stored && SUPPORTED_CODES.has(stored)) return stored;
    } catch {}
    return detectSystemLanguage();
  });

  // Sync from backend only after the user has explicitly settled their language choice
  // (avoids flashing detected locale then flipping to backend default 'en' during onboarding).
  useEffect(() => {
    let chosen = false;
    try { chosen = localStorage.getItem('dopapal_lang_chosen') === '1'; } catch {}
    if (!chosen) return;
    api.getUserSettings()
      .then(data => {
        if (data?.language && SUPPORTED_CODES.has(data.language)) {
          setLang(data.language);
          try { localStorage.setItem('dopapal_lang', data.language); } catch {}
        }
      })
      .catch(() => {
        // Use localStorage / system-locale fallback silently
      });
  }, []);

  // Apply dir attribute + lang immediately (FR-ONB-17, FR-LOC-01..02)
  useEffect(() => {
    document.documentElement.setAttribute('dir', RTL_LANGS.has(lang) ? 'rtl' : 'ltr');
    document.documentElement.setAttribute('lang', lang);
  }, [lang]);

  const changeLanguage = useCallback(async (newLang) => {
    const safeLang = SUPPORTED_CODES.has(newLang) ? newLang : 'en';
    setLang(safeLang);
    try {
      localStorage.setItem('dopapal_lang', safeLang);
      localStorage.setItem('dopapal_lang_chosen', '1');
    } catch {}
    try {
      await api.updateUserSettings({ language: safeLang });
    } catch (e) {
      console.warn('Could not persist language to backend:', e);
    }
  }, []);

  // Always fall back to English before returning raw key (prevents "onboarding.title" leaks).
  const t = useCallback((key, fallback) => {
    const dict = translations[lang] || translations.en;
    return dict?.[key] ?? translations.en?.[key] ?? fallback ?? key;
  }, [lang]);

  return (
    <LanguageContext.Provider value={{ lang, changeLanguage, t, isRTL: RTL_LANGS.has(lang) }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage() {
  const ctx = useContext(LanguageContext);
  if (!ctx) throw new Error('useLanguage must be used inside <LanguageProvider>');
  return ctx;
}
