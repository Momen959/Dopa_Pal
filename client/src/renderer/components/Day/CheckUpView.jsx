import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import InlineErrorLine from '../Common/InlineErrorLine';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import './Day.css';

const LEVEL_ENERGY_DEFAULTS = {
  low: 35,
  medium: 70,
  high: 100,
};

function inferSelectedLevel(promptData) {
  if (!promptData?.already_answered_today) return null;
  if (promptData.current_level) return promptData.current_level;
  const bal = Number(promptData.day_record?.balance_set);
  if (!Number.isFinite(bal)) return null;
  if (bal <= 45) return 'low';
  if (bal <= 85) return 'medium';
  return 'high';
}

/**
 * Pure presentational Morning Check-up surface covering:
 *   - 122-today-arabic-b      (first-open RTL check-up + mixed-direction task preview)
 *   - 44-check-up-answered-b  (re-runnable same-day adjustment showing active balance & selection ring)
 *
 * Satisfies SRS v1.4 FR-DAY-10..14, FR-ONB-14, FR-LOC-02, FR-LOC-03.
 */
export function CheckUpSurface({
  t,
  dir,
  direction,
  orbMaterial,
  orbPalette,
  reducedMotion,
  promptData = null,
  topTask = null,
  answerText = '',
  setAnswerText,
  submitting = false,
  result = null,
  proposal = null,
  error = '',
  onSubmitAnswer,
  onConfirmProposal,
  onCancelProposal,
  onDone,
  onCancel,
}) {
  const effectiveDir = dir || direction || 'ltr';
  const isAnsweredToday = Boolean(promptData?.already_answered_today);
  const selectedLevel = inferSelectedLevel(promptData);
  const currentBalance = promptData?.day_record?.balance_set ?? 70;

  const choices = promptData?.choices || [
    { id: 'low', label: t('bubble.energyLow'), hint: t('day.checkupChoiceHintLow'), energy: 35 },
    { id: 'medium', label: t('bubble.energyMedium'), hint: t('day.checkupChoiceHintMedium'), energy: 70 },
    { id: 'high', label: t('bubble.energyHigh'), hint: t('day.checkupChoiceHintHigh'), energy: 100 },
  ];

  const screenId = result
    ? '44-check-up-result'
    : isAnsweredToday
      ? '44-check-up-answered'
      : (effectiveDir === 'rtl' ? '122-today-arabic' : '44-check-up');

  const rootClass = [
    'dp-checkup-root',
    isAnsweredToday && !result ? 'dp-checkup-root--answered' : '',
  ].filter(Boolean).join(' ');

  return (
    <div className={rootClass} dir={effectiveDir} data-screen={screenId}>
      {/* ── Header: Kicker, Title (+ top-end Back to Today on 44-answered), Subtitle ── */}
      <header className="dp-checkup-header">
        <span className="dp-day-kicker">
          {isAnsweredToday ? t('day.checkupKicker') : t('day.today')}
        </span>
        <div className="dp-checkup-title-row">
          <h1 className="dp-day-serif">{t('day.checkupPageTitle')}</h1>
          {isAnsweredToday && onCancel && (
            <button
              type="button"
              className="dp-checkup-back-top"
              onClick={onCancel}
            >
              {t('day.backToToday')}
            </button>
          )}
        </div>
        <p className="dp-day-sub">
          {isAnsweredToday ? t('day.checkupSubLong') : t('day.checkupPageSub')}
        </p>
      </header>

      {!result ? (
        <>
          {/* ── Prompt + Hint (+ current balance pill on 44-answered) paired with 112px <DopaPalBubble /> ── */}
          <div className={`dp-checkup-hero${isAnsweredToday ? ' dp-checkup-hero--answered' : ''}`}>
            {isAnsweredToday && (
              <div className="dp-checkup-bubble-slot">
                <DopaPalBubble
                  state={submitting ? 'thinking' : 'idle'}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  size={112}
                  reducedMotion={reducedMotion}
                />
              </div>
            )}

            <div className="dp-checkup-hero-copy">
              <h2 className="dp-checkup-question" dir="auto">
                {promptData?.question || (isAnsweredToday ? t('day.checkupAnswerTodayOnly') : t('day.headingDone'))}
              </h2>
              <p className="dp-checkup-hint" dir="auto">
                {t('day.checkupPickHint')}
              </p>
              {isAnsweredToday && (
                <div className="dp-checkup-answered-banner" role="status" dir="auto">
                  {t('day.checkupAlreadySet', { balance: currentBalance })}
                </div>
              )}
            </div>

            {!isAnsweredToday && (
              <div className="dp-checkup-bubble-slot">
                <DopaPalBubble
                  state={submitting ? 'thinking' : 'idle'}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  size={112}
                  reducedMotion={reducedMotion}
                />
              </div>
            )}
          </div>

          {/* ── Three Lifted Cream Choice Cards (selection ring on current answer in 44) ── */}
          <div className="dp-checkup-choices" role="group" aria-label={promptData?.question || t('day.headingDone')}>
            {choices.map(choice => {
              const energyVal = choice.energy ?? LEVEL_ENERGY_DEFAULTS[choice.id] ?? null;
              const isSelected = Boolean(selectedLevel && choice.id === selectedLevel);
              return (
                <button
                  key={choice.id}
                  type="button"
                  className={`dp-checkup-choice-card${isSelected ? ' is-selected' : ''}`}
                  aria-pressed={isSelected || undefined}
                  disabled={submitting}
                  onClick={() => onSubmitAnswer?.({ level: choice.id, text: choice.label })}
                >
                  <div className="dp-checkup-choice-top">
                    <span className="dp-checkup-choice-label" dir="auto">{choice.label}</span>
                    {isAnsweredToday && choice.hint && (
                      <span className="dp-checkup-choice-hint" dir="auto">{choice.hint}</span>
                    )}
                  </div>
                  {energyVal != null ? (
                    <span className="dp-checkup-energy-pill">
                      {energyVal} {t('common.energy')}
                    </span>
                  ) : (!isAnsweredToday && choice.hint) ? (
                    <span className="dp-checkup-choice-hint" dir="auto">{choice.hint}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {/* ── Mixed-Direction Task Row Preview (FR-LOC-03 / 122-today-arabic-b.svg) ── */}
          {!isAnsweredToday && topTask?.title && (
            <div className="dp-checkup-bidi-row">
              <span className="dp-checkup-bidi-title dp-bidi-auto" dir="auto">
                {topTask.title}
              </span>
              <span className="dp-checkup-bidi-note" dir="auto">
                {t('day.checkupBidiPreviewNote')}
              </span>
            </div>
          )}

          {/* ── Shared Inline Error Line (124-inline-error-b, never a dialog) ── */}
          <InlineErrorLine message={error} className="dp-checkup-error" />

          {/* ── Typed Answer Always Available (FR-ONB-14 / FR-DAY-11) ── */}
          <div className={`dp-checkup-footer-bar${isAnsweredToday ? ' dp-checkup-footer-bar--wide' : ''}`}>
            <form
              className="dp-checkup-free-row"
              onSubmit={e => {
                e.preventDefault();
                if (answerText.trim()) onSubmitAnswer?.({ text: answerText.trim() });
              }}
            >
              <input
                type="text"
                className="dp-free-input"
                dir="auto"
                placeholder={t('day.checkupInputPlaceholder')}
                value={answerText}
                disabled={submitting}
                onChange={e => setAnswerText?.(e.target.value)}
              />
              <button
                type="submit"
                className="dp-checkup-submit-btn"
                disabled={submitting || (!isAnsweredToday && !answerText.trim())}
                onClick={(e) => {
                  if (isAnsweredToday && !answerText.trim() && selectedLevel) {
                    e.preventDefault();
                    const picked = choices.find(c => c.id === selectedLevel);
                    onSubmitAnswer?.({ level: selectedLevel, text: picked?.label || '' });
                  }
                }}
              >
                {submitting ? t('day.setting') : t('day.setToday')}
              </button>
            </form>

            {!isAnsweredToday && onCancel && (
              <button
                type="button"
                className="dp-quiet-word-btn dp-quiet-word-btn--muted"
                onClick={onCancel}
              >
                {t('day.backToToday')}
              </button>
            )}
          </div>
        </>
      ) : (
        <div className="dp-checkup-answered">
          <div className="dp-checkup-hero">
            <div className="dp-checkup-hero-copy">
              <h2 className="dp-checkup-question" dir="auto">
                {t('day.energyForToday', { balance: result.day_record?.balance_set })}
              </h2>
              <p className="dp-checkup-hint" dir="auto">{result.reply}</p>
            </div>
            <div className="dp-checkup-bubble-slot">
              <DopaPalBubble
                state="done"
                material={orbMaterial}
                paletteId={orbPalette}
                size={112}
                reducedMotion={reducedMotion}
              />
            </div>
          </div>

          <InlineErrorLine message={error} className="dp-checkup-error" />

          {proposal && proposal.proposed_moves?.length > 0 ? (
            <section className="dp-proposal-card">
              <div className="dp-proposal-copy">
                <h2 className="dp-proposal-title" dir="auto">
                  {proposal.reason || t('day.smallerDayTitle')}
                </h2>
                <p className="dp-checkup-hint" dir="auto">{t('day.nothingMovedYet')}</p>
                <ul className="dp-proposal-list">
                  {proposal.proposed_moves.map(m => (
                    <li key={m.task_id} className="dp-proposal-row" dir="auto">
                      <span className="dp-bidi-auto">{m.title}</span>
                      {' · '}
                      <span>{m.energy_price} {t('common.energy')}</span>
                      {' → '}
                      <span>{m.proposed_date}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="dp-proposal-actions">
                <button
                  type="button"
                  className="dp-proposal-keep-btn"
                  disabled={submitting}
                  onClick={onCancelProposal}
                >
                  {t('day.keepTodayAsIs')}
                </button>
                <button
                  type="button"
                  className="dp-proposal-apply-btn"
                  disabled={submitting}
                  onClick={onConfirmProposal}
                >
                  {t('day.moveTheseTomorrow')}
                </button>
              </div>
            </section>
          ) : (
            <div>
              <button
                type="button"
                className="dp-proposal-apply-btn"
                onClick={() => onDone?.()}
              >
                {t('day.goToToday')}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * Morning Check-up Screen (SRS v1.4 FR-DAY-10..14, 4-today/122-today-arabic-b.svg & 44-check-up-answered-b.svg).
 *
 * - Re-runnable on the same day as a correction (never refused).
 * - Low energy proposes a smaller day and shows what would move before moving anything.
 */
export default function CheckUpView({ topTask = null, onDone, onCancel }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, dir, direction } = useLanguage();
  const [promptData, setPromptData] = useState(null);
  const [answerText, setAnswerText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getDayCheckup()
      .then(data => {
        setPromptData(data);
        setError('');
        if (data?.pending_resize_proposal) setProposal(data.pending_resize_proposal);
      })
      .catch(() => setError(t('day.checkupLoadError')));
  }, [t]);

  const submitAnswer = async ({ level = null, text = null }) => {
    setSubmitting(true);
    setError('');
    try {
      const res = await api.submitDayCheckup({
        level,
        answerText: text,
        useLlm: true,
      });
      setResult(res);
      setProposal(res?.resize_proposal || null);
    } catch (err) {
      setError(err?.response?.data?.detail || t('day.checkupSaveError'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    setError('');
    try {
      await api.confirmDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError(t('day.todayActionError'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    setError('');
    try {
      await api.cancelDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError(t('day.todayActionError'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <CheckUpSurface
      t={t}
      dir={dir || direction}
      direction={direction}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      promptData={promptData}
      topTask={topTask}
      answerText={answerText}
      setAnswerText={setAnswerText}
      submitting={submitting}
      result={result}
      proposal={proposal}
      error={error}
      onSubmitAnswer={submitAnswer}
      onConfirmProposal={handleConfirmProposal}
      onCancelProposal={handleCancelProposal}
      onDone={onDone}
      onCancel={onCancel}
    />
  );
}
