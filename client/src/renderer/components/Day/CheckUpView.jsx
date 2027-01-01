import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import './Day.css';

const LEVEL_ENERGY_DEFAULTS = {
  low: 35,
  medium: 70,
  high: 100,
};

/**
 * Pure presentational Morning Check-up surface (4-today/122-today-arabic-b.svg;
 * SRS v1.4 FR-DAY-10..14, FR-LOC-02, FR-LOC-03).
 *
 * - Logical CSS mirrors automatically across LTR and RTL (ar, fa, ur).
 * - Uses the Phase 2C geometric-morph <DopaPalBubble /> (replaces legacy DopaPalOrb).
 * - Three lifted cream choice cards carrying energy-budget pills (35 / 70 / 100).
 * - Mixed-direction top-task row preserves user task script & direction (FR-LOC-03).
 * - Always keeps free-text answer available (FR-ONB-14 / FR-DAY-11).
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
  const choices = promptData?.choices || [
    { id: 'low', label: t('bubble.energyLow'), hint: t('bubble.energyLowDesc'), energy: 35 },
    { id: 'medium', label: t('bubble.energyMedium'), hint: t('bubble.energyMediumDesc'), energy: 70 },
    { id: 'high', label: t('bubble.energyHigh'), hint: t('bubble.energyHighDesc'), energy: 100 },
  ];

  const screenId = result
    ? '44-check-up-answered'
    : (effectiveDir === 'rtl' ? '122-today-arabic' : '44-check-up');

  return (
    <div className="dp-checkup-root" dir={effectiveDir} data-screen={screenId}>
      {/* ── Header: Kicker, Title, Subtitle (122-today-arabic-b.svg y=44..114) ── */}
      <header className="dp-checkup-header">
        <span className="dp-day-kicker">{t('day.today')}</span>
        <h1 className="dp-day-serif">{t('day.checkupPageTitle')}</h1>
        <p className="dp-day-sub">{t('day.checkupPageSub')}</p>
      </header>

      {!result ? (
        <>
          {/* ── Prompt + Hint paired with 112px <DopaPalBubble /> on inline-end ── */}
          <div className="dp-checkup-hero">
            <div className="dp-checkup-hero-copy">
              <h2 className="dp-checkup-question" dir="auto">
                {promptData?.question || t('day.headingDone')}
              </h2>
              <p className="dp-checkup-hint" dir="auto">
                {promptData?.already_answered_today
                  ? t('day.checkupAlreadySet', { balance: promptData.day_record?.balance_set })
                  : t('day.checkupPickHint')}
              </p>
            </div>
            <div className="dp-checkup-bubble-slot">
              <DopaPalBubble
                state={submitting ? 'thinking' : 'idle'}
                material={orbMaterial}
                paletteId={orbPalette}
                size={112}
                reducedMotion={reducedMotion}
              />
            </div>
          </div>

          {/* ── Three Lifted Cream Choice Cards (236x110, rx 12, energy pill) ── */}
          <div className="dp-checkup-choices" role="group" aria-label={promptData?.question || t('day.headingDone')}>
            {choices.map(choice => {
              const energyVal = choice.energy ?? LEVEL_ENERGY_DEFAULTS[choice.id] ?? null;
              return (
                <button
                  key={choice.id}
                  type="button"
                  className="dp-checkup-choice-card"
                  disabled={submitting}
                  onClick={() => onSubmitAnswer?.({ level: choice.id, text: choice.label })}
                >
                  <span className="dp-checkup-choice-label" dir="auto">{choice.label}</span>
                  {energyVal != null ? (
                    <span className="dp-checkup-energy-pill">
                      {energyVal} {t('common.energy')}
                    </span>
                  ) : choice.hint ? (
                    <span className="dp-checkup-choice-hint" dir="auto">{choice.hint}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {/* ── Mixed-Direction Task Row Preview (FR-LOC-03 / 122-today-arabic-b.svg) ── */}
          {topTask?.title && (
            <div className="dp-checkup-bidi-row">
              <span className="dp-checkup-bidi-title dp-bidi-auto" dir="auto">
                {topTask.title}
              </span>
              <span className="dp-checkup-bidi-note" dir="auto">
                {t('day.checkupBidiPreviewNote')}
              </span>
            </div>
          )}

          {/* ── Typed Answer Always Available (FR-ONB-14 / FR-DAY-11) ── */}
          <div className="dp-checkup-footer-bar">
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
                className="dp-btn-plum"
                disabled={submitting || !answerText.trim()}
              >
                {submitting ? t('day.setting') : t('day.setToday')}
              </button>
            </form>

            {onCancel && (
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

      {error && <p className="dp-draft-clay">{error}</p>}
    </div>
  );
}

/**
 * Morning Check-up Screen (SRS v1.4 FR-DAY-10..14, 4-today/122-today-arabic-b.svg).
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
        if (data?.pending_resize_proposal) setProposal(data.pending_resize_proposal);
      })
      .catch(() => setError('Could not reach the day check-up right now.'));
  }, []);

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
      setError(err?.response?.data?.detail || 'Could not save check-up.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    try {
      await api.confirmDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError('Could not apply proposed day resize.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelProposal = async () => {
    if (!proposal?.id) return;
    setSubmitting(true);
    try {
      await api.cancelDayResizeProposal(proposal.id);
      setProposal(null);
      if (onDone) onDone();
    } catch {
      setError('Could not cancel resize proposal.');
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
