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

function inferSelectedLevel(promptData, overrideLevel) {
  if (overrideLevel) return overrideLevel;
  if (!promptData?.already_answered_today) return null;
  if (promptData.current_level) return promptData.current_level;
  const bal = Number(promptData.day_record?.balance_set);
  if (!Number.isFinite(bal)) return null;
  if (bal <= 45) return 'low';
  if (bal <= 85) return 'medium';
  return 'high';
}

/**
 * Pure presentational Morning Check-up surface covering all Check-up screens on
 * the unified v1.0 Today shell:
 *   - 44-check-up-b              (first-open unanswered check-up)
 *   - 44-check-up-answered-b     (same-day re-runnable check-up with balance banner & ring)
 *   - 44-check-up-submitting-b   (in-flight submission: selected card + disabled Setting… button)
 *   - 44-check-up-error-b        (failed save: inline blush-clay error line beneath input)
 *   - 45-check-up-answered-b     (answered confirmation + smaller-day proposal card)
 *   - 46-check-up-two-questions-b (progressive 2-question depth keeping Q1 visible)
 *   - 122-today-arabic-b         (RTL check-up with mixed-direction task preview)
 *
 * Satisfies SRS v1.4 FR-DAY-10..14, FR-ONB-11, FR-ONB-14, FR-LOC-02, FR-LOC-03.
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
  selectedLevelOverride = null,
  answerText = '',
  setAnswerText,
  submitting = false,
  result = null,
  answerSummary = '',
  proposal = null,
  error = '',
  twoQuestionMode = false,
  q1SelectedId = null,
  q2SelectedId = null,
  onSelectQ1,
  onSelectQ2,
  twoQuestionPlanNote = '',
  onSubmitAnswer,
  onConfirmProposal,
  onCancelProposal,
  onDone,
  onCancel,
}) {
  const effectiveDir = dir || direction || 'ltr';
  const isAnsweredToday = Boolean(promptData?.already_answered_today);
  const selectedLevel = inferSelectedLevel(promptData, selectedLevelOverride);
  const currentBalance = promptData?.day_record?.balance_set ?? 70;
  const isBidiPreview = Boolean(topTask?.title && !isAnsweredToday && !submitting && !error && !selectedLevelOverride && !twoQuestionMode && !result);

  const choices = promptData?.choices || [
    { id: 'low', label: t('bubble.energyLow'), hint: t('day.checkupChoiceHintLow'), energy: 35 },
    { id: 'medium', label: t('bubble.energyMedium'), hint: t('day.checkupChoiceHintMedium'), energy: 70 },
    { id: 'high', label: t('bubble.energyHigh'), hint: t('day.checkupChoiceHintHigh'), energy: 100 },
  ];

  const timeChoices = promptData?.time_choices || [
    { id: 'few', label: t('day.timeOptFew') },
    { id: 'medium', label: t('day.timeOptMedium') },
    { id: 'full', label: t('day.timeOptFull') },
  ];

  // ── 46-check-up-two-questions-b ──────────────────────────────────────────
  if (twoQuestionMode && !result) {
    const q1Active = choices.find(c => c.id === (q1SelectedId || selectedLevel || 'medium')) || choices[1];
    const q2Active = timeChoices.find(c => c.id === (q2SelectedId || 'medium')) || timeChoices[1];
    const q2Lower = q2Active?.label ? q2Active.label.charAt(0).toLowerCase() + q2Active.label.slice(1) : '';
    return (
      <div className="dp-checkup-root dp-checkup-root--twoq" dir={effectiveDir} data-screen="46-check-up-two-questions">
        <header className="dp-checkup-header dp-checkup-header--compact">
          <span className="dp-day-kicker">{t('day.checkupShortKicker')}</span>
          <h1 className="dp-day-serif">{t('day.checkupTwoQTitle')}</h1>
          <p className="dp-day-sub">{t('day.checkupTwoQSub')}</p>
        </header>

        <div className="dp-twoq-stack">
          <section className="dp-twoq-card" aria-label={t('day.questionOfTwo', { n: 1 })}>
            <span className="dp-twoq-kicker">{t('day.questionOfTwo', { n: 1 })}</span>
            <h2 className="dp-twoq-heading">{t('day.checkupQ1')}</h2>
            <div className="dp-twoq-chips" role="group" aria-label={t('day.checkupQ1')}>
              {choices.map(c => {
                const active = q1Active?.id === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    className={`dp-twoq-chip${active ? ' is-selected' : ''}`}
                    aria-pressed={active}
                    disabled={submitting}
                    onClick={() => onSelectQ1?.(c.id)}
                  >
                    {c.label}
                  </button>
                );
              })}
            </div>
            {q1Active && (
              <p className="dp-twoq-kept" dir="auto">
                {t('day.checkupQ1Kept', { answer: q1Active.label })}
              </p>
            )}
          </section>

          <section className="dp-twoq-card" aria-label={t('day.questionOfTwo', { n: 2 })}>
            <span className="dp-twoq-kicker">{t('day.questionOfTwo', { n: 2 })}</span>
            <h2 className="dp-twoq-heading">{t('day.checkupQ2')}</h2>
            <div className="dp-twoq-chips" role="group" aria-label={t('day.checkupQ2')}>
              {timeChoices.map(opt => {
                const active = Boolean(q2SelectedId && q2SelectedId === opt.id);
                return (
                  <button
                    key={opt.id}
                    type="button"
                    className={`dp-twoq-chip${active ? ' is-selected' : ''}`}
                    aria-pressed={active}
                    disabled={submitting}
                    onClick={() => onSelectQ2?.(opt.id)}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </section>

          <section className="dp-twoq-card dp-twoq-card--summary" aria-label={t('day.whatThatMeansLabel')}>
            <span className="dp-twoq-kicker">{t('day.whatThatMeansLabel')}</span>
            <p className="dp-twoq-summary-serif" dir="auto">
              {t('day.whatThatMeansSummary', { energy: q1Active?.label || '', time: q2Lower })}
            </p>
            <p className="dp-twoq-summary-body" dir="auto">
              {twoQuestionPlanNote || t('day.whatThatMeansPlanDefault')}
            </p>
          </section>

          <InlineErrorLine message={error} className="dp-twoq-error" />

          <div className="dp-twoq-actions">
            <button
              type="button"
              className="dp-checkup-submit-btn dp-twoq-set-btn"
              disabled={submitting}
              onClick={() => onSubmitAnswer?.({ level: q1Active?.id || 'medium', text: `${q1Active?.label || ''} · ${q2Active?.label || ''}` })}
            >
              {submitting ? t('day.setting') : t('day.setToday')}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ── 45-check-up-answered-b (post-submit summary + smaller-day proposal) ──
  if (result) {
    const balanceVal = result.day_record?.balance_set ?? currentBalance;
    const summaryLine = answerSummary || result.answer_summary || '';
    return (
      <div className="dp-checkup-root dp-checkup-root--result" dir={effectiveDir} data-screen="45-check-up-answered">
        <header className="dp-checkup-header dp-checkup-header--compact">
          <span className="dp-day-kicker">{t('day.checkupShortKicker')}</span>
          <h1 className="dp-day-serif">{t('day.checkupAnsweredTitle')}</h1>
          <p className="dp-day-sub">{t('day.checkupAnsweredSub')}</p>
        </header>

        <div className="dp-res-top-row">
          <div className="dp-res-bubble-slot">
            <DopaPalBubble
              state="done"
              material={orbMaterial}
              paletteId={orbPalette}
              size={78}
              reducedMotion={reducedMotion}
            />
          </div>
          <div className="dp-res-cards-col">
            {summaryLine && (
              <section className="dp-res-card" aria-label={t('day.yourAnswerLabel')}>
                <span className="dp-twoq-kicker">{t('day.yourAnswerLabel')}</span>
                <p className="dp-res-answer-line" dir="auto">{summaryLine}</p>
              </section>
            )}
            <section className="dp-res-card dp-res-card--balance">
              <p className="dp-res-balance-serif" dir="auto">
                {t('day.energyForToday', { balance: balanceVal })}
              </p>
              {result.reply && result.reply !== t('day.energyForToday', { balance: balanceVal }) && (
                <p className="dp-res-reply-line" dir="auto">{result.reply}</p>
              )}
            </section>
          </div>
        </div>

        <InlineErrorLine message={error} className="dp-res-error" />

        {proposal && proposal.proposed_moves?.length > 0 ? (
          <section className="dp-res-proposal-card" aria-label={t('day.proposalLabel')}>
            <span className="dp-twoq-kicker">{t('day.proposalLabel')}</span>
            <h2 className="dp-res-proposal-title" dir="auto">
              {proposal.short_title || t('day.smallerDayShortTitle')}
            </h2>
            <p className="dp-res-proposal-sub" dir="auto">
              {t('day.nothingMovedYet')}
            </p>

            <ul className="dp-res-move-list">
              {proposal.proposed_moves.map(m => (
                <li key={m.task_id} className="dp-res-move-row">
                  <span className="dp-res-move-left">
                    <span className="dp-bidi-auto" dir="auto">{m.title}</span>
                    {(m.duration_label || m.energy_price != null) && (
                      <>
                        {' · '}
                        <span className="dp-bidi-math" dir="auto">
                          {m.duration_label || `${m.energy_price} ${t('common.energy')}`}
                        </span>
                      </>
                    )}
                  </span>
                  <span className="dp-res-move-dest" dir="auto">
                    {m.proposed_date || t('common.tomorrow')}
                  </span>
                </li>
              ))}
            </ul>

            <div className="dp-res-divider" />

            <div className="dp-res-actions">
              <button
                type="button"
                className="dp-res-primary-btn"
                disabled={submitting}
                onClick={onConfirmProposal}
              >
                {t('day.moveTheseTomorrow')}
              </button>
              <button
                type="button"
                className="dp-res-soft-btn"
                disabled={submitting}
                onClick={onCancelProposal}
              >
                {t('day.keepTodayAsIs')}
              </button>
            </div>

            <button
              type="button"
              className="dp-res-link-btn"
              onClick={() => onDone?.()}
            >
              {t('day.goToToday')}
            </button>
          </section>
        ) : (
          <div className="dp-res-solo-action">
            <button
              type="button"
              className="dp-res-primary-btn"
              onClick={() => onDone?.()}
            >
              {t('day.goToToday')}
            </button>
          </div>
        )}
      </div>
    );
  }

  // ── 44-check-up (-b / -answered / -submitting / -error) & 122-today-arabic ──
  const screenId = isBidiPreview
    ? '122-today-arabic'
    : submitting
      ? '44-check-up-submitting'
      : error
        ? '44-check-up-error'
        : isAnsweredToday
          ? '44-check-up-answered'
          : '44-check-up';

  const useUnified44Shell = !isBidiPreview;
  const rootClass = [
    'dp-checkup-root',
    useUnified44Shell ? 'dp-checkup-root--answered' : '',
  ].filter(Boolean).join(' ');

  return (
    <div className={rootClass} dir={effectiveDir} data-screen={screenId}>
      <header className="dp-checkup-header">
        <span className="dp-day-kicker">
          {useUnified44Shell ? t('day.checkupKicker') : t('day.today')}
        </span>
        <div className="dp-checkup-title-row">
          <h1 className="dp-day-serif">{t('day.checkupPageTitle')}</h1>
          {useUnified44Shell && onCancel && (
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
          {useUnified44Shell ? t('day.checkupSubLong') : t('day.checkupPageSub')}
        </p>
      </header>

      <div className={`dp-checkup-hero${useUnified44Shell ? ' dp-checkup-hero--answered' : ''}`}>
        {useUnified44Shell && (
          <div className="dp-checkup-bubble-slot">
            <DopaPalBubble
              state={submitting ? 'thinking' : error ? 'error' : 'idle'}
              material={orbMaterial}
              paletteId={orbPalette}
              size={112}
              reducedMotion={reducedMotion}
            />
          </div>
        )}

        <div className="dp-checkup-hero-copy">
          <h2 className="dp-checkup-question" dir="auto">
            {promptData?.question || (useUnified44Shell ? t('day.checkupAnswerTodayOnly') : t('day.headingDone'))}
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

        {!useUnified44Shell && (
          <div className="dp-checkup-bubble-slot">
            <DopaPalBubble
              state={submitting ? 'thinking' : error ? 'error' : 'idle'}
              material={orbMaterial}
              paletteId={orbPalette}
              size={112}
              reducedMotion={reducedMotion}
            />
          </div>
        )}
      </div>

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
                {useUnified44Shell && choice.hint && (
                  <span className="dp-checkup-choice-hint" dir="auto">{choice.hint}</span>
                )}
              </div>
              {energyVal != null ? (
                <span className="dp-checkup-energy-pill">
                  {energyVal} {t('common.energy')}
                </span>
              ) : (!useUnified44Shell && choice.hint) ? (
                <span className="dp-checkup-choice-hint" dir="auto">{choice.hint}</span>
              ) : null}
            </button>
          );
        })}
      </div>

      {isBidiPreview && topTask?.title && (
        <div className="dp-checkup-bidi-row">
          <span className="dp-checkup-bidi-title dp-bidi-auto" dir="auto">
            {topTask.title}
          </span>
          <span className="dp-checkup-bidi-note" dir="auto">
            {t('day.checkupBidiPreviewNote')}
          </span>
        </div>
      )}

      <div className={`dp-checkup-footer-bar${useUnified44Shell ? ' dp-checkup-footer-bar--wide' : ''}`}>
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
            className={`dp-checkup-submit-btn${submitting ? ' is-submitting' : ''}`}
            disabled={submitting || (!useUnified44Shell && !answerText.trim())}
            onClick={(e) => {
              if (useUnified44Shell && !answerText.trim() && selectedLevel) {
                e.preventDefault();
                const picked = choices.find(c => c.id === selectedLevel);
                onSubmitAnswer?.({ level: selectedLevel, text: picked?.label || '' });
              }
            }}
          >
            {submitting ? t('day.setting') : t('day.setToday')}
          </button>
        </form>

        {!useUnified44Shell && onCancel && (
          <button
            type="button"
            className="dp-quiet-word-btn dp-quiet-word-btn--muted"
            onClick={onCancel}
          >
            {t('day.backToToday')}
          </button>
        )}
      </div>

      <InlineErrorLine message={error} placement="under" className="dp-checkup-error-under" />
    </div>
  );
}

/**
 * Morning Check-up Screen (SRS v1.4 FR-DAY-10..14, 4-today/44..46 & 122).
 */
