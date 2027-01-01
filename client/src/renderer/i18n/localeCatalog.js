/**
 * Authoritative Client Locale Catalog, Review-Separated Coverage Metadata, Voice Matching,
 * CLDR Pluralization & Locale Formatting (SRS v1.4 FR-ONB-16..18, FR-LOC-01..11; Flow 7c Part 3).
 *
 * Exact parity with `server/app/services/locale_service.py`:
 * - Zero Arabic special-casing: one grid, one English fallback, one missing-key logger, one path for all 11.
 * - Coverage (4/4 shipped surfaces) and human review (`reviewed` vs `awaiting_owner_review`) are reported SEPARATELY.
 *   No language is marked `isComplete = true` until BOTH all 4 surfaces are covered AND human review is signed off.
 * - RTL holds identically for Arabic (`ar`), Persian (`fa`), Urdu (`ur`), and Hebrew (`he`).
 */
import { LANGUAGE_OPTIONS, translations } from '../locales.js';

export const SHIPPED_SURFACES = [
  'bubble_lines',
  'orb_panel',
  'audio_lab',
  'server_spoken_lines',
];

export const RTL_SCRIPT_CODES = new Set(['ar', 'fa', 'ur', 'he']);

export function textDirectionForLocale(rawLocale) {
  if (!rawLocale) return 'ltr';
  const base = String(rawLocale).trim().toLowerCase().replace('_', '-').split('-')[0];
  return RTL_SCRIPT_CODES.has(base) ? 'rtl' : 'ltr';
}

// Unified paid cloud TTS + disk cache supports all 11 shipped languages identically.
export const ORB_SPOKEN_LANGUAGES = LANGUAGE_OPTIONS.map(o => o.code);

// Reference order matching 07-language-picker-b.svg and 08-onboarding-language-b.svg (§2E #1).
export const REFERENCE_PICKER_ORDER = [
  'en', 'ar', 'de', 'es', 'fr', 'hi', 'ja', 'fa', 'tr', 'ur', 'zh',
];

export const LOCALE_META = {
  ar: {
    bcp47: 'ar-EG',
    firstDayOfWeek: 6,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 3,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'egyptian_colloquial_authored',
    questionPrompt: 'تحب أكلمك بأي لغة؟',
    aliases: ['ar', 'arabic', 'العربية', 'العربيه', 'عربي', 'عربى', 'مصري', 'مصرى', 'بالعربي'],
  },
  en: {
    bcp47: 'en-US',
    firstDayOfWeek: 0,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 4,
    reviewStatus: 'reviewed',
    authorship: 'source_authored',
    questionPrompt: 'Which language should I speak?',
    aliases: ['en', 'english', 'انجليزي', 'إنجليزي'],
  },
  fr: {
    bcp47: 'fr-FR',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'Dans quelle langue dois-je vous parler ?',
    aliases: ['fr', 'french', 'français', 'francais'],
  },
  es: {
    bcp47: 'es-ES',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: '¿En qué idioma debo hablarte?',
    aliases: ['es', 'spanish', 'español', 'espanol'],
  },
  de: {
    bcp47: 'de-DE',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'Welche Sprache soll ich sprechen?',
    aliases: ['de', 'german', 'deutsch'],
  },
  tr: {
    bcp47: 'tr-TR',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'Hangi dilde konuşmalıyım?',
    aliases: ['tr', 'turkish', 'türkçe', 'turkce'],
  },
  fa: {
    bcp47: 'fa-IR',
    firstDayOfWeek: 6,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'به چه زبانی با شما صحبت کنم؟',
    aliases: ['fa', 'persian', 'farsi', 'فارسی', 'فارسي'],
  },
  ur: {
    bcp47: 'ur-PK',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'مجھے کس زبان میں بات کرنی چاہیے؟',
    aliases: ['ur', 'urdu', 'اردو'],
  },
  hi: {
    bcp47: 'hi-IN',
    firstDayOfWeek: 0,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'मुझे किस भाषा में बात करनी चाहिए?',
    aliases: ['hi', 'hindi', 'हिन्दी', 'हिंदी'],
  },
  ja: {
    bcp47: 'ja-JP',
    firstDayOfWeek: 0,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: 'どの言語でお話ししましょうか？',
    aliases: ['ja', 'japanese', '日本語'],
  },
  zh: {
    bcp47: 'zh-CN',
    firstDayOfWeek: 1,
    coveredSurfaces: [...SHIPPED_SURFACES],
    reviewedSurfacesCount: 0,
    reviewStatus: 'awaiting_owner_review',
    authorship: 'translated_awaiting_review',
    questionPrompt: '我应该用哪种语言和你交流？',
    aliases: ['zh', 'chinese', 'mandarin', '中文'],
  },
};

