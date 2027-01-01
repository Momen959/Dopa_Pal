import React, { useMemo, useState } from 'react';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import {
  LOCALE_META,
  matchSpokenLanguage,
  orderLanguagesForPicker,
  textDirectionForLocale,
} from '../../i18n/localeCatalog';
import './LanguageOnboarding.css';

/**
 * Flow 7c / Flow 8 Phase 3 (07-language-picker-b)
 * FR-ONB-16..18 / FR-LOC-10..11 / AC-ACC-08, AC-ACC-10, AC-ACC-11:
 * - First frame renders in the detected system locale (no flash/flip).
 * - All 11 supported languages in exact order: detected system locale -> Arabic -> English -> alphabetical.
 * - Two columns, no search field, nothing marked as default.
 * - Coverage (4/4 surfaces) and human review (`reviewed` vs `awaiting_owner_review`) reported separately.
 * - Zero language special-casing: RTL direction comes from `textDirectionForLocale` across ar, fa, ur, he.
 * - Operable by tap AND by voice (saying the language's name in that language).
 */
export default function LanguageOnboarding({ onComplete, detectedLocaleOverride }) {
  const { t, changeLanguage } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState('');

  const detectedLocale = detectedLocaleOverride || detectSystemLanguage();
  const detectedDir = textDirectionForLocale(detectedLocale);
  const orderedLanguages = useMemo(
    () => orderLanguagesForPicker(detectedLocale),
    [detectedLocale]
  );

  // Ask in Arabic + English simultaneously when detected is English (FR-ONB-16/17 & 07-language-picker-b.svg),
  // or detected locale + English otherwise.
  const primaryPrompt =
    detectedLocale === 'en'
      ? LOCALE_META.ar.questionPrompt
      : (LOCALE_META[detectedLocale]?.questionPrompt || LOCALE_META.ar.questionPrompt);
  const primaryDir = detectedLocale === 'en' ? 'rtl' : detectedDir;
  const secondaryPrompt = LOCALE_META.en.questionPrompt;

  const pickLanguage = async (code) => {
    await changeLanguage(code);
    if (typeof onComplete === 'function') onComplete(code);
  };

  const listenForLanguageByVoice = () => {
    const SpeechRec = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      setVoiceNote(t('onboarding.typePlaceholder'));
      return;
    }
    try {
      const rec = new SpeechRec();
      rec.lang = LOCALE_META[detectedLocale]?.bcp47 || 'en-US';
      rec.interimResults = false;
      rec.maxAlternatives = 3;
      setListening(true);
      setVoiceNote(t('onboarding.listening'));
      rec.onresult = (evt) => {
        setListening(false);
        const transcript = evt.results?.[0]?.[0]?.transcript || '';
        const matched = matchSpokenLanguage(transcript);
        if (matched) {
          setVoiceNote(`"${transcript}" → ${matched.toUpperCase()}`);
          pickLanguage(matched);
        } else {
          setVoiceNote(`"${transcript}"`);
        }
      };
      rec.onerror = () => {
        setListening(false);
        setVoiceNote('');
      };
      rec.onend = () => setListening(false);
      rec.start();
    } catch {
      setListening(false);
    }
  };

  return (
    <div
      className="onb-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t('dashboard.language')}
      dir={detectedDir}
      data-screen="07-language-picker"
    >
      <div className="onb-wordmark">DopaPal</div>

      <div className="onb-sheet">
        <div className="onb-orb-wrap">
          <DopaPalBubble
            state={listening ? 'listening' : 'idle'}
            material={orbMaterial}
            paletteId={orbPalette}
            size={150}
            reducedMotion={reducedMotion}
          />
        </div>

        <div className="onb-prompt">
          <h1 className="onb-title" dir={primaryDir}>{primaryPrompt}</h1>
          <p className="onb-subtitle" dir="ltr">{secondaryPrompt}</p>
        </div>

        <div className="onb-voice-wrap">
          <button
            type="button"
            className="onb-voice-btn"
            onClick={listenForLanguageByVoice}
            disabled={listening}
          >
            {listening ? t('onboarding.listening') : t('onboarding.speakLanguageName')}
          </button>
        </div>
        {voiceNote && <p className="onb-voice-note">{voiceNote}</p>}

        {/* Two-column grid, no search field, nothing marked as default (FR-ONB-16, FR-ONB-18) */}
        <div className="onb-choices">
          {orderedLanguages.map((option) => {
            const fullDesc = option.isComplete
              ? t('locale.completeBadge')
              : option.allSurfacesCovered
                ? t('locale.coveredAwaitingBadge', {
                    covered: option.coveredCount,
                    total: option.totalSurfaces,
                  })
                : t('locale.fallbackNotice', {
                    surfaces: option.uncoveredSurfaces.map((s) => t(`surface.${s}`)).join(', '),
                  });
            const chipState = option.chipState
              || (option.isComplete ? 'complete' : option.allSurfacesCovered ? 'awaiting' : 'fallback');
            const reviewedNum = option.reviewedSurfacesCount ?? option.coveredCount;
            const badgeText = chipState === 'complete'
              ? t('locale.chipComplete')
              : chipState === 'reviewed_partial'
                ? t('locale.chipReviewed', {
                    covered: `\u2066${reviewedNum}`,
                    total: `${option.totalSurfaces}\u2069`,
                  })
                : chipState === 'awaiting'
                  ? t('locale.chipAwaiting', {
                      covered: `\u2066${option.coveredCount}`,
                      total: `${option.totalSurfaces}\u2069`,
                    })
                  : t('locale.chipFallback');
            return (
              <button
                key={option.code}
                type="button"
                className="onb-choice"
                title={fullDesc}
                aria-label={`${option.native} (${option.label}) — ${fullDesc}`}
                onClick={() => pickLanguage(option.code)}
              >
                <span className="onb-choice-label" dir={option.dir}>{option.native}</span>
                <span className="onb-choice-meta" dir="ltr">{option.label}</span>
                <span className={`onb-choice-badge${chipState === 'reviewed_partial' ? ' is-reviewed' : ''}`}>
                  {badgeText}
                </span>
              </button>
            );
          })}
        </div>

        <p className="onb-coverage-note">{t('locale.ttsUnifiedNote')}</p>
      </div>
    </div>
  );
}
