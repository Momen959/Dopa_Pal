import React, { useEffect, useMemo, useRef, useState } from 'react';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import api from '../../services/api';
import {
  LOCALE_META,
  matchSpokenLanguage,
  orderLanguagesForPicker,
  textDirectionForLocale,
} from '../../i18n/localeCatalog';
import './OnboardingFlow.css';

/**
 * Flow 7b Part 2 + Flow 7c Part 3 — Voice-First Resumable Onboarding Conversation
 * (FR-ONB-01..18, FR-LOC-01..11, AC-ACC-07, AC-ACC-08, AC-ACC-10, AC-ACC-11).
 *
 * - Zero language special-casing: every UI label routes through `useLanguage().t()`.
 * - Works identically in Server mode (`/onboarding/sessions`) and Local mode (stateless
 *   `/local-compute/onboarding/step` + `/local-compute/onboarding/speak`, persisting profile
 *   fields ONLY in the encrypted device DB and leaving ZERO profile rows on PostgreSQL).
 */
export default function OnboardingFlow({ account, onComplete }) {
  const { t, lang, spokenLang, changeLanguage } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();

  const isLocal = account?.storage_mode === 'device';
  const detectedLocale = account?.locale_detected || detectSystemLanguage();

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [sessionState, setSessionState] = useState(null);
  const [localAnswers, setLocalAnswers] = useState({});
  const [localSkipped, setLocalSkipped] = useState([]);
  const [localRepeats, setLocalRepeats] = useState({});
  const [localProfileUpdates, setLocalProfileUpdates] = useState([]);
  const [typedAnswer, setTypedAnswer] = useState('');
  const [voiceActive, setVoiceActive] = useState(true);
  const [listening, setListening] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const audioRef = useRef(null);

  const orderedLanguages = useMemo(
    () => orderLanguagesForPicker(detectedLocale),
    [detectedLocale]
  );

  // Speak any onboarding question aloud via server stateless TTS (falling back to browser Web Speech)
  const speakQuestion = async (promptText, targetLang) => {
    if (!voiceActive || !promptText) return;
    const effLang = targetLang || spokenLang || lang || detectedLocale;
    try {
      const res = await api.localOnboardingSpeak({ text: promptText, language: effLang });
      if (res?.audio_wav_base64 && typeof Audio !== 'undefined') {
        if (audioRef.current) {
          audioRef.current.pause();
        }
        const audio = new Audio(`data:audio/wav;base64,${res.audio_wav_base64}`);
        audioRef.current = audio;
        audio.play().catch(() => {});
        return;
      }
    } catch {
      // Fall back to browser SpeechSynthesis below
    }
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      try {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(promptText);
        utter.lang = LOCALE_META[effLang]?.bcp47 || 'en-US';
        window.speechSynthesis.speak(utter);
      } catch {}
    }
  };

  useEffect(() => {
    let active = true;
    const init = async () => {
      try {
        let res;
        if (isLocal) {
          res = await api.localOnboardingStep({
            depth: 'onboarding',
            language: detectedLocale,
            detected_locale: detectedLocale,
            action: 'start',
            input_mode: 'voice',
          });
        } else {
          res = await api.startOrResumeConversation({
            depth: 'onboarding',
            input_mode: 'voice',
            detected_locale: detectedLocale,
          });
        }
        if (!active) return;
        setSessionState(res);
        if (res?.current_question?.prompt) {
          speakQuestion(res.current_question.prompt, res.voice?.language || detectedLocale);
        }
      } catch (err) {
        if (active) setStatusMsg(err?.response?.data?.detail || t('onboarding.opening'));
      } finally {
        if (active) setLoading(false);
      }
    };
    init();
    return () => {
      active = false;
      if (audioRef.current) audioRef.current.pause();
    };
  }, [isLocal, detectedLocale]);

  const finishLocalAndPersist = async (finalLang, allUpdates) => {
    // Write profile updates into the local encrypted store on Electron (never PostgreSQL!)
    if (window.electronAPI?.localStoreWrite && account?.account_id) {
      try {
        const existing = (await window.electronAPI.localStoreRead?.(account.account_id)) || { tables: {} };
        const profileRows = Array.isArray(existing?.tables?.profile_fields) ? [...existing.tables.profile_fields] : [];
        const nowIso = new Date().toISOString();
        for (const upd of allUpdates) {
          const provUntil = upd.provisional_days
            ? new Date(Date.now() + upd.provisional_days * 86400 * 1000).toISOString()
            : null;
          const idx = profileRows.findIndex(r => r.facet === upd.facet);
          const row = {
            account_id: account.account_id,
            facet: upd.facet,
            value: upd.value,
            source: upd.source || 'onboarding',
            recorded_at: nowIso,
            provisional_until: provUntil,
          };
          if (idx >= 0) profileRows[idx] = row;
          else profileRows.push(row);
        }
        await window.electronAPI.localStoreWrite(account.account_id, {
          ...existing,
          tables: { ...(existing.tables || {}), profile_fields: profileRows },
        });
      } catch (e) {
        console.warn('Could not persist local onboarding profile to .dpdb:', e);
      }
    }
    try {
      await api.markOnboardingComplete({ language: finalLang, spoken_language: finalLang });
    } catch {}
    onComplete?.({ language: finalLang });
  };

  const sendStep = async ({ action = 'answer', choiceId = null, text = null, inputChannel = 'tap' }) => {
    if (!sessionState || busy) return;
    setBusy(true);
    setStatusMsg('');
    try {
      const q = sessionState.current_question;
      let res;
      if (isLocal) {
        res = await api.localOnboardingStep({
          depth: 'onboarding',
          language: sessionState.language || detectedLocale,
          spoken_language: sessionState.spoken_language || sessionState.language || detectedLocale,
          detected_locale: detectedLocale,
          answers_so_far: localAnswers,
          skipped_questions: localSkipped,
          repeat_counts: localRepeats,
          action,
          question_id: q?.question_id || null,
          choice_id: choiceId,
          text,
          input_channel: inputChannel,
          input_mode: voiceActive ? 'voice' : 'text',
        });
        setLocalAnswers(res.answers_so_far || {});
        setLocalSkipped(res.skipped_questions || []);
        setLocalRepeats(res.repeat_counts || {});
        const mergedUpdates = [...localProfileUpdates, ...(res.profile_updates || [])];
        setLocalProfileUpdates(mergedUpdates);
        setSessionState(res);

        // FR-ONB-17: apply language + direction + voice immediately before Q2 draws
        if (q?.is_language_picker && res.understood && res.language) {
          await changeLanguage(res.language, { syncBackend: false });
        }
        if (res.completed) {
          await finishLocalAndPersist(res.language || lang, mergedUpdates);
          return;
        }
      } else {
        res = await api.submitConversationStep(sessionState.session_id, {
          action,
          question_id: q?.question_id || null,
          choice_id: choiceId,
          text,
          input_channel: inputChannel,
        });
        setSessionState(res);
        if (q?.is_language_picker && res.understood && res.language) {
          await changeLanguage(res.language, { syncBackend: false });
        }
        if (res.completed) {
          onComplete?.({ language: res.language || lang });
          return;
        }
      }

      setTypedAnswer('');
      if (res.feedback_message) {
        setStatusMsg(res.feedback_message);
      }
      if (res.current_question?.prompt) {
        speakQuestion(res.current_question.prompt, res.voice?.language || res.language);
      }
    } catch (err) {
      setStatusMsg(err?.response?.data?.detail || t('common.working'));
    } finally {
      setBusy(false);
    }
  };

  const handleVoiceCapture = () => {
    const SpeechRec = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      setStatusMsg(t('onboarding.typePlaceholder'));
      return;
    }
    const q = sessionState?.current_question;
    const rec = new SpeechRec();
    rec.lang = sessionState?.voice?.bcp47 || LOCALE_META[detectedLocale]?.bcp47 || 'en-US';
    rec.interimResults = false;
    setListening(true);
    rec.onresult = (evt) => {
      setListening(false);
      const spokenText = evt.results?.[0]?.[0]?.transcript || '';
      if (!spokenText) return;
      if (q?.is_language_picker) {
        const matched = matchSpokenLanguage(spokenText);
        sendStep({ action: 'answer', choiceId: matched, text: spokenText, inputChannel: 'voice' });
      } else {
        sendStep({ action: 'answer', text: spokenText, inputChannel: 'voice' });
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    rec.start();
  };

  if (loading || !sessionState) {
    return (
      <div className="dp-onb-shell" dir={textDirectionForLocale(detectedLocale)}>
        <div className="dp-onb-card" style={{ textAlign: 'center' }}>
          <DopaPalOrb state="thinking" material={orbMaterial} paletteId={orbPalette} size={86} reducedMotion={reducedMotion} />
          <p className="dp-onb-sub" style={{ marginTop: 12 }}>{t('onboarding.opening')}</p>
        </div>
      </div>
    );
  }

  const q = sessionState.current_question;
  const activeDir = sessionState.direction || textDirectionForLocale(sessionState.language || lang);

  return (
    <div className="dp-onb-shell" dir={activeDir}>
      <div className="dp-onb-card">
        <div className="dp-onb-top">
          <DopaPalOrb
            state={listening ? 'listening' : busy ? 'thinking' : 'idle'}
            material={orbMaterial}
            paletteId={orbPalette}
            size={96}
            reducedMotion={reducedMotion}
          />
          <div className="dp-onb-progress">
            <span>
              {Math.min((sessionState.cursor || 0) + 1, sessionState.total_questions || 6)} / {sessionState.total_questions || 6}
            </span>
            {isLocal && <span className="dp-onb-pill">{t('onboarding.localBadge')}</span>}
            <button
              type="button"
              className="dp-onb-mini-btn"
              onClick={() => setVoiceActive(v => !v)}
            >
              {voiceActive ? t('onboarding.voiceOn') : t('onboarding.voiceOff')}
            </button>
          </div>
        </div>

        {q && (
          <>
            <h1 className="dp-onb-question">{q.prompt}</h1>
            {q.is_language_picker && q.language !== 'en' && (
              <p className="dp-onb-sub" dir="ltr" style={{ marginTop: -6 }}>
                {LOCALE_META.en.questionPrompt}
              </p>
            )}

            {/* Repeat aloud + Speak controls (FR-ONB-13, FR-ONB-15, FR-ONB-18) */}
            <div className="dp-onb-voice-bar">
              <button
                type="button"
                className="dp-onb-btn"
                disabled={busy}
                onClick={() => sendStep({ action: 'repeat' })}
              >
                {t('onboarding.repeatQuestion')}
              </button>
              <button
                type="button"
                className="dp-onb-btn dp-onb-btn--primary"
                disabled={busy || listening}
                onClick={handleVoiceCapture}
              >
                {listening ? t('onboarding.listening') : t('onboarding.answerByVoice')}
              </button>
            </div>

            {statusMsg && <div className="dp-onb-feedback">{statusMsg}</div>}

            {/* Question 1: 11-language 2-column grid, no search field, coverage & review reported separately (FR-ONB-16..18, FR-LOC-11) */}
            {q.is_language_picker ? (
              <>
                <div className="dp-onb-lang-grid">
                  {orderedLanguages.map(option => (
                    <button
                      key={option.code}
                      type="button"
                      className="dp-onb-lang-btn"
                      dir={option.dir}
                      disabled={busy}
                      onClick={() => sendStep({ action: 'answer', choiceId: option.code, inputChannel: 'tap' })}
                    >
                      <span className="dp-onb-lang-native">{option.native}</span>
                      <span className="dp-onb-lang-en" dir="ltr">{option.label}</span>
                      <span className="dp-onb-lang-cov">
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
                <p className="dp-onb-footnote">
                  {t('locale.ttsUnifiedNote')}
                </p>
              </>
            ) : (
              /* Questions 2-6: 2-3 tappable choices (FR-ONB-14) */
              <div className="dp-onb-choices">
                {(q.choices || []).map(ch => (
                  <button
                    key={ch.choice_id}
                    type="button"
                    className="dp-onb-choice-btn"
                    disabled={busy}
                    onClick={() => sendStep({ action: 'answer', choiceId: ch.choice_id, inputChannel: 'tap' })}
                  >
                    {ch.label}
                  </button>
                ))}
              </div>
            )}

            {/* Typing is ALWAYS available without ending the voice path (FR-ONB-13, FR-ONB-14) */}
            <form
              className="dp-onb-type-row"
              onSubmit={(e) => {
                e.preventDefault();
                if (!typedAnswer.trim()) return;
                sendStep({ action: 'answer', text: typedAnswer.trim(), inputChannel: 'text' });
              }}
            >
              <input
                type="text"
                className="dp-onb-input"
                value={typedAnswer}
                onChange={(e) => setTypedAnswer(e.target.value)}
                placeholder={t('onboarding.typePlaceholder')}
                disabled={busy}
              />
              <button type="submit" className="dp-onb-btn" disabled={busy || !typedAnswer.trim()}>
                {t('common.send')}
              </button>
            </form>

            {/* Footer actions: Skip (no default, FR-ONB-12) + First-Task Offer after answer #3 (FR-ONB-03) */}
            <div className="dp-onb-footer">
              <button
                type="button"
                className="dp-onb-link"
                disabled={busy}
                onClick={() => sendStep({ action: 'skip', inputChannel: 'tap' })}
              >
                {t('onboarding.skipQuestion')}
              </button>

              {sessionState.can_offer_first_task && (
                <button
                  type="button"
                  className="dp-onb-btn dp-onb-btn--accent"
                  disabled={busy}
                  onClick={() => sendStep({ action: 'finish' })}
                >
                  {t('onboarding.startFirstTask')}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