export function normalizeSearchText(text) {
  if (!text) return '';
  return String(text)
    .normalize('NFKC')
    .trim()
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, '')
    .replace(/[أإآٱ]/g, 'ا')
    .replace(/[ىئىیے]/g, 'ي')
    .replace(/ک/g, 'ك')
    .replace(/[ةہ]/g, 'ه')
    .replace(/\s+/g, ' ');
}

export const normalizeArabicSearch = normalizeSearchText;

export function getBcp47ForLang(lang) {
  return LOCALE_META[lang]?.bcp47 || 'en-US';
}

export function getFirstDayOfWeek(lang) {
  return LOCALE_META[lang]?.firstDayOfWeek ?? 0;
}

/**
 * CLDR Cardinal Plural Category via native `Intl.PluralRules` — never assumes English `n === 1`.
 */
export function selectPluralCategory(lang, count) {
  const bcp47 = getBcp47ForLang(lang);
  const n = Number(count);
  const safeN = Number.isFinite(n) ? n : 0;
  try {
    return new Intl.PluralRules(bcp47).select(safeN);
  } catch {
    return safeN === 1 ? 'one' : 'other';
  }
}

export function interpolateTemplate(template, params) {
  if (!template || !params || typeof params !== 'object') return template || '';
  return String(template).replace(/\{(\w+)\}/g, (full, name) => (
    Object.prototype.hasOwnProperty.call(params, name) && params[name] !== undefined && params[name] !== null
      ? String(params[name])
      : full
  ));
}

/**
 * Resolve CLDR pluralized string for any of the 11 languages with English fallback (FR-LOC-09).
 */
export function formatPluralForLang(lang, baseKey, count, params = {}, onMissing = null) {
  const safeLang = translations[lang] ? lang : 'en';
  const cat = selectPluralCategory(safeLang, count);
  const dict = translations[safeLang] || {};
  const enDict = translations.en || {};

  let tpl = dict[`${baseKey}.${cat}`] || dict[`${baseKey}.other`];
  if (!tpl) {
    if (safeLang !== 'en' && typeof onMissing === 'function') {
      onMissing(safeLang, `${baseKey}.${cat}`);
    }
    const enCat = selectPluralCategory('en', count);
    tpl = enDict[`${baseKey}.${enCat}`] || enDict[`${baseKey}.other`] || `${count}`;
  }
  return interpolateTemplate(tpl, { count, ...params });
}

/**
 * FR-ONB-16 / AC-ACC-08 / FR-LOC-11 / Flow 8 §2E #1:
 * Returns all 11 languages ordered: detected system locale -> Arabic -> English -> reference order
 * (English, Arabic, German, Spanish, French, Hindi, Japanese, Persian, Turkish, Urdu, Chinese).
 * Marks NOTHING as default, and reports surface coverage SEPARATELY from human review status.
 */
