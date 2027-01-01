import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import InlineErrorLine from '../Common/InlineErrorLine';
import CheckUpView from './CheckUpView';
import CloseOutView from './CloseOutView';
import HardDeadlineBanner from './HardDeadlineBanner';
import './Day.css';

function formatShortDeadline(iso, locale, t, dueTodayFlag) {
  if (dueTodayFlag) return t('day.dueToday');
  if (!iso) return t('day.noDeadline');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return t('day.noDeadline');
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return t('day.dueToday');
  const bcp47 = LOCALE_META[locale]?.bcp47 || undefined;
  return d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
}

/**
 * Energy cost ramp bands (Flow 8 §2A #5 — confirmed):
 *   >= 20  -> tier 4 (var(--color-energy-tier-4-bg) / var(--color-energy-tier-4-fg))
 *   15..19 -> tier 3 (var(--color-energy-tier-3-bg) / var(--color-energy-tier-3-fg))
 *   8..14  -> tier 2 (var(--color-energy-tier-2-bg) / var(--color-energy-tier-2-fg))
 *   < 8    -> tier 1 (var(--color-energy-tier-1-bg) / var(--color-energy-tier-1-fg))
 */
function energyTierClass(price) {
  const n = Number(price || 0);
  if (n >= 20) return 'dp-energy-chip--t4';
  if (n >= 15) return 'dp-energy-chip--t3';
  if (n >= 8) return 'dp-energy-chip--t2';
  return 'dp-energy-chip--t1';
}

/**
 * Isolates the left-to-right arithmetic equation inside localized scratch-note
 * lines across all 11 languages (including RTL ar, fa, ur) so `70 − 56 = 14`
 * never flips to `14 = 56 − 70` (FR-LOC-03).
 */
function renderScratchLeftLine(text, balance, planned, left) {
  const fullEq = `${balance} − ${planned} = ${left}`;
  if (text.startsWith(fullEq)) {
    return (
      <>
        <span className="dp-bidi-math" dir="ltr">{fullEq}</span>
        {text.slice(fullEq.length)}
      </>
    );
  }
  const eqPrefix = `${balance} − ${planned} =`;
  if (text.startsWith(eqPrefix)) {
    return (
      <>
        <span className="dp-bidi-math" dir="ltr">{eqPrefix}</span>
        {text.slice(eqPrefix.length)}
      </>
    );
  }
  return text;
}

/**
 * Pure presentational Today surface covering:
 *   - 37-today-b             (populated Today)
 *   - 37-today-arabic-b      (populated Today mirrored RTL)
 *   - 38-today-loading-b     (balance card + centered loading message + 3 dots)
 *   - 39-today-empty-b       (0% planned bar + empty scratch note + lifted empty card)
 *   - 41-today-smaller-day-b (804x108 lifted smaller-day proposal card above columns)
 *
 * Satisfies SRS FR-DAY-01..22, FR-LOC-03, FR-INT-03..07, FR-SYN-11.
 */
