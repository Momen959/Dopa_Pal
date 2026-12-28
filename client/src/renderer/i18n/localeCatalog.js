/**
 * Authoritative Client Locale Catalog, Coverage Metadata, Voice Matching & Locale Formatting
 * (SRS v1.4 FR-ONB-16..18, FR-LOC-01..11, AC-ACC-08..11, AC-PAR-09).
 *
 * Exact parity with `server/app/services/locale_service.py` — 11 languages, identical codes.
 */
import { LANGUAGE_OPTIONS, translations } from '../locales';

export const SHIPPED_SURFACES = [
  'bubble_lines',
  'orb_panel',
  'audio_lab',
  'server_spoken_lines',
];

export const SURFACE_LABELS = {
  bubble_lines: { en: 'Bubble lines', ar: 'رسائل الفقاعة' },
  orb_panel: { en: 'Orb panel', ar: 'لوحة Orb' },
  audio_lab: { en: 'Audio Lab', ar: 'معمل الصوت' },
  server_spoken_lines: { en: 'Server spoken lines', ar: 'الردود الصوتية' },
};

// FR-LOC-04 & FR-LOC-11: Focus Orb speech currently ships in Arabic (Egyptian) and English only.
export const ORB_SPOKEN_LANGUAGES = ['ar', 'en'];

export const LOCALE_META = {
  ar: {
    bcp47: 'ar-EG',
    firstDayOfWeek: 6, // Saturday
    coveredSurfaces: ['server_spoken_lines'],
    questionPrompt: 'تحب أكلمك بأي لغة؟',
    aliases: ['ar', 'arabic', 'العربية', 'العربيه', 'عربي', 'عربى', 'مصري', 'مصرى', 'بالعربي'],
  },
  en: {
    bcp47: 'en-US',
    firstDayOfWeek: 0, // Sunday
    coveredSurfaces: ['bubble_lines', 'orb_panel', 'audio_lab', 'server_spoken_lines'],
    questionPrompt: 'Which language should I speak?',
    aliases: ['en', 'english', 'انجليزي', 'إنجليزي'],
  },
  fr: {
    bcp47: 'fr-FR',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: 'Dans quelle langue dois-je vous parler ?',
    aliases: ['fr', 'french', 'français', 'francais'],
  },
  es: {
    bcp47: 'es-ES',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: '¿En qué idioma debo hablarte?',
    aliases: ['es', 'spanish', 'español', 'espanol'],
  },
  de: {
    bcp47: 'de-DE',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: 'Welche Sprache soll ich sprechen?',
    aliases: ['de', 'german', 'deutsch'],
  },
  tr: {
    bcp47: 'tr-TR',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: 'Hangi dilde konuşmalıyım?',
    aliases: ['tr', 'turkish', 'türkçe', 'turkce'],
  },
  fa: {
    bcp47: 'fa-IR',
    firstDayOfWeek: 6,
    coveredSurfaces: [],
    questionPrompt: 'به چه زبانی با شما صحبت کنم؟',
    aliases: ['fa', 'persian', 'farsi', 'فارسی', 'فارسي'],
  },
  ur: {
    bcp47: 'ur-PK',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: 'مجھے کس زبان میں بات کرنی چاہیے؟',
    aliases: ['ur', 'urdu', 'اردو'],
  },
  hi: {
    bcp47: 'hi-IN',
    firstDayOfWeek: 0,
    coveredSurfaces: [],
    questionPrompt: 'मुझे किस भाषा में बात करनी चाहिए?',
    aliases: ['hi', 'hindi', 'हिन्दी', 'हिंदी'],
  },
  ja: {
    bcp47: 'ja-JP',
    firstDayOfWeek: 0,
    coveredSurfaces: [],
    questionPrompt: 'どの言語でお話ししましょうか？',
    aliases: ['ja', 'japanese', '日本語'],
  },
  zh: {
    bcp47: 'zh-CN',
    firstDayOfWeek: 1,
    coveredSurfaces: [],
    questionPrompt: '我应该用哪种语言和你交流？',
    aliases: ['zh', 'chinese', 'mandarin', '中文'],
  },
};

export function normalizeArabicSearch(text) {
  if (!text) return '';
  return String(text)
    .trim()
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, '')
    .replace(/[أإآٱ]/g, 'ا')
    .replace(/[ىئ]/g, 'ي')
    .replace(/ة/g, 'ه')
    .replace(/\s+/g, ' ');
}

/**
 * FR-ONB-16 / AC-ACC-08 / FR-LOC-11:
 * Returns all 11 languages ordered: detected system locale -> Arabic -> English -> rest alphabetically.
 * Marks NOTHING as default, and explicitly reports covered & uncovered surfaces for every language.
 */
export function orderLanguagesForPicker(detectedLocale) {
  const enKeyCount = Object.keys(translations.en || {}).length;
  const supported = LANGUAGE_OPTIONS.filter(opt => Boolean(translations[opt.code]));
  const sysCode = supported.some(o => o.code === detectedLocale) ? detectedLocale : 'en';

  const priority = [sysCode, 'ar', 'en'].filter((c, i, arr) => arr.indexOf(c) === i);
  const byCode = new Map(supported.map(o => [o.code, o]));
  const first = priority.map(c => byCode.get(c)).filter(Boolean);
  const rest = supported
    .filter(o => !priority.includes(o.code))
    .sort((a, b) => a.label.localeCompare(b.label));

  return [...first, ...rest].map(opt => {
    const meta = LOCALE_META[opt.code] || { bcp47: 'en-US', firstDayOfWeek: 0, coveredSurfaces: [], aliases: [] };
    const dict = translations[opt.code] || {};
    const keysPresent = Object.keys(translations.en || {}).filter(k => Boolean(dict[k])).length;
    const uncoveredSurfaces = SHIPPED_SURFACES.filter(s => !meta.coveredSurfaces.includes(s));
    const isComplete = uncoveredSurfaces.length === 0 && keysPresent >= enKeyCount;
    return {
      ...opt,
      bcp47: meta.bcp47,
      firstDayOfWeek: meta.firstDayOfWeek,
      orbSpeechSupported: ORB_SPOKEN_LANGUAGES.includes(opt.code),
      keysPresent,
      keysTotal: enKeyCount,
      coveredSurfaces: meta.coveredSurfaces,
      uncoveredSurfaces,
      isComplete,
      isDefault: false, // FR-ONB-16: no language is marked as the default
    };
  });
}

/** FR-ONB-18 / AC-ACC-08: match a language spoken by name (native script or English). */
export function matchSpokenLanguage(transcript) {
  if (!transcript) return null;
  const raw = String(transcript).trim().toLowerCase();
  const normAr = normalizeArabicSearch(raw);
  for (const opt of LANGUAGE_OPTIONS) {
    const aliases = LOCALE_META[opt.code]?.aliases || [opt.code, opt.label.toLowerCase(), opt.native.toLowerCase()];
    for (const alias of aliases) {
      const aLow = alias.toLowerCase();
      const aNorm = normalizeArabicSearch(aLow);
      if (raw === aLow || normAr === aNorm || (aLow.length >= 3 && raw.includes(aLow)) || (aNorm.length >= 3 && normAr.includes(aNorm))) {
        return opt.code;
      }
    }
  }
  return null;
}

// ── Locale Formatting (FR-LOC-05: dates, times, numbers & first day of week; Gregorian record) ──

export function getBcp47ForLang(lang) {
  return LOCALE_META[lang]?.bcp47 || 'en-US';
}

export function getFirstDayOfWeek(lang) {
  return LOCALE_META[lang]?.firstDayOfWeek ?? 0;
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