export function orderLanguagesForPicker(detectedLocale) {
  const enBaseKeys = Object.keys(translations.en || {}).filter(k => !k.startsWith('plural.'));
  const supported = LANGUAGE_OPTIONS.filter(opt => Boolean(translations[opt.code]));
  const sysCode = supported.some(o => o.code === detectedLocale) ? detectedLocale : 'en';

  const priority = [sysCode, 'ar', 'en'].filter((c, i, arr) => arr.indexOf(c) === i);
  const byCode = new Map(supported.map(o => [o.code, o]));
  const first = priority.map(c => byCode.get(c)).filter(Boolean);
  const rest = supported
    .filter(o => !priority.includes(o.code))
    .sort((a, b) => {
      const ia = REFERENCE_PICKER_ORDER.indexOf(a.code);
      const ib = REFERENCE_PICKER_ORDER.indexOf(b.code);
      if (ia !== -1 && ib !== -1) return ia - ib;
      return a.label.localeCompare(b.label);
    });

  return [...first, ...rest].map(opt => {
    const meta = LOCALE_META[opt.code] || {
      bcp47: 'en-US',
      firstDayOfWeek: 0,
      coveredSurfaces: [],
      reviewedSurfacesCount: 0,
      reviewStatus: 'awaiting_owner_review',
      authorship: 'translated_awaiting_review',
      aliases: [],
    };
    const dict = translations[opt.code] || {};
    const keysPresent = enBaseKeys.filter(k => Boolean(dict[k])).length;
    const uncoveredSurfaces = SHIPPED_SURFACES.filter(s => !meta.coveredSurfaces.includes(s));
    const allSurfacesCovered = uncoveredSurfaces.length === 0 && keysPresent >= enBaseKeys.length;
    const isReviewed = meta.reviewStatus === 'reviewed';
    const reviewedSurfacesCount = Number.isFinite(meta.reviewedSurfacesCount)
      ? meta.reviewedSurfacesCount
      : (isReviewed ? meta.coveredSurfaces.length : 0);
    // Review gate: 4/4 covered + awaiting_owner_review => NOT complete until human review sign-off.
    const isComplete = allSurfacesCovered && isReviewed;
    // Three chip states matching 07-language-picker-b.svg and 08-onboarding-language-b.svg (§2E #1):
    //   complete -> COMPLETE; reviewed_partial -> 3/4 REVIEWED; fallback -> FALLBACK (unreviewed/fallback).
    const chipState = isComplete
      ? 'complete'
      : reviewedSurfacesCount > 0
        ? 'reviewed_partial'
        : 'fallback';
    return {
      ...opt,
      bcp47: meta.bcp47,
      firstDayOfWeek: meta.firstDayOfWeek,
      orbSpeechSupported: ORB_SPOKEN_LANGUAGES.includes(opt.code),
      keysPresent,
      keysTotal: enBaseKeys.length,
      coveredSurfaces: meta.coveredSurfaces,
      coveredCount: meta.coveredSurfaces.length,
      reviewedSurfacesCount,
      totalSurfaces: SHIPPED_SURFACES.length,
      uncoveredSurfaces,
      allSurfacesCovered,
      reviewStatus: meta.reviewStatus,
      authorship: meta.authorship,
      isReviewed,
      isComplete,
      chipState,
      isDefault: false, // FR-ONB-16: no language is marked as the default
    };
  });
}

/** FR-ONB-18 / AC-ACC-08: match a language spoken by name (native script or English). */
export function matchSpokenLanguage(transcript) {
  if (!transcript) return null;
  const raw = String(transcript).trim().toLowerCase();
  const norm = normalizeSearchText(raw);
  for (const opt of LANGUAGE_OPTIONS) {
    const aliases = LOCALE_META[opt.code]?.aliases || [opt.code, opt.label.toLowerCase(), opt.native.toLowerCase()];
    for (const alias of aliases) {
      const aLow = alias.toLowerCase();
      const aNorm = normalizeSearchText(aLow);
      if (raw === aLow || norm === aNorm || (aLow.length >= 3 && raw.includes(aLow)) || (aNorm.length >= 3 && norm.includes(aNorm))) {
        return opt.code;
      }
    }
  }
  return null;
}

export function formatLocaleDate(isoOrDate, lang = 'en', options = {}) {
  if (!isoOrDate) return '';
  const d = isoOrDate instanceof Date ? isoOrDate : new Date(isoOrDate);
  if (Number.isNaN(d.getTime())) return String(isoOrDate);
  return new Intl.DateTimeFormat(getBcp47ForLang(lang), {
    calendar: 'gregory',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    ...options,
  }).format(d);
}

export function formatLocaleTime(isoOrDate, lang = 'en') {
  if (!isoOrDate) return '';
  const d = isoOrDate instanceof Date ? isoOrDate : new Date(isoOrDate);
  if (Number.isNaN(d.getTime())) return String(isoOrDate);
  return new Intl.DateTimeFormat(getBcp47ForLang(lang), {
    hour: '2-digit',
    minute: '2-digit',
  }).format(d);
}

export function formatLocaleNumber(value, lang = 'en') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '';
  return new Intl.NumberFormat(getBcp47ForLang(lang)).format(Number(value));
}
