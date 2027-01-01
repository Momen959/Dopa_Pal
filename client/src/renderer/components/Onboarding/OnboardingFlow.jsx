import React, { useEffect, useMemo, useRef, useState } from 'react';
import DopaPalBubble from '../Bubble/DopaPalBubble';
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
 * Pure presentational card surface for 1-first-run Batch 2 screens (08..11):
 *   - 08-onboarding-language-b
 *   - 09-onboarding-choices-b
 *   - 10-onboarding-not-understood-b
 *   - 11-onboarding-model-unavailable-b
 */
export function OnboardingCardSurface({
  t,
  dir,
  orbMaterial,
  orbPalette,
  reducedMotion,
  isLocal = false,
  voiceActive = true,
  onToggleVoice,
  listening = false,
  busy = false,
  stepNumber = 1,
  totalQuestions = 6,
  question,
  orderedLanguages = [],
  selectedChoiceId = null,
  statusMsg = '',
  modelUnavailable = false,
  typedAnswer = '',
  setTypedAnswer,
  canOfferFirstTask = false,
  onRepeat,
  onVoiceCapture,
  onSelectLanguage,
  onSelectChoice,
  onSubmitTyped,
  onSkip,
  onFinishFirstTask,
  onRetryModel,
}) {
  const isLangQ = Boolean(question?.is_language_picker);
  const screenId = isLangQ
    ? '08-onboarding-language'
    : modelUnavailable
      ? '11-onboarding-model-unavailable'
      : statusMsg
        ? '10-onboarding-not-understood'
        : '09-onboarding-choices';

  const effectiveVoiceOn = voiceActive && !modelUnavailable;
  const primaryPrompt =
    isLangQ && (question?.language === 'en' || !question?.prompt)
      ? LOCALE_META.ar.questionPrompt
      : (question?.prompt || LOCALE_META.ar.questionPrompt);
  const primaryDir = isLangQ && question?.language === 'en' ? 'rtl' : dir;

  return (
    <div className="dp-onb-shell" dir={dir} data-screen={screenId}>
      <div className="dp-onb-wordmark">DopaPal</div>

      <div className={`dp-onb-card${isLangQ ? ' dp-onb-card--language' : ''}`}>
        {isLangQ ? (
          <>
            {/* 08-onboarding-language-b top header: centered bubble, Voice: On top-right, 1 / 6 below bubble */}
            <div className="dp-onb-top dp-onb-top--lang">
              <button
                type="button"
                className={`dp-onb-voice-pill dp-onb-voice-pill--sm dp-onb-top-voice-abs${effectiveVoiceOn ? '' : ' is-off'}`}
                onClick={onToggleVoice}
              >
                {effectiveVoiceOn ? t('onboarding.voiceOn') : t('onboarding.voiceOff')}
              </button>
              <div className="dp-onb-bubble-center">
                <DopaPalBubble
                  state={listening ? 'listening' : busy ? 'thinking' : 'idle'}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  size={96}
                  reducedMotion={reducedMotion}
                />
              </div>
              <span className="dp-onb-counter-pill dp-onb-counter-pill--sm" dir="ltr">
                {stepNumber} / {totalQuestions}
              </span>
            </div>

            <h1 className="dp-onb-lang-title" dir={primaryDir}>{primaryPrompt}</h1>
            <p className="dp-onb-lang-sub" dir="ltr">{LOCALE_META.en.questionPrompt}</p>

            <div className="dp-onb-inline-actions">
              <button
                type="button"
                className="dp-onb-action-link"
                disabled={busy}
                onClick={onRepeat}
              >
                {t('onboarding.repeatQuestion')}
              </button>
              <button
                type="button"
                className="dp-onb-action-link"
                disabled={busy || listening}
                onClick={onVoiceCapture}
              >
                {listening ? t('onboarding.listening') : t('onboarding.answerByVoice')}
              </button>
            </div>

            {statusMsg && <div className="dp-onb-feedback-line">{statusMsg}</div>}

            <div className="dp-onb-lang-grid">
              {orderedLanguages.map((option) => {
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
                return (
                  <button
                    key={option.code}
                    type="button"
                    className="dp-onb-lang-cell"
                    title={fullDesc}
                    aria-label={`${option.native} (${option.label}) — ${fullDesc}`}
                    disabled={busy}
                    onClick={() => onSelectLanguage?.(option.code)}
                  >
                    <span className="dp-onb-lang-native" dir={option.dir}>{option.native}</span>
                    <span className="dp-onb-lang-bottom">
                      <span className="dp-onb-lang-en" dir="ltr">
                        {option.code === 'en' ? '' : option.label}
                      </span>
                      <span className="dp-onb-lang-badge">{badgeText}</span>
                    </span>
                  </button>
                );
              })}
            </div>

            <p className="dp-onb-footnote">
              {isLocal ? t('onboarding.localBadge') : t('locale.ttsUnifiedNote')}
            </p>
          </>
        ) : (
          <>
            {/* 09 / 10 / 11 top bar: 1 / 6 left, centered 96px bubble, VOICE: ON/OFF right */}
            <div className="dp-onb-top">
              <span className="dp-onb-counter-pill" dir="ltr">
                {stepNumber} / {totalQuestions}
              </span>
              <div className="dp-onb-bubble-center">
                <DopaPalBubble
                  state={listening ? 'listening' : busy ? 'thinking' : 'idle'}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  size={96}
                  reducedMotion={reducedMotion}
                />
              </div>
              <button
                type="button"
                className={`dp-onb-voice-pill${effectiveVoiceOn ? '' : ' is-off'}`}
                onClick={onToggleVoice}
              >
                {effectiveVoiceOn ? t('onboarding.voiceOn') : t('onboarding.voiceOff')}
              </button>
            </div>

            <h1 className="dp-onb-question" dir="auto">{question?.prompt}</h1>

            {/* 2-3 tappable radio choice cards (FR-ONB-14) */}
            <div className="dp-onb-choices" role="radiogroup" aria-label={question?.prompt}>
              {(question?.choices || []).map((ch) => {
                const isSelected = selectedChoiceId === ch.choice_id;
                return (
                  <button
                    key={ch.choice_id}
                    type="button"
                    role="radio"
                    aria-checked={isSelected}
                    className={`dp-onb-choice-card${isSelected ? ' is-selected' : ''}`}
                    disabled={busy}
                    onClick={() => onSelectChoice?.(ch.choice_id)}
                  >
                    <span className="dp-onb-radio" aria-hidden="true">
                      {isSelected && <span className="dp-onb-radio-dot" />}
                    </span>
                    <span className="dp-onb-choice-text">
                      <span className="dp-onb-choice-label" dir="auto">{ch.label}</span>
                      {ch.description && (
                        <span className="dp-onb-choice-sub" dir="auto">{ch.description}</span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* 10 Not-understood inline clay italic feedback */}
            {!modelUnavailable && statusMsg && (
              <p className="dp-onb-feedback-line" role="status">{statusMsg}</p>
            )}

            {/* 11 Model-unavailable amber notice */}
            {modelUnavailable && (
              <div className="dp-onb-model-notice" role="status">
                <span className="dp-onb-model-notice-title">
                  {t('onboarding.modelUnavailableTitle')}
                </span>
                <span className="dp-onb-model-notice-sub">
                  {t('onboarding.modelUnavailableSub')}
                </span>
              </div>
            )}

            {/* Typed answer always available without ending voice path (FR-ONB-13, FR-ONB-14) */}
            <form
              className="dp-onb-type-row"
              onSubmit={(e) => {
                e.preventDefault();
                if (!typedAnswer.trim()) return;
                onSubmitTyped?.(typedAnswer.trim());
              }}
            >
              <input
                type="text"
                className="dp-onb-input"
                value={typedAnswer}
                onChange={(e) => setTypedAnswer?.(e.target.value)}
                placeholder={t('onboarding.typePlaceholder')}
                disabled={busy}
              />
              {typedAnswer.trim() && (
                <button type="submit" className="dp-onb-send-btn" disabled={busy}>
                  {t('common.send')}
                </button>
              )}
            </form>

            {/* Footer: Skip (no default, FR-ONB-12) + First-task offer (FR-ONB-03) or Try again (11) */}
            <div className="dp-onb-footer">
              <button
                type="button"
                className="dp-onb-skip-link"
                disabled={busy}
                onClick={onSkip}
              >
                {t('onboarding.skipQuestion')}
              </button>

              {modelUnavailable ? (
                <button
                  type="button"
                  className="dp-onb-offer-link"
                  disabled={busy}
                  onClick={onRetryModel}
                >
                  {t('onboarding.tryAgain')}
                </button>
              ) : (
                canOfferFirstTask && (
                  <button
                    type="button"
                    className="dp-onb-offer-link"
                    disabled={busy}
                    onClick={onFinishFirstTask}
                  >
                    {t('onboarding.startFirstTask')}
                  </button>
                )
              )}
            </div>

            <p className="dp-onb-footnote">{t('onboarding.footnote')}</p>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * Flow 7b Part 2 + Flow 7c Part 3 + Flow 8 Phase 3 (08..11) — Voice-First Resumable Onboarding
 * (FR-ONB-01..18, FR-LOC-01..11, AC-ACC-07, AC-ACC-08, AC-ACC-10, AC-ACC-11).
 *
 * Presentation only in Flow 8: keeps all server/local onboarding endpoints, encrypted `.dpdb`
 * persistence, voice TTS/STT, skip, repeat, and offline scripted fallback behavior intact.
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
  const [modelUnavailable, setModelUnavailable] = useState(false);
  const audioRef = useRef(null);

  const orderedLanguages = useMemo(
    () => orderLanguagesForPicker(detectedLocale),
    [detectedLocale]
  );

  const speakQuestion = async (promptText, targetLang) => {
    if (!voiceActive || modelUnavailable || !promptText) return;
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

  const loadSession = async () => {
    setLoading(true);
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
      setSessionState(res);
      setModelUnavailable(Boolean(res?.model_unavailable));
      if (res?.current_question?.prompt && !res?.model_unavailable) {
        speakQuestion(res.current_question.prompt, res.voice?.language || detectedLocale);
      }
    } catch (err) {
      setModelUnavailable(true);
      setStatusMsg(err?.response?.data?.detail || t('onboarding.opening'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSession();
    return () => {
      if (audioRef.current) audioRef.current.pause();
    };
  }, [isLocal, detectedLocale]);

  const finishLocalAndPersist = async (finalLang, allUpdates) => {
    if (window.electronAPI?.localStoreWrite && account?.account_id) {
      try {
        const existing = (await window.electronAPI.localStoreRead?.(account.account_id)) || { tables: {} };
        const profileRows = Array.isArray(existing?.tables?.profile_fields) ? [...existing.tables.profile_fields] : [];
        const nowIso = new Date().toISOString();
        for (const upd of allUpdates) {
          const provUntil = upd.provisional_days
            ? new Date(Date.now() + upd.provisional_days * 86400 * 1000).toISOString()
            : null;
          const idx = profileRows.findIndex((r) => r.facet === upd.facet);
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
          input_mode: voiceActive && !modelUnavailable ? 'voice' : 'text',
        });
        setLocalAnswers(res.answers_so_far || {});
        setLocalSkipped(res.skipped_questions || []);
        setLocalRepeats(res.repeat_counts || {});
        const mergedUpdates = [...localProfileUpdates, ...(res.profile_updates || [])];
        setLocalProfileUpdates(mergedUpdates);
        setSessionState(res);
        setModelUnavailable(Boolean(res?.model_unavailable));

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
        setModelUnavailable(Boolean(res?.model_unavailable));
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
      } else if (res.understood === false) {
        setStatusMsg(t('onboarding.notUnderstoodFallback'));
      }
      if (res.current_question?.prompt && !res.model_unavailable) {
        speakQuestion(res.current_question.prompt, res.voice?.language || res.language);
      }
    } catch (err) {
      setModelUnavailable(true);
      setStatusMsg(err?.response?.data?.detail || t('onboarding.modelUnavailableTitle'));
    } finally {
      setBusy(false);
    }
  };

  const handleVoiceCapture = () => {
    if (modelUnavailable) {
      setStatusMsg(t('onboarding.modelUnavailableSub'));
      return;
    }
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
        <div className="dp-onb-wordmark">DopaPal</div>
        <div className="dp-onb-card dp-onb-card--loading">
          <DopaPalBubble state="thinking" material={orbMaterial} paletteId={orbPalette} size={86} reducedMotion={reducedMotion} />
          <p className="dp-onb-footnote" style={{ paddingTop: 0, margin: 0 }}>{t('onboarding.opening')}</p>
        </div>
      </div>
    );
  }

  const q = sessionState.current_question;
  const activeDir = sessionState.direction || textDirectionForLocale(sessionState.language || lang);

  return (
    <OnboardingCardSurface
      t={t}
      dir={activeDir}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      isLocal={isLocal}
      voiceActive={voiceActive}
      onToggleVoice={() => {
        if (modelUnavailable) {
          setStatusMsg(t('onboarding.modelUnavailableSub'));
          return;
        }
        setVoiceActive((v) => !v);
      }}
      listening={listening}
      busy={busy}
      stepNumber={Math.min((sessionState.cursor || 0) + 1, sessionState.total_questions || 6)}
      totalQuestions={sessionState.total_questions || 6}
      question={q}
      orderedLanguages={orderedLanguages}
      statusMsg={statusMsg}
      modelUnavailable={modelUnavailable}
      typedAnswer={typedAnswer}
      setTypedAnswer={setTypedAnswer}
      canOfferFirstTask={Boolean(sessionState.can_offer_first_task)}
      onRepeat={() => sendStep({ action: 'repeat' })}
      onVoiceCapture={handleVoiceCapture}
      onSelectLanguage={(code) => sendStep({ action: 'answer', choiceId: code, inputChannel: 'tap' })}
      onSelectChoice={(choiceId) => sendStep({ action: 'answer', choiceId, inputChannel: 'tap' })}
      onSubmitTyped={(txt) => sendStep({ action: 'answer', text: txt, inputChannel: 'text' })}
      onSkip={() => sendStep({ action: 'skip', inputChannel: 'tap' })}
      onFinishFirstTask={() => sendStep({ action: 'finish' })}
      onRetryModel={() => {
        setModelUnavailable(false);
        setStatusMsg('');
        loadSession();
      }}
    />
  );
}
