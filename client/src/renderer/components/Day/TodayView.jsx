import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import CheckUpView from './CheckUpView';
import CloseOutView from './CloseOutView';
import './Day.css';

function formatHours(hours) {
  if (!hours && hours !== 0) return '';
  const totalMins = Math.round(Number(hours) * 60);
  const h = Math.floor(totalMins / 60);
  const m = totalMins % 60;
  if (h && m) return `${h} h ${m} m`;
  if (h) return `${h} h`;
  return `${m} m`;
}

function formatShortDeadline(iso, locale, t) {
  if (!iso) return t('day.noDeadline');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const bcp47 = LOCALE_META[locale]?.bcp47 || undefined;
  const hhmm = d.toLocaleTimeString(bcp47, { hour: '2-digit', minute: '2-digit' });
  if (sameDay) return `${t('day.dueToday')} ${hhmm}`;
  return d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
}

/**
 * Flow 2: The Day ("Today" — UI/UX Design v1.4 Figure 12, FR-DAY-01..22).
 *
 * Houses the three Flow 2 screens cleanly in one coherent warm-paper flow:
 * - dashboard home (Today)
 * - check-up
 * - close-out
 */
export default function TodayView({ onTasksChanged, onOpenAddModal, onOpenSyncQueue }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, tp, lang, dir } = useLanguage();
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
  const balancePct = balanceSet > 0 ? Math.max(0, Math.min(100, Math.round((balanceRemaining / balanceSet) * 100))) : 0;
  const rankedTasks = dayData?.ranked_tasks || [];
  const arith = dayData?.arithmetic_preview;
  const checkupAnswer = dayData?.day_record?.checkup_answers?.latest_answer;
  const checkupDone = dayData?.day_record?.checkup_status === 'done';
  const pendingProposal = dayData?.pending_resize_proposal;
  const orbState = balanceRemaining <= 0 ? 'done' : balanceRemaining <= 20 ? 'low-energy' : 'idle';

  return (
    <div className="dp-day-root" dir={dir}>
      {/* ── Top: Check-up reflection with hand-drawn clay underline + quiet Orb ── */}
      <header className="dp-day-top">
        <div className="dp-day-heading-wrap">
          <span className="dp-day-kicker">{t('day.today')}</span>
          <h1 className="dp-day-serif">
            {checkupDone
              ? t('day.headingDone')
              : t('day.headingOpen')}
          </h1>
          <div className="dp-day-answer-line">
            <span dir="auto">
              {checkupAnswer
                ? t('day.answerSummary', { answer: checkupAnswer, balance: balanceSet })
                : t('day.noCheckupYet')}
            </span>
            <svg className="dp-clay-underline" viewBox="0 0 210 8" fill="none" aria-hidden="true">
              <path
                d="M2 5.5C44 2.2 126 1.8 208 4.8"
                stroke="#C4643C"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
            </svg>
          </div>
        </div>

        <div className="dp-day-top-right">
          <div className="dp-day-quiet-actions">
            <button
              type="button"
              className="dp-quiet-word-btn"
              onClick={() => setMode('checkup')}
            >
              {checkupDone ? t('day.adjustCheckup') : t('day.morningCheckup')}
            </button>
            <button
              type="button"
              className="dp-quiet-word-btn"
              disabled={busy}
              onClick={handleToggleFocusMode}
            >
              {focusOn ? t('day.focusModeOn') : t('day.focusModeOff')}
            </button>
            <button
              type="button"
              className="dp-quiet-word-btn dp-quiet-word-btn--muted"
              onClick={() => setMode('closeout')}
            >
              {t('day.closeDay')}
            </button>
          </div>
          <DopaPalOrb
            state={orbState}
            material={orbMaterial}
            paletteId={orbPalette}
            size={68}
            reducedMotion={reducedMotion}
          />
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

      {/* ── Quiet pre-open Sync Queue count (FR-SYN-11, no sidebar badge per UI/UX Table 13) ── */}
      {syncSummary && (syncSummary.total_count > 0 || syncSummary.failure_count > 0) && onOpenSyncQueue && (
        <div className="dp-today-sync-strip">
          <span>
            {t('day.syncQueueStrip', { itemsPhrase: tp('plural.items', syncSummary.total_count) })}
            {syncSummary.failure_count > 0 ? t('day.serviceNeedsAttention', { count: syncSummary.failure_count }) : ''}
          </span>
          <button type="button" className="dp-quiet-word-btn" onClick={onOpenSyncQueue}>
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

      {/* ── Figure 12 Two-Column Body ── */}
      <div className="dp-day-grid">
        {/* Left: Plum Balance Card + Scratch-note Arithmetic + Ranking Weights */}
        <div className="dp-day-left">
          <section className="dp-balance-card" aria-label={t('day.todaysBalance')}>
            <span className="dp-balance-kicker">{t('day.todaysBalance')}</span>
            <div className="dp-balance-figure">
              <span className="dp-balance-num">{balanceRemaining}</span>
              <span className="dp-balance-of">{t('day.ofEnergy', { balance: balanceSet })}</span>
            </div>
            <div className="dp-balance-well" role="progressbar" aria-valuenow={balanceRemaining} aria-valuemax={balanceSet}>
              <div className="dp-balance-fill" style={{ width: `${balancePct}%` }} />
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
          </section>

          {arith && (
            <aside className="dp-scratch-card" aria-label={t('day.ifTopTask')}>
              <span className="dp-scratch-tape" aria-hidden="true" />
              <span className="dp-scratch-kicker">{t('day.ifTopTask')}</span>
              <div className="dp-scratch-big">
                {arith.after_top_remaining >= 0
                  ? t('day.energyLeft', { value: arith.after_top_remaining })
                  : t('day.energyOver', { value: Math.abs(arith.after_top_remaining) })}
              </div>
              <p className="dp-scratch-math">
                {arith.balance_remaining} − {arith.top_task_price} = {arith.after_top_remaining}.
                {arith.second_task_title
                  ? t('day.thenSecond', { title: arith.second_task_title, price: arith.second_task_price })
                  : ''}
              </p>
            </aside>
          )}

          <section className="dp-weights-card" aria-label={t('day.rankingWeights')}>
            <button
              type="button"
              className="dp-weights-toggle"
              onClick={() => setWeightsOpen(v => !v)}
            >
              <span>{t('day.rankingWeights')}</span>
              <span>{weightsOpen ? t('day.hide') : t('day.tune')}</span>
            </button>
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

        {/* Right: Ranked Task List + Italic Reason Line */}
        <div className="dp-day-right">
          <div className="dp-day-list-head">
            <span className="dp-day-list-title">
              {t('day.rankedForToday', { count: rankedTasks.length })}
            </span>
            {onOpenAddModal && (
              <button
                type="button"
                className="dp-quiet-word-btn"
                onClick={onOpenAddModal}
              >
                {t('day.captureTask')}
              </button>
            )}
          </div>

          {loading ? (
            <p className="dp-ritual-sub">{t('day.readingBalance')}</p>
          ) : rankedTasks.length === 0 ? (
            <div className="dp-closeout-card">
              <p className="dp-ritual-sub" style={{ textAlign: 'inherit' }}>
                {t('day.noOpenTasks')}
              </p>
            </div>
          ) : (
            <div className="dp-day-task-list">
              {rankedTasks.slice(0, 7).map(item => {
                const isCompleting = completingTaskId === item.task_id;
                return (
                  <article
                    key={item.task_id}
                    className={`dp-day-row${item.deadline ? ' dp-day-row--deadline' : ''}${!item.fits_today ? ' dp-day-row--heavy' : ''}`}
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
                        <div className="dp-day-row-title-line">
                          <span className="dp-day-row-title" dir="auto">{item.title}</span>
                          {item.due_today && <span className="dp-due-today-tag">{t('day.dueToday')}</span>}
                        </div>
                        <div className="dp-day-row-meta">
                          {formatHours(item.estimated_hours)} · {formatShortDeadline(item.deadline, lang, t)}
                          {item.intensity_class ? ` · ${t(`draft.intensity.${item.intensity_class}`)}` : ''}
                        </div>
                        <div className="dp-day-row-reason">{item.rank_reason}</div>
                      </div>

                      <span className={`dp-energy-chip${!item.fits_today ? ' dp-energy-chip--over' : ''}`}>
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
                            style={{ minHeight: 32, padding: '4px 12px' }}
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

          {dayData?.top_reason && (
            <div className="dp-day-order-reason">
              {t('day.whyThisOrder', { reason: dayData.top_reason })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