export default function CheckUpView({ topTask = null, onDone, onCancel }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, dir, direction } = useLanguage();
  const [promptData, setPromptData] = useState(null);
  const [selectedLevel, setSelectedLevel] = useState(null);
  const [answerText, setAnswerText] = useState('');
  const [lastSummary, setLastSummary] = useState('');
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
    if (level) setSelectedLevel(level);
    if (text) setLastSummary(`“${text}”`);
    setSubmitting(true);
    setError('');
    try {
      const res = await api.submitDayCheckup({
        level,
        answerText: text,
        inputMethod: level ? 'tap' : 'text',
      });
      setResult(res);
      if (res?.resize_proposal) {
        setProposal(res.resize_proposal);
      } else {
        setTimeout(() => {
          if (onDone) onDone(res);
        }, 700);
      }
    } catch (err) {
      setError(err?.response?.data?.detail || t('day.checkupSaveError'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!proposal?.proposal_id) return;
    setSubmitting(true);
    setError('');
    try {
      await api.confirmDayResizeProposal(proposal.proposal_id);
      if (onDone) onDone(result);
    } catch (err) {
      setError(err?.response?.data?.detail || t('day.checkupSaveError'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelProposal = async () => {
    if (!proposal?.proposal_id) {
      if (onDone) onDone(result);
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await api.cancelDayResizeProposal(proposal.proposal_id);
      if (onDone) onDone(result);
    } catch {
      if (onDone) onDone(result);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <CheckUpSurface
      t={t}
      dir={dir}
      direction={direction}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      promptData={promptData}
      topTask={topTask}
      selectedLevelOverride={selectedLevel}
      answerText={answerText}
      setAnswerText={setAnswerText}
      submitting={submitting}
      result={result}
      answerSummary={lastSummary}
      proposal={proposal}
      error={error}
      onSubmitAnswer={submitAnswer}
      onConfirmProposal={handleConfirmProposal}
      onCancelProposal={handleCancelProposal}
      onDone={() => onDone?.(result)}
      onCancel={onCancel}
    />
  );
}
