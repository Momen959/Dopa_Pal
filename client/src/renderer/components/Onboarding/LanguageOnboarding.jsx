import React, { useMemo, useState } from 'react';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import {
  LOCALE_META,
  ORB_SPOKEN_LANGUAGES,
  SURFACE_LABELS,
  matchSpokenLanguage,
  orderLanguagesForPicker,
} from '../../i18n/localeCatalog';
import './LanguageOnboarding.css';

/**
 * FR-ONB-16..18 / FR-LOC-10..11 / AC-ACC-08, AC-ACC-10, AC-ACC-11:
 * - First frame renders in the detected system locale (no flash/flip).
 * - All 11 supported languages in exact order: detected system locale -> Arabic -> English -> alphabetical.
 * - Each language shown in its own script with English name underneath; two columns, no search field,
 *   nothing marked as default.
 * - Honest per-language surface coverage badges naming uncovered surfaces (`bubble_lines`, `orb_panel`,
 *   `audio_lab`, `server_spoken_lines`) and stating Orb spoken languages (`ar`, `en`).
 * - Operable by tap AND by voice (saying the language's name in that language).
 */
export default function LanguageOnboarding({ onComplete, detectedLocaleOverride }) {
  const { changeLanguage } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState('');

  const detectedLocale = detectedLocaleOverride || detectSystemLanguage();
  const orderedLanguages = useMemo(
    () => orderLanguagesForPicker(detectedLocale),
    [detectedLocale]
  );

  const detectedPrompt = LOCALE_META[detectedLocale]?.questionPrompt || 'Which language should I speak?';

  const pickLanguage = async (code) => {
    await changeLanguage(code);
    if (typeof onComplete === 'function') onComplete(code);
  };

  const listenForLanguageByVoice = () => {
    const SpeechRec = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      setVoiceNote('Voice recognition is unavailable in this browser window — tap any language below.');
      return;
    }
    try {
      const rec = new SpeechRec();
      rec.lang = LOCALE_META[detectedLocale]?.bcp47 || 'en-US';
      rec.interimResults = false;
      rec.maxAlternatives = 3;
      setListening(true);
      setVoiceNote('Listening… say a language name (e.g. العربية, English, Français)');
      rec.onresult = (evt) => {
        setListening(false);
        const transcript = evt.results?.[0]?.[0]?.transcript || '';
        const matched = matchSpokenLanguage(transcript);
        if (matched) {
          setVoiceNote(`Heard "${transcript}" → ${matched.toUpperCase()}`);
          pickLanguage(matched);
        } else {
          setVoiceNote(`Heard "${transcript}" — tap one of the languages below or try again.`);
        }
      };
      rec.onerror = () => {
        setListening(false);
        setVoiceNote('Could not hear clearly — tap a language below or try again.');
      };
      rec.onend = () => setListening(false);
      rec.start();
    } catch {
      setListening(false);
    }
  };

  return (
    <div className="onb-backdrop" role="dialog" aria-modal="true" aria-label="Language choice">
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
          <h2 className="onb-title" dir={detectedLocale === 'ar' || detectedLocale === 'fa' || detectedLocale === 'ur' ? 'rtl' : 'ltr'}>
            {detectedPrompt}
          </h2>
          {detectedLocale !== 'ar' && (
            <p className="onb-title onb-title--ar" dir="rtl" style={{ fontSize: '1.05rem', marginTop: 4 }}>
              تحب أكلمك بأي لغة؟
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
            {listening ? 'Listening…' : 'Speak language name'}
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
              <span className="onb-choice-coverage" dir="ltr">
                {option.isComplete
                  ? 'All shipped surfaces covered'
                  : `English fallback on: ${option.uncoveredSurfaces.map(s => SURFACE_LABELS[s]?.en || s).join(', ')}`}
              </span>
            </button>
          ))}
        </div>

        <p className="onb-coverage-note" dir="ltr">
          Focus Orb voice &amp; speech capture currently support: <strong>{ORB_SPOKEN_LANGUAGES.map(c => c.toUpperCase()).join(', ')}</strong> (Arabic &amp; English). Only languages covering every shipped surface are marked complete (FR-LOC-11).
        </p>
      </div>
    </div>
  );
}
