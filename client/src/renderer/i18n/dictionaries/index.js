import en from './en.js';
import ar from './ar.js';
import fr from './fr.js';
import es from './es.js';
import de from './de.js';
import tr from './tr.js';
import fa from './fa.js';
import ur from './ur.js';
import hi from './hi.js';
import ja from './ja.js';
import zh from './zh.js';

export const LANGUAGE_OPTIONS = [
  { code: 'ar', label: 'Arabic', native: 'العربية', dir: 'rtl', region: 'MENA' },
  { code: 'en', label: 'English', native: 'English', dir: 'ltr', region: 'Global' },
  { code: 'fr', label: 'French', native: 'Français', dir: 'ltr', region: 'Europe' },
  { code: 'es', label: 'Spanish', native: 'Español', dir: 'ltr', region: 'LatAm / Europe' },
  { code: 'de', label: 'German', native: 'Deutsch', dir: 'ltr', region: 'Europe' },
  { code: 'tr', label: 'Turkish', native: 'Türkçe', dir: 'ltr', region: 'Turkey' },
  { code: 'fa', label: 'Persian', native: 'فارسی', dir: 'rtl', region: 'Iran' },
  { code: 'ur', label: 'Urdu', native: 'اردو', dir: 'rtl', region: 'Pakistan' },
  { code: 'hi', label: 'Hindi', native: 'हिन्दी', dir: 'ltr', region: 'India' },
  { code: 'ja', label: 'Japanese', native: '日本語', dir: 'ltr', region: 'Japan' },
  { code: 'zh', label: 'Chinese', native: '中文', dir: 'ltr', region: 'China' },
];

export const translations = {
  en,
  ar,
  fr,
  es,
  de,
  tr,
  fa,
  ur,
  hi,
  ja,
  zh,
};

