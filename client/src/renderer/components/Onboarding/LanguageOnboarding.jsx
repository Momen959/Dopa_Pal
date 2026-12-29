import React, { useMemo, useState } from 'react';
import DopaPalOrb from '../Orb/DopaPalOrb';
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
 * FR-ONB-16..18 / FR-LOC-10..11 / AC-ACC-08, AC-ACC-10, AC-ACC-11 (Flow 7c Part 3):
 * - First frame renders in the detected system locale (no flash/flip).
 * - All 11 supported languages in exact order: detected system locale -> Arabic -> English -> alphabetical.
 * - Each language shown in its own script with English name underneath; two columns, no search field,
 *   nothing marked as default.
 * - Coverage (4/4 surfaces) and human review (`reviewed` vs `awaiting_owner_review`) are reported SEPARATELY.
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

  const detectedPrompt = LOCALE_META[detectedLocale]?.questionPrompt || LOCALE_META.en.questionPrompt;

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
    <div className="onb-backdrop" role="dialog" aria-modal="true" aria-label={t('dashboard.language')} dir={detectedDir}>
      <div className="onb-sheet">
        <div className="onb-orb-wrap">
          <DopaPalOrb
            state={listening ? 'listening' : 'idle'}
            material={orbMaterial}
            paletteId={orbPalette}
            size={150}
            reducedMotion={reducedMotion}
          />
        </div>

        <div className="onb-prompt">
          <h2 className="onb-title" dir={detectedDir}>
            {detectedPrompt}
          </h2>
          {detectedLocale !== 'en' && (
            <p className="onb-title" dir="ltr" style={{ fontSize: '1.05rem', marginTop: 4 }}>
              {LOCALE_META.en.questionPrompt}
            </p>
          )}
        </div>

        <div style={{ display: 'flex', justifyContent: 'center', margin: '10px 0 12px' }}>
          <button
            type="button"
            className="onb-voice-btn"
            onClick={listenForLanguageByVoice}
            disabled={listening}
          >
            {listening ? t('onboarding.listening') : t('onboarding.speakLanguageName')}
          </button>
        </div>
        {voiceNote && <p className="onb-coverage-note" style={{ marginBottom: 10 }}>{voiceNote}</p>}

        {/* Two-column grid, no search field, nothing marked as default (FR-ONB-16, FR-ONB-18) */}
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
              <span className="onb-choice-coverage">
                {option.isComplete
                  ? t('locale.completeBadge')
                  : option.allSurfacesCovered
                    ? t('locale.coveredAwaitingBadge', {
                      covered: option.coveredCount,
                      total: option.totalSurfaces,
                    })
                    : t('locale.fallbackNotice', {
                      surfaces: option.uncoveredSurfaces.map(s => t(`surface.${s}`)).join(', '),
                    })}
              </span>
            </button>
          ))}
        </div>

        <p className="onb-coverage-note">
          {t('locale.ttsUnifiedNote')}
        </p>
      </div>
    </div>
  );
}
