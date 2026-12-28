import React, { useMemo } from 'react';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { LANGUAGE_OPTIONS, translations } from '../../locales';
import './LanguageOnboarding.css';

/**
 * FR-ONB-16..17 + owner decision (26 Dec 2026):
 * - All 11 implemented locales in a two-column grid (no search field).
 * - Ordered: detected system locale first, then Arabic (ar), then English (en),
 *   then the remaining languages alphabetically by English name.
 * - Each option shows its native script with the English name underneath.
 * - Honest disclosure: Bubble, Orb panel, Audio Lab & spoken lines still fall back
 *   to English until per-surface locale dictionaries land (FR-LOC-09).
 */
export default function LanguageOnboarding({ onComplete }) {
  const { changeLanguage } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();

  const orderedLanguages = useMemo(() => {
    const supported = LANGUAGE_OPTIONS.filter(opt => Boolean(translations[opt.code]));
    const sysCode = detectSystemLanguage();
    const priority = [sysCode, 'ar', 'en'].filter((code, idx, arr) => arr.indexOf(code) === idx);
    const byCode = new Map(supported.map(o => [o.code, o]));
    const first = priority.map(code => byCode.get(code)).filter(Boolean);
    const rest = supported
      .filter(o => !priority.includes(o.code))
      .sort((a, b) => a.label.localeCompare(b.label));
    return [...first, ...rest];
  }, []);

  const pickLanguage = async (code) => {
    await changeLanguage(code);
    if (typeof onComplete === 'function') onComplete(code);
  };

  return (
    <div className="onb-backdrop" role="dialog" aria-modal="true" aria-label="Language choice">
      <div className="onb-sheet">
        <div className="onb-orb-wrap">
          <DopaPalOrb
            state="idle"
            material={orbMaterial}
            paletteId={orbPalette}
            size={170}
            reducedMotion={reducedMotion}
          />
        </div>

        <div className="onb-prompt">
          <h2 className="onb-title" dir="ltr">Which language should I speak?</h2>
          <h2 className="onb-title onb-title--ar" dir="rtl">أحكيلك بأي لغة؟</h2>
        </div>

        <p className="onb-sub">
          <span dir="ltr">Settings &amp; dashboard translate immediately.</span>
          <span className="onb-dot">·</span>
          <span dir="rtl">الإعدادات والداشبورد بيتغيروا فوراً.</span>
        </p>

        {/* Two-column grid, no search field: system locale -> Arabic -> English -> alphabetical */}
        <div className="onb-choices">
          {orderedLanguages.map(option => (
            <button
              key={option.code}
              type="button"
              className="onb-choice"
              dir={option.dir}
              onClick={() => pickLanguage(option.code)}
            >
              <span className="onb-choice-label">{option.native}</span>
              <span className="onb-choice-meta" dir="ltr">{option.label}</span>
            </button>
          ))}
        </div>

        <p className="onb-coverage-note" dir="ltr">
          Note: The floating bubble, Focus Orb panel, Audio Lab, and spoken replies currently fall back to English while full locale dictionaries are pending.
        </p>
      </div>
    </div>
  );
}
