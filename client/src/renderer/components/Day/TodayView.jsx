import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import CheckUpView from './CheckUpView';
import CloseOutView from './CloseOutView';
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
 * Flow 8 Phase 1 & 2 — Reference Today Screen (4-today/37-today-b.svg, FR-DAY-01..22).
 * Presentation-only update: all endpoints, state, check-up, close-out, interrupts,
 * and ranking weights behaviour remain untouched.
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

  const loadToday = useCallback(async ({ autoTriggerRituals = false } = {}) => {
    try {
      const [res, intState, sqSummary] = await Promise.all([
        api.getDayToday(),
        api.getInterruptState().catch(() => null),
        api.getSyncQueueSummary().catch(() => null),
      ]);
      setDayData(res);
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
      // Leave previous state if offline
    } finally {
      setLoading(false);
    }
  }, []);

  const handleToggleFocusMode = async () => {
    setBusy(true);
    try {
      const next = !focusOn;
      const res = await api.setFocusMode(next, next ? 45 : null);
      setFocusOn(Boolean(res?.focus_mode?.on));
      const hd = (res?.delivered_interrupts || []).find(ev => ev.cls === 'hard_deadline');
      if (hd) setHardInterrupt(hd);
      else if (next) setHardInterrupt(null);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    loadToday({ autoTriggerRituals: true });
  }, [loadToday]);

  const handleWeightCommit = async (nextWeights) => {
    setLocalWeights(nextWeights);
    try {
      const res = await api.updateRankingWeights(nextWeights);
      if (res?.today) setDayData(res.today);
    } catch { }
  };

  const handleCompleteTask = async (task) => {
    setBusy(true);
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
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmProposal = async (proposalId) => {
    setBusy(true);
    try {
      await api.confirmDayResizeProposal(proposalId);
      await loadToday();
      if (onTasksChanged) onTasksChanged();
    } finally {
      setBusy(false);
    }
  };

  const handleCancelProposal = async (proposalId) => {
    setBusy(true);
    try {
      await api.cancelDayResizeProposal(proposalId);
      await loadToday();
    } finally {
      setBusy(false);
    }
  };

  if (mode === 'checkup') {
    return (
      <CheckUpView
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

  const balanceSet = dayData?.balance_set ?? 70;
  const balanceRemaining = dayData?.balance_remaining ?? balanceSet;
  const rankedTasks = dayData?.ranked_tasks || [];
  const visibleTasks = rankedTasks.slice(0, 7);
  const arith = dayData?.arithmetic_preview;
  const checkupAnswer = dayData?.day_record?.checkup_answers?.latest_answer;
  const checkupDone = dayData?.day_record?.checkup_status === 'done';
  const pendingProposal = dayData?.pending_resize_proposal;

  const prices = visibleTasks.map(item => Number(item.energy_price || 0)).filter(n => n > 0);
  const plannedTotal = prices.reduce((acc, n) => acc + n, 0);
  const spareAfterPlanned = balanceRemaining - plannedTotal;
  const barPct = balanceSet > 0
    ? Math.max(0, Math.min(100, Math.round(((plannedTotal > 0 ? plannedTotal : balanceRemaining) / balanceSet) * 100)))
    : 0;
  const sumExpr = prices.length > 0 ? `${prices.join(' + ')} = ${plannedTotal}` : `0 = 0`;
  const afterTop = arith
    ? arith.after_top_remaining
    : (visibleTasks[0] ? balanceRemaining - Number(visibleTasks[0].energy_price || 0) : balanceRemaining);

  return (
    <div className="dp-day-root" dir={direction}>
      {/* ── Header: Kicker, Fraunces 30 Italic Title, Italic Sub + Right Quiet Actions ── */}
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
                onClick={() => setMode('checkup')}
              >
                {checkupDone ? t('day.adjustCheckup') : t('day.morningCheckup')}
              </button>
              <span className="dp-quiet-dot" aria-hidden="true">·</span>
              <button
                type="button"
                className="dp-quiet-word-btn"
                disabled={busy}
                onClick={handleToggleFocusMode}
              >
                {focusOn ? t('day.focusModeOn') : t('day.focusModeOff')}
              </button>
            </div>
            <button
              type="button"
              className="dp-quiet-word-btn dp-quiet-word-btn--muted"
              onClick={() => setMode('closeout')}
            >
              {t('day.closeDay')}
            </button>
          </div>
        </div>
      </header>

      {/* ── Delivered Hard-Deadline Interrupt (FR-INT-03, FR-INT-04, FR-INT-07) ── */}
      {hardInterrupt && !focusOn && (
        <div className="dp-proposal-banner">
          <h2 className="dp-proposal-title">{t('day.hardDeadlineTitle', { title: hardInterrupt.title })}</h2>
          <p className="dp-ritual-sub" style={{ textAlign: 'start' }}>{hardInterrupt.message}</p>
          <div className="dp-closeout-actions" style={{ justifyContent: 'flex-start' }}>
            <button
              type="button"
              className="dp-btn-plum"
              disabled={busy}
              onClick={async () => {
                await api.actOnInterrupt(hardInterrupt.event_id, 'start_now').catch(() => {});
                setHardInterrupt(null);
              }}
            >
              {t('day.startItNow')}
            </button>
            <button
              type="button"
              className="dp-btn-paper"
              disabled={busy}
              onClick={async () => {
                await api.actOnInterrupt(hardInterrupt.event_id, 'move').catch(() => {});
                setHardInterrupt(null);
                loadToday();
                if (onTasksChanged) onTasksChanged();
              }}
            >
              {t('day.moveToTomorrow')}
            </button>
          </div>
        </div>
      )}

      {/* ── Quiet pre-open Sync Queue strip (FR-SYN-11, zero sidebar badge) ── */}
      {syncSummary && (syncSummary.total_count > 0 || syncSummary.failure_count > 0) && onOpenSyncQueue && (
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

      {/* ── Pending Check-up Resize Proposal (FR-DAY-12) ── */}
      {pendingProposal && pendingProposal.proposed_moves?.length > 0 && (
        <div className="dp-proposal-banner">
          <h2 className="dp-proposal-title">{pendingProposal.reason}</h2>
          <ul className="dp-proposal-list">
            {pendingProposal.proposed_moves.map(m => (
              <li key={m.task_id}>
                <span dir="auto">{m.title}</span>
                <span>{m.energy_price} {t('common.energy')} → {m.proposed_date}</span>
              </li>
            ))}
          </ul>
          <div className="dp-closeout-actions" style={{ justifyContent: 'flex-start' }}>
            <button
              type="button"
              className="dp-btn-plum"
              disabled={busy}
              onClick={() => handleConfirmProposal(pendingProposal.id)}
            >
              {t('day.applySmallerDay')}
            </button>
            <button
              type="button"
              className="dp-btn-paper"
              disabled={busy}
              onClick={() => handleCancelProposal(pendingProposal.id)}
            >
              {t('day.keepTodayAsIs')}
            </button>
          </div>
        </div>
      )}

      {/* ── Two-Column Body (300px Left + 476px Right at 1100px) ── */}
      <div className="dp-day-grid">
        {/* Left: Balance Card + Scratch Note + Ranking Weights */}
        <div className="dp-day-left">
          <section className="dp-balance-card" aria-label={t('day.todaysBalance')}>
            <span className="dp-balance-kicker">{t('day.todaysBalance')}</span>
            <span className="dp-balance-num">{balanceRemaining}</span>
            <span className="dp-balance-of">{t('day.ofEnergyMorning', { balance: balanceSet })}</span>
            <div
              className="dp-balance-well"
              role="progressbar"
              aria-valuenow={plannedTotal > 0 ? plannedTotal : balanceRemaining}
              aria-valuemax={balanceSet}
            >
              <div className="dp-balance-fill" style={{ width: `${barPct}%` }} />
            </div>
            <p className="dp-balance-caption">
              {balanceRemaining <= 0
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

          <aside className="dp-scratch-card" aria-label={t('day.scratchLabel')}>
            <span className="dp-scratch-kicker">{t('day.scratchLabel')}</span>
            <p className="dp-scratch-line">{t('day.scratchSet', { balance: balanceRemaining })}</p>
            <p className="dp-scratch-line">{sumExpr}</p>
            <p className="dp-scratch-line">
              {spareAfterPlanned >= 0
                ? t('day.scratchLeftLine', { balance: balanceRemaining, planned: plannedTotal, left: spareAfterPlanned })
                : `${balanceRemaining} − ${plannedTotal} = ${t('day.energyOver', { value: Math.abs(spareAfterPlanned) })}`}
            </p>
            <p className="dp-scratch-math">
              {afterTop >= 0
                ? t('day.scratchTopTaskLine', { left: afterTop })
                : t('day.scratchOverTopTaskLine', { over: Math.abs(afterTop) })}
            </p>
          </aside>

          <section className="dp-weights-card" aria-label={t('day.rankingWeights')}>
            <div className="dp-weights-head">
              <h2 className="dp-weights-title">{t('day.rankingWeights')}</h2>
              <button
                type="button"
                className="dp-weights-tune-btn"
                onClick={() => setWeightsOpen(v => !v)}
              >
                {weightsOpen ? t('day.hide') : t('day.tune')}
              </button>
            </div>
            <p className="dp-weights-sub">{t('day.weightsSummary')}</p>
            {weightsOpen && (
              <div className="dp-weights-body">
                {[
                  { key: 'urgency', label: t('day.weightUrgency') },
                  { key: 'feasibility', label: t('day.weightFeasibility') },
                  { key: 'effort', label: t('day.weightEffort') },
                  { key: 'interest', label: t('day.weightInterest') },
                ].map(({ key, label }) => (
                  <label key={key} className="dp-weight-row">
                    <div className="dp-weight-head">
                      <span>{label}</span>
                      <span>{Math.round((localWeights[key] ?? 0) * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min="0"
                      max="1"
                      step="0.05"
                      value={localWeights[key] ?? 0}
                      onChange={e => {
                        const next = { ...localWeights, [key]: parseFloat(e.target.value) };
                        setLocalWeights(next);
                      }}
                      onMouseUp={() => handleWeightCommit(localWeights)}
                      onTouchEnd={() => handleWeightCommit(localWeights)}
                      onKeyUp={() => handleWeightCommit(localWeights)}
                    />
                  </label>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right: Cream Card with Ranked Tasks + Why This Order */}
        <div className="dp-day-right">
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

            {loading ? (
              <p className="dp-ritual-sub" style={{ textAlign: 'start', padding: '16px 0' }}>
                {t('day.readingBalance')}
              </p>
            ) : visibleTasks.length === 0 ? (
              <p className="dp-ritual-sub" style={{ textAlign: 'start', padding: '16px 0' }}>
                {t('day.noOpenTasks')}
              </p>
            ) : (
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
                              setCompletingTaskId(null);
                            } else {
                              setCompletingTaskId(item.task_id);
                              setActualCostInput(String(item.energy_price));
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
                        <div className="dp-cost-bar">
                          <span>{t('day.actualCostPrompt', { price: item.energy_price })}</span>
                          <div className="dp-cost-controls">
                            <input
                              type="number"
                              min="1"
                              max="500"
                              className="dp-cost-input"
                              aria-label={t('day.actualCostPrompt', { price: item.energy_price })}
                              value={actualCostInput}
                              onChange={e => setActualCostInput(e.target.value)}
                            />
                            <button
                              type="button"
                              className="dp-btn-plum"
                              style={{ minHeight: 30, padding: '4px 12px', fontSize: 11 }}
                              disabled={busy}
                              onClick={() => handleCompleteTask(item)}
                            >
                              {t('day.markDone')}
                            </button>
                            <button
                              type="button"
                              className="dp-quiet-word-btn dp-quiet-word-btn--muted"
                              onClick={() => setCompletingTaskId(null)}
                            >
                              {t('common.cancel')}
                            </button>
                          </div>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {dayData?.top_reason && (
            <div className="dp-day-order-reason" dir="auto">
              {t('day.whyThisOrder', { reason: dayData.top_reason })}
            </div>
          )}
        </div>
      </div>

      {/* ── Bottom-right Companion Bubble + Italic Line (37-today-b.svg) ── */}
      <div className="dp-today-companion">
        <p className="dp-today-companion-line" dir="auto">
          {rankedTasks.length === 0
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
        <button
          type="button"
          className="dp-today-bubble-btn"
          onClick={() => onOpenAssistant?.()}
          aria-label={t('nav.assistant')}
          title={t('nav.assistant')}
        >
          <DopaPalBubble
            state={busy ? 'working' : balanceRemaining <= 0 ? 'low-energy' : 'idle'}
            size={70}
            material={orbMaterial}
            paletteId={orbPalette}
            reducedMotion={reducedMotion}
          />
        </button>
      </div>
    </div>
  );
}
