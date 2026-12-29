import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import api from '../services/api';
import { LANGUAGE_OPTIONS, translations } from '../locales';
import {
  formatPluralForLang,
  getBcp47ForLang,
  getFirstDayOfWeek,
  interpolateTemplate,
  textDirectionForLocale,
} from '../i18n/localeCatalog';

const LanguageContext = createContext();
const SUPPORTED_CODES = new Set(LANGUAGE_OPTIONS.map(o => o.code));

/**
 * FR-LOC-10 / AC-ACC-10: detect the OS/browser system locale synchronously on frame 1
 * so client and server agree before the language question is drawn.
 */
export function detectSystemLanguage() {
  if (typeof navigator === 'undefined') return 'en';
  const candidates = [...(navigator.languages || []), navigator.language].filter(Boolean);
  for (const tag of candidates) {
    const base = String(tag).toLowerCase().replace('_', '-').split('-')[0];
    if (SUPPORTED_CODES.has(base)) return base;
  }
  return 'en';
}

export function LanguageProvider({ children }) {
  const detectedLocale = detectSystemLanguage();

  const [lang, setLang] = useState(() => {
    try {
      const stored = localStorage.getItem('dopapal_lang');
      if (stored && SUPPORTED_CODES.has(stored)) return stored;
    } catch {}
    return detectedLocale;
  });

  // FR-LOC-04: spoken language can follow interface language OR be chosen independently in Settings
  const [spokenLang, setSpokenLang] = useState(() => {
    try {
      const stored = localStorage.getItem('dopapal_spoken_lang');
      if (stored && SUPPORTED_CODES.has(stored)) return stored;
    } catch {}
    return null; // null => follows `lang`
  });

  const loggedMissingRef = useRef(new Set());

  const logMissingOnce = useCallback((targetLang, key) => {
    const logKey = `${targetLang}:${key}`;
    if (!loggedMissingRef.current.has(logKey)) {
      loggedMissingRef.current.add(logKey);
      console.debug(`[i18n-missing] lang=${targetLang} key=${key}`);
      if (typeof api.logMissingTranslationKey === 'function') {
        api.logMissingTranslationKey(targetLang, key, 'client').catch(() => {});
      }
    }
  }, []);

  // Sync from backend only after language has been explicitly settled (AC-ACC-10).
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
        if (data?.spoken_language && SUPPORTED_CODES.has(data.spoken_language)) {
          setSpokenLang(data.spoken_language);
          try { localStorage.setItem('dopapal_spoken_lang', data.spoken_language); } catch {}
        }
      })
      .catch(() => {});
  }, []);

  // FR-ONB-17 / FR-LOC-03: apply mirrored RTL/LTR direction identically for ar, fa, ur, he.
  useEffect(() => {
    const dir = textDirectionForLocale(lang);
    document.documentElement.setAttribute('dir', dir);
    document.documentElement.setAttribute('lang', lang);
  }, [lang]);

  const changeLanguage = useCallback(async (newLang, { syncBackend = true } = {}) => {
    const safeLang = SUPPORTED_CODES.has(newLang) ? newLang : 'en';
    const prevLang = lang;
    setLang(safeLang);
    if (spokenLang === null || spokenLang === prevLang) {
      setSpokenLang(safeLang);
      try { localStorage.setItem('dopapal_spoken_lang', safeLang); } catch {}
    }
    try {
      localStorage.setItem('dopapal_lang', safeLang);
      localStorage.setItem('dopapal_lang_chosen', '1');
    } catch {}
    if (syncBackend) {
      try {
        await api.updateUserSettings({ language: safeLang });
      } catch (e) {
        console.warn('Could not persist language to backend:', e);
      }
    }
  }, [lang, spokenLang]);

  const changeSpokenLanguage = useCallback(async (newSpokenLang) => {
    const safe = SUPPORTED_CODES.has(newSpokenLang) ? newSpokenLang : lang;
    setSpokenLang(safe);
    try { localStorage.setItem('dopapal_spoken_lang', safe); } catch {}
    try {
      await api.updateUserSettings({ spoken_language: safe });
    } catch (e) {
      console.warn('Could not persist spoken_language to backend:', e);
    }
  }, [lang]);

  /**
   * FR-LOC-09 / AC-ACC-09: Unified 11-language lookup.
   * - ALWAYS falls back to English (never returns a raw key name if English defines it).
   * - Logs missing keys ONCE for translators.
   * - Accepts optional `{ param: value }` interpolation object OR fallback string.
   */
  const t = useCallback((key, paramsOrFallback) => {
    const isParams = paramsOrFallback && typeof paramsOrFallback === 'object';
    const fallbackStr = typeof paramsOrFallback === 'string' ? paramsOrFallback : '';
    const dict = translations[lang];
    let raw = null;
    if (dict && Object.prototype.hasOwnProperty.call(dict, key) && dict[key]) {
      raw = dict[key];
    } else {
      if (lang !== 'en') logMissingOnce(lang, key);
      if (translations.en && Object.prototype.hasOwnProperty.call(translations.en, key) && translations.en[key]) {
        raw = translations.en[key];
      } else {
        raw = fallbackStr;
      }
    }
    return isParams ? interpolateTemplate(raw, paramsOrFallback) : raw;
  }, [lang, logMissingOnce]);

  /**
   * CLDR cardinal pluralizer backed by native `Intl.PluralRules(bcp47)` (zero English-only assumptions).
   */
  const tp = useCallback((baseKey, count, params = {}) => (
    formatPluralForLang(lang, baseKey, count, params, logMissingOnce)
  ), [lang, logMissingOnce]);

  const effectiveSpokenLang = spokenLang || lang;
  const direction = textDirectionForLocale(lang);

  return (
    <LanguageContext.Provider
      value={{
        lang,
        spokenLang: effectiveSpokenLang,
        detectedLocale,
        direction,
        isRTL: direction === 'rtl',
        bcp47: getBcp47ForLang(lang),
        spokenBcp47: getBcp47ForLang(effectiveSpokenLang),
        firstDayOfWeek: getFirstDayOfWeek(lang),
        changeLanguage,
        changeSpokenLanguage,
        t,
        tp,
      }}
    >
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage() {
  const ctx = useContext(LanguageContext);
  if (!ctx) throw new Error('useLanguage must be used inside <LanguageProvider>');
  return ctx;
}