export function TodayViewSurface({
  t,
  tp,
  lang,
  direction,
  orbMaterial,
  orbPalette,
  reducedMotion,
  dayData = null,
  loading = false,
  weightsOpen = false,
  setWeightsOpen,
  localWeights = { urgency: 0.35, feasibility: 0.40, effort: 0.15, interest: 0.10 },
  setLocalWeights,
  onCommitWeights,
  completingTaskId = null,
  setCompletingTaskId,
  actualCostInput = '',
  setActualCostInput,
  onCompleteTask,
  busy = false,
  focusOn = false,
  onToggleFocusMode,
  hardInterrupt = null,
  onActInterrupt,
  syncSummary = null,
  onOpenSyncQueue,
  onOpenAddModal,
  onOpenAssistant,
  onOpenCheckup,
  onOpenCloseout,
  onConfirmProposal,
  onCancelProposal,
  actionError = '',
}) {
  const balanceSet = dayData?.balance_set ?? 70;
  const balanceRemaining = dayData?.balance_remaining ?? balanceSet;
  const rankedTasks = dayData?.ranked_tasks || [];
  const visibleTasks = rankedTasks.slice(0, 7);
  const arith = dayData?.arithmetic_preview;
  const checkupAnswer = dayData?.day_record?.checkup_answers?.latest_answer;
  const checkupDone = dayData?.day_record?.checkup_status === 'done';
  const pendingProposal = dayData?.pending_resize_proposal;

  const isLoading = Boolean(loading);
  const hasProposal = !isLoading && Boolean(pendingProposal && pendingProposal.proposed_moves?.length > 0);
  const isEmpty = !isLoading && !hasProposal && visibleTasks.length === 0;
  const isWeightsOpen = !isLoading && !isEmpty && !hasProposal && Boolean(weightsOpen);
  const isActualCostOpen = !isLoading && !isEmpty && !hasProposal && completingTaskId != null;

  const screenId = isLoading
    ? '38-today-loading'
    : hasProposal
      ? '41-today-smaller-day'
      : isEmpty
        ? '39-today-empty'
        : isActualCostOpen
          ? '43-today-actual-cost'
          : isWeightsOpen
            ? '42-today-weights'
            : (direction === 'rtl' ? '37-today-rtl' : '37-today');

  const prices = visibleTasks.map(item => Number(item.energy_price || 0)).filter(n => n > 0);
  const plannedTotal = prices.reduce((acc, n) => acc + n, 0);
  const spareAfterPlanned = balanceRemaining - plannedTotal;

  // Empty list has 0 planned energy -> 0% yellow bar (39-today-empty-b.svg).
  const barPct = balanceSet > 0 && plannedTotal > 0
    ? Math.max(0, Math.min(100, Math.round((plannedTotal / balanceSet) * 100)))
    : 0;

  const sumExpr = prices.length > 0 ? `${prices.join(' + ')} = ${plannedTotal}` : '';
  const afterTop = arith
    ? arith.after_top_remaining
    : (visibleTasks[0] ? balanceRemaining - Number(visibleTasks[0].energy_price || 0) : balanceRemaining);

  const rootModClass = [
    'dp-day-root',
    isLoading ? 'dp-day-root--loading' : '',
    isEmpty ? 'dp-day-root--empty' : '',
    hasProposal ? 'dp-day-root--proposal' : '',
    isWeightsOpen ? 'dp-day-root--weights' : '',
    isActualCostOpen ? 'dp-day-root--actual-cost' : '',
  ].filter(Boolean).join(' ');

  return (
    <div className={rootModClass} dir={direction} data-screen={screenId}>
      {/* ── Header: Kicker, Fraunces 30 Italic Title (normal in RTL), Sub + Quiet Actions ── */}
      <header className="dp-day-header">
        <span className="dp-day-kicker">{t('day.today')}</span>
        <h1 className="dp-day-serif">
          {checkupDone ? t('day.headingQuestion') : t('day.headingOpen')}
        </h1>
        <div className="dp-day-subrow">
          <p className="dp-day-sub" dir="auto">
            {checkupAnswer
              ? t('day.answerSummary', { answer: checkupAnswer, balance: balanceSet })
              : t('day.noCheckupYet')}
          </p>
          <div className="dp-day-quiet-bar">
            <div className="dp-day-quiet-group">
              <button
                type="button"
                className="dp-quiet-word-btn"
                onClick={onOpenCheckup}
              >
                {checkupDone ? t('day.adjustCheckup') : t('day.morningCheckup')}
              </button>
              <span className="dp-quiet-dot" aria-hidden="true">·</span>
              <button
                type="button"
                className="dp-quiet-word-btn"
                disabled={busy}
                onClick={onToggleFocusMode}
              >
                {focusOn ? t('day.focusModeOn') : t('day.focusModeOff')}
              </button>
            </div>
            <button
              type="button"
              className="dp-quiet-word-btn dp-quiet-word-btn--muted"
              onClick={onOpenCloseout}
            >
              {t('day.closeDay')}
            </button>
          </div>
        </div>
      </header>

      {/* ── Shared Inline Error Line (124-inline-error-b, never a dialog) ── */}
      <InlineErrorLine message={actionError} className="dp-day-inline-error" />

      {/* ── Delivered Hard-Deadline Interrupt (40-hard-deadline-banner-b; FR-INT-03..07) ── */}
      {hardInterrupt && !focusOn && !isLoading && (
        <HardDeadlineBanner
          title={hardInterrupt.title}
          message={hardInterrupt.message}
          busy={busy}
          onStartNow={() => onActInterrupt?.(hardInterrupt.event_id, 'start_now')}
          onMove={() => onActInterrupt?.(hardInterrupt.event_id, 'move')}
        />
      )}

      {/* ── Quiet pre-open Sync Queue strip (FR-SYN-11, zero sidebar badge) ── */}
      {!isLoading && syncSummary && (syncSummary.total_count > 0 || syncSummary.failure_count > 0) && onOpenSyncQueue && (
        <div className="dp-today-sync-strip">
          <span>
            {t('day.syncQueueStrip', { itemsPhrase: tp('plural.items', syncSummary.total_count) })}
            {syncSummary.failure_count > 0 ? t('day.serviceNeedsAttention', { count: syncSummary.failure_count }) : ''}
          </span>
          <button type="button" className="dp-quiet-word-btn dp-quiet-word-btn--action" onClick={onOpenSyncQueue}>
            {t('day.openQueue')}
          </button>
        </div>
      )}

      {/* ── Pending Smaller-Day Proposal Card (41-today-smaller-day-b; FR-DAY-12) ── */}
      {hasProposal && (
        <section className="dp-proposal-card" aria-label={pendingProposal.reason || t('day.smallerDayTitle')}>
          <div className="dp-proposal-copy">
            <h2 className="dp-proposal-title" dir="auto">
              {pendingProposal.reason || t('day.smallerDayTitle')}
            </h2>
            <ul className="dp-proposal-list">
              {pendingProposal.proposed_moves.map(m => (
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
              disabled={busy}
              onClick={() => onCancelProposal?.(pendingProposal.id)}
            >
              {t('day.keepTodayAsIs')}
            </button>
            <button
              type="button"
              className="dp-proposal-apply-btn"
              disabled={busy}
              onClick={() => onConfirmProposal?.(pendingProposal.id)}
            >
              {t('day.applySmallerDay')}
            </button>
          </div>
        </section>
      )}

      {/* ── Two-Column Body (300px Left + 476px Right at 1100px) ── */}
      <div className="dp-day-grid">
        {/* Left: Balance Card + Scratch Note (when not loading) + Ranking Weights (populated non-proposal) */}
        <div className="dp-day-left">
          <section className="dp-balance-card" aria-label={t('day.todaysBalance')}>
            <span className="dp-balance-kicker">{t('day.todaysBalance')}</span>
            <span className="dp-balance-num">{balanceRemaining}</span>
            <span className="dp-balance-of">{t('day.ofEnergyMorning', { balance: balanceSet })}</span>
            <div
              className="dp-balance-well"
              role="progressbar"
              aria-valuenow={plannedTotal}
              aria-valuemax={balanceSet}
            >
              <div className="dp-balance-fill" style={{ width: `${barPct}%` }} />
            </div>
            <p className="dp-balance-caption" dir="auto">
              {isEmpty
                ? t('day.balanceEmptyCaption')
                : balanceRemaining <= 0
                  ? t('day.balanceSpentCaption')
                  : arith
                    ? (arith.fits_top
                      ? t('day.fitsTopCaption', { title: arith.top_task_title, price: arith.top_task_price })
                      : t('day.overTopCaption', { title: arith.top_task_title, price: arith.top_task_price }))
                    : t('day.affordableCountCaption', { itemsPhrase: tp('plural.items', dayData?.affordable_count ?? 0) })}
            </p>
            <p className="dp-balance-spare">
              {t('day.balanceSpare', { planned: plannedTotal, left: Math.max(0, spareAfterPlanned) })}
            </p>
          </section>

          {!isLoading && (
            <aside className="dp-scratch-card" aria-label={t('day.scratchLabel')}>
              <span className="dp-scratch-kicker">{t('day.scratchLabel')}</span>
              <p className="dp-scratch-line">{t('day.scratchSet', { balance: balanceRemaining })}</p>
              {isEmpty ? (
                <p className="dp-scratch-line dp-scratch-line--regular">
                  {t('day.scratchNothingPlanned')}
                </p>
              ) : (
                <p className="dp-scratch-line">
                  <span className="dp-bidi-math" dir="ltr">{sumExpr}</span>
                </p>
              )}
              <p className="dp-scratch-line">
                {spareAfterPlanned >= 0
                  ? renderScratchLeftLine(
                    t('day.scratchLeftLine', {
                      balance: balanceRemaining,
                      planned: plannedTotal,
                      left: spareAfterPlanned,
                    }),
                    balanceRemaining,
                    plannedTotal,
                    spareAfterPlanned,
                  )
                  : (
                    <>
                      <span className="dp-bidi-math" dir="ltr">{balanceRemaining} − {plannedTotal} = </span>
                      {t('day.energyOver', { value: Math.abs(spareAfterPlanned) })}
                    </>
                  )}
              </p>
              <p className="dp-scratch-math">
                {isEmpty
                  ? t('day.scratchEmptyFooter')
                  : afterTop >= 0
                    ? t('day.scratchTopTaskLine', { left: afterTop })
                    : t('day.scratchOverTopTaskLine', { over: Math.abs(afterTop) })}
              </p>
            </aside>
          )}

          {!isLoading && !isEmpty && !hasProposal && (
            <section className={`dp-weights-card${weightsOpen ? ' is-open' : ''}`} aria-label={t('day.rankingWeights')}>
              <div className="dp-weights-head">
                <h2 className="dp-weights-title">{t('day.rankingWeights')}</h2>
                <button
                  type="button"
                  className="dp-weights-tune-btn"
                  aria-expanded={Boolean(weightsOpen)}
                  onClick={() => setWeightsOpen?.(v => !v)}
                >
                  {weightsOpen ? t('day.hide') : t('day.tune')}
                </button>
              </div>
              {!weightsOpen && <p className="dp-weights-sub">{t('day.weightsSummary')}</p>}
              {weightsOpen && (
                <div className="dp-weights-body">
                  {[
                    { key: 'urgency', label: t('day.weightUrgency') },
                    { key: 'feasibility', label: t('day.weightFeasibility') },
                    { key: 'effort', label: t('day.weightEffort') },
                    { key: 'interest', label: t('day.weightInterest') },
                  ].map(({ key, label }) => {
                    const pct = Math.round((localWeights[key] ?? 0) * 100);
                    return (
                      <label key={key} className="dp-weight-row">
                        <div className="dp-weight-head">
                          <span className="dp-weight-label">{label}</span>
                          <span className="dp-weight-pct">{pct}%</span>
                        </div>
                        <input
                          type="range"
                          className="dp-weight-slider"
                          min="0"
                          max="1"
                          step="0.05"
                          value={localWeights[key] ?? 0}
                          style={{ '--weight-pct': `${pct}%` }}
                          onChange={e => {
                            const next = { ...localWeights, [key]: parseFloat(e.target.value) };
                            setLocalWeights?.(next);
                          }}
                          onMouseUp={() => onCommitWeights?.(localWeights)}
                          onTouchEnd={() => onCommitWeights?.(localWeights)}
                          onKeyUp={() => onCommitWeights?.(localWeights)}
                        />
                      </label>
                    );
                  })}
                </div>
              )}
            </section>
          )}
        </div>

        {/* Right: Loading State (38) | Empty Lifted Card (39) | Ranked Tasks List Card (37 / 41) */}
        <div className="dp-day-right">
          {isLoading ? (
            <>
              <div className="dp-day-list-head dp-day-list-head--bare">
                <span className="dp-day-list-title">{t('day.rankedForTodayLoading')}</span>
                {onOpenAddModal && (
                  <button
                    type="button"
                    className="dp-capture-link"
                    onClick={onOpenAddModal}
                  >
                    {t('day.captureTask')}
                  </button>
                )}
              </div>
              <div className="dp-day-loading-pane" role="status" aria-live="polite">
                <p className="dp-day-loading-line">{t('day.readingBalance')}</p>
                <div className="dp-loading-dots" aria-hidden="true">
                  <span className="dp-loading-dot" />
                  <span className="dp-loading-dot" />
                  <span className="dp-loading-dot" />
                </div>
              </div>
            </>
          ) : isEmpty ? (
            <>
              <div className="dp-day-list-head dp-day-list-head--bare">
                <span className="dp-day-list-title">{t('day.rankedForToday', { count: 0 })}</span>
                {onOpenAddModal && (
                  <button
                    type="button"
                    className="dp-capture-link"
                    onClick={onOpenAddModal}
                  >
                    {t('day.captureTask')}
                  </button>
                )}
              </div>
              <section className="dp-day-empty-card" aria-label={t('day.emptyCardTitle')}>
                <p className="dp-day-empty-title">{t('day.emptyCardTitle')}</p>
                <p className="dp-day-empty-sub">{t('day.emptyCardSub')}</p>
              </section>
              <p className="dp-day-empty-foot">{t('day.emptyFoot')}</p>
            </>
          ) : (
            <>
              <section className="dp-list-card" aria-label={t('day.rankedForToday', { count: rankedTasks.length })}>
                <div className="dp-day-list-head">
                  <span className="dp-day-list-title">
                    {t('day.rankedForToday', { count: rankedTasks.length })}
                  </span>
                  {onOpenAddModal && (
                    <button
                      type="button"
                      className="dp-capture-link"
                      onClick={onOpenAddModal}
                    >
                      {t('day.captureTask')}
                    </button>
                  )}
                </div>

                <div className="dp-day-task-list">
                  {visibleTasks.map(item => {
                    const isCompleting = completingTaskId === item.task_id;
                    const isDueToday = Boolean(item.due_today);
                    return (
                      <article
                        key={item.task_id}
                        className={`dp-day-row${isDueToday ? ' dp-day-row--due' : ''}${!item.fits_today ? ' dp-day-row--heavy' : ''}`}
                      >
                        <div className="dp-day-row-main">
                          <button
                            type="button"
                            className="dp-ring-btn"
                            aria-label={`${t('day.markDone')}: ${item.title}`}
                            disabled={busy}
                            onClick={() => {
                              if (isCompleting) {
                                setCompletingTaskId?.(null);
                              } else {
                                setCompletingTaskId?.(item.task_id);
                                setActualCostInput?.(String(item.energy_price));
                              }
                            }}
                          >
                            <span className="dp-ring-circle" />
                          </button>

                          <div className="dp-day-row-body">
                            <span className="dp-day-row-title dp-bidi-auto">{item.title}</span>
                            <span className={`dp-day-row-meta${isDueToday ? ' dp-day-row-meta--due' : ''}`}>
                              {formatShortDeadline(item.deadline, lang, t, isDueToday)}
                            </span>
                            <span className="dp-day-row-reason dp-bidi-auto">{item.rank_reason}</span>
                          </div>

                          <span className={`dp-energy-chip ${energyTierClass(item.energy_price)}`}>
                            {item.energy_price} {t('common.energy')}
                          </span>
                        </div>

                        {isCompleting && (
                          <div className="dp-cost-panel">
                            <p className="dp-cost-question" dir="auto">
                              {t('day.actualCostPrompt', { price: item.energy_price })}
                            </p>
                            <div className="dp-cost-controls">
                              <input
                                type="number"
                                min="1"
                                max="500"
                                className="dp-cost-input"
                                aria-label={t('day.actualCostPrompt', { price: item.energy_price })}
                                value={actualCostInput}
                                onChange={e => setActualCostInput?.(e.target.value)}
                              />
                              <button
                                type="button"
                                className="dp-cost-confirm-btn"
                                disabled={busy}
                                onClick={() => onCompleteTask?.(item)}
                              >
                                {t('day.markDone')}
                              </button>
                              <button
                                type="button"
                                className="dp-cost-cancel-btn"
                                onClick={() => setCompletingTaskId?.(null)}
                              >
                                {t('common.cancel')}
                              </button>
                            </div>
                            <p className="dp-cost-hint" dir="auto">
                              {t('day.actualCostHint', { price: item.energy_price })}
                            </p>
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              </section>

              {hasProposal ? (
                <div className="dp-day-order-reason dp-day-order-reason--proposal" dir="auto">
                  {t('day.proposalFoot')}
                </div>
              ) : isActualCostOpen ? (
                <div className="dp-day-order-reason dp-day-order-reason--actual-cost" dir="auto">
                  {t('day.actualCostFoot')}
                </div>
              ) : dayData?.top_reason ? (
                <div className="dp-day-order-reason" dir="auto">
                  {t('day.whyThisOrder', { reason: dayData.top_reason })}
                </div>
              ) : null}
            </>
          )}
        </div>
      </div>

      {/* ── Bottom-end Companion Bubble + Italic Line (37, 38, 39, 41, 42, 43) ── */}
      <div className={`dp-today-companion${hasProposal ? ' dp-today-companion--proposal' : ''}${isActualCostOpen ? ' dp-today-companion--actual-cost' : ''}`}>
        {!isLoading && !hasProposal && !isWeightsOpen && !isActualCostOpen && (
          <p className="dp-today-companion-line" dir="auto">
            {isEmpty
              ? t('day.companionLineEmpty')
              : spareAfterPlanned >= 0
                ? t('day.companionLine', {
                  tasksPhrase: tp('plural.tasks', rankedTasks.length),
                  left: spareAfterPlanned,
                })
                : t('day.companionLineOver', {
                  tasksPhrase: tp('plural.tasks', rankedTasks.length),
                  over: Math.abs(spareAfterPlanned),
                })}
          </p>
        )}
        <button
          type="button"
          className={`dp-today-bubble-btn${hasProposal ? ' dp-today-bubble-btn--compact' : ''}`}
          onClick={() => onOpenAssistant?.()}
          aria-label={t('nav.assistant')}
          title={t('nav.assistant')}
        >
          <DopaPalBubble
            state={isLoading ? 'thinking' : busy ? 'working' : balanceRemaining <= 0 ? 'low-energy' : 'idle'}
            size={hasProposal ? 62 : 70}
            material={orbMaterial}
            paletteId={orbPalette}
            reducedMotion={reducedMotion}
          />
        </button>
      </div>
    </div>
  );
}

/**
 * Flow 8 Phase 1, 2 & 3 — Today Screen (4-today: 37, 37-arabic, 38, 39, 41; FR-DAY-01..22).
 * All endpoints, check-up, close-out, interrupts, and ranking weights remain live.
 */
export default function TodayView({
  onTasksChanged,
  onOpenAddModal,
  onOpenSyncQueue,
  onOpenAssistant,
}) {
  const { t, tp, lang, direction } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [mode, setMode] = useState('today'); // 'today' | 'checkup' | 'closeout'
  const [dayData, setDayData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [localWeights, setLocalWeights] = useState({ urgency: 0.35, feasibility: 0.40, effort: 0.15, interest: 0.10 });
  const [completingTaskId, setCompletingTaskId] = useState(null);
  const [actualCostInput, setActualCostInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [focusOn, setFocusOn] = useState(false);
  const [hardInterrupt, setHardInterrupt] = useState(null);
  const [syncSummary, setSyncSummary] = useState(null);
  const [actionError, setActionError] = useState('');

  const loadToday = useCallback(async ({ autoTriggerRituals = false } = {}) => {
    try {
      const [res, intState, sqSummary] = await Promise.all([
        api.getDayToday(),
        api.getInterruptState().catch(() => null),
        api.getSyncQueueSummary().catch(() => null),
      ]);
      setDayData(res);
      setActionError('');
      if (res?.ranking_weights) setLocalWeights(res.ranking_weights);
      if (intState) {
        setFocusOn(Boolean(intState.focus_mode?.on));
        const hd = (intState.active_interrupts || []).find(ev => ev.cls === 'hard_deadline');
        setHardInterrupt(hd || null);
      }
      if (sqSummary) setSyncSummary(sqSummary);
      if (autoTriggerRituals && res?.closeout_should_open && !intState?.focus_mode?.on) {
        setMode('closeout');
      }
    } catch {
      setActionError(t('day.todayActionError'));
    } finally {
      setLoading(false);
    }
  }, [t]);

  const handleToggleFocusMode = async () => {
    setBusy(true);
    setActionError('');
    try {
      const next = !focusOn;
      const res = await api.setFocusMode(next, next ? 45 : null);
      setFocusOn(Boolean(res?.focus_mode?.on));
      const hd = (res?.delivered_interrupts || []).find(ev => ev.cls === 'hard_deadline');
      if (hd) setHardInterrupt(hd);
      else if (next) setHardInterrupt(null);
    } catch {
      setActionError(t('day.todayActionError'));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    loadToday({ autoTriggerRituals: true });
  }, [loadToday]);

  const handleWeightCommit = async (nextWeights) => {
    setLocalWeights(nextWeights);
    setActionError('');
    try {
      const res = await api.updateRankingWeights(nextWeights);
      if (res?.today) setDayData(res.today);
    } catch {
      setActionError(t('day.todayActionError'));
    }
  };

  const handleCompleteTask = async (task) => {
    setBusy(true);
    setActionError('');
    try {
      const parsed = parseInt(actualCostInput, 10);
      const cost = Number.isFinite(parsed) && parsed >= 1 ? parsed : task.energy_price;
      const res = await api.completeTaskWithCost(task.task_id, cost);
      setCompletingTaskId(null);
      setActualCostInput('');
      await loadToday({ autoTriggerRituals: false });
      if (onTasksChanged) onTasksChanged();
      if (res?.calibration?.closeout_should_open) {
        setMode('closeout');
      }
    } catch {
      setActionError(t('day.todayActionError'));
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmProposal = async (proposalId) => {
    setBusy(true);
    setActionError('');
    try {
      await api.confirmDayResizeProposal(proposalId);
      await loadToday();
      if (onTasksChanged) onTasksChanged();
    } catch {
      setActionError(t('day.todayActionError'));
    } finally {
      setBusy(false);
    }
  };

  const handleCancelProposal = async (proposalId) => {
    setBusy(true);
    setActionError('');
    try {
      await api.cancelDayResizeProposal(proposalId);
      await loadToday();
    } catch {
      setActionError(t('day.todayActionError'));
    } finally {
      setBusy(false);
    }
  };

  const handleActInterrupt = async (eventId, action) => {
    await api.actOnInterrupt(eventId, action).catch(() => {});
    setHardInterrupt(null);
    if (action === 'move') {
      loadToday();
      if (onTasksChanged) onTasksChanged();
    }
  };

  const topTask = (dayData?.ranked_tasks || [])[0] || null;

  if (mode === 'checkup') {
    return (
      <CheckUpView
        topTask={topTask}
        onDone={() => {
          setMode('today');
          loadToday();
          if (onTasksChanged) onTasksChanged();
        }}
        onCancel={() => setMode('today')}
      />
    );
  }

  if (mode === 'closeout') {
    return (
      <CloseOutView
        onContinueDay={() => {
          setMode('today');
          loadToday();
        }}
        onClosed={() => {
          setMode('today');
          loadToday();
          if (onTasksChanged) onTasksChanged();
        }}
        onBack={() => setMode('today')}
      />
    );
  }

  return (
    <TodayViewSurface
      t={t}
      tp={tp}
      lang={lang}
      direction={direction}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      dayData={dayData}
      loading={loading}
      weightsOpen={weightsOpen}
      setWeightsOpen={setWeightsOpen}
      localWeights={localWeights}
      setLocalWeights={setLocalWeights}
      onCommitWeights={handleWeightCommit}
      completingTaskId={completingTaskId}
      setCompletingTaskId={setCompletingTaskId}
      actualCostInput={actualCostInput}
      setActualCostInput={setActualCostInput}
      onCompleteTask={handleCompleteTask}
      busy={busy}
      focusOn={focusOn}
      onToggleFocusMode={handleToggleFocusMode}
      hardInterrupt={hardInterrupt}
      onActInterrupt={handleActInterrupt}
      syncSummary={syncSummary}
      onOpenSyncQueue={onOpenSyncQueue}
      onOpenAddModal={onOpenAddModal}
      onOpenAssistant={onOpenAssistant}
      onOpenCheckup={() => setMode('checkup')}
      onOpenCloseout={() => setMode('closeout')}
      onConfirmProposal={handleConfirmProposal}
      onCancelProposal={handleCancelProposal}
      actionError={actionError}
    />
  );
}
