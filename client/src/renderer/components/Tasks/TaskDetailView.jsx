import React, { useRef, useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';

function parseDateSafely(iso) {
  if (!iso) return null;
  const raw = String(iso).trim();
  const ymd = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (ymd) {
    return new Date(Number(ymd[1]), Number(ymd[2]) - 1, Number(ymd[3]), 12, 0, 0);
  }
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? null : d;
}

function formatDetailDate(iso, lang, fallback) {
  if (!iso) return fallback;
  const d = parseDateSafely(iso);
  if (!d) return String(iso);
  const bcp47 = LOCALE_META[lang]?.bcp47 || 'en-US';
  if (!lang || lang === 'en') {
    const parts = new Intl.DateTimeFormat('en-GB', {
      calendar: 'gregory',
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    }).formatToParts(d);
    const get = (type) => parts.find((p) => p.type === type)?.value || '';
    return `${get('weekday')} ${get('day')} ${get('month')} ${get('year')}`.trim();
  }
  return d.toLocaleDateString(bcp47, {
    calendar: 'gregory',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function formatBlockDateTime(iso, lang) {
  if (!iso) return '—';
  const raw = String(iso);
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  const datePart = d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
  if (raw.includes('T') || raw.includes(':')) {
    const timePart = d.toLocaleTimeString(bcp47, { hour: '2-digit', minute: '2-digit', hour12: false });
    return `${datePart} · ${timePart}`;
  }
  return datePart;
}

function formatTimeOnly(iso, lang) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 16);
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleTimeString(bcp47, { hour: '2-digit', minute: '2-digit', hour12: false });
}

/**
 * 74-80 Task Detail Screen — all seven states in one component (Flow 8 Phase 3, 5-tasks):
 * - 74: open task detail (blocks table + linked services + move history)
 * - 75: completed read-only detail (lavender read-only bar + closed line + read-only blocks)
 * - 76: unmarked blocks confirmation card (error-banner-bg warning card + still-open blocks)
 * - 77: local-only delete confirmation card (error-banner-bg warning card + clay solid delete pill)
 * - 78: proposed spread preview card (struck-through old -> new deadline + 5-col diff table)
 * - 79: inline step editor expanded row inside Blocks card
 * - 80: external propagation failure card (error-banner-bg warning card + Retry propagation now)
 */
export default function TaskDetailView({
  detail,
  loading = false,
  busy = false,
  retryingProp = false,
  notice = '',
  noticeErr = false,
  newDeadline = '',
  setNewDeadline,
  activeSpread = null,
  editingBlockId = null,
  setEditingBlockId,
  blockDuration = 30,
  setBlockDuration,
  blockDate = '',
  setBlockDate,
  completePrompt = null,
  confirmLocalDelete = false,
  setConfirmLocalDelete,
  showPropagationView = false,
  setShowPropagationView,
  onBack,
  onCompleteTask,
  onMoveTomorrow,
  onProposeDeadline,
  onProposeBlockEdit,
  onConfirmSpread,
  onCancelSpread,
  onCompleteBlock,
  onInAppDelete,
  onRetryPropagation,
}) {
  const { t, lang, dir } = useLanguage();
  const deadlineInputRef = useRef(null);
  const [editingDateInline, setEditingDateInline] = useState(false);

  if (loading || !detail) {
    return (
      <div className="dp-tsk-root dp-td-root" dir={dir} data-screen="74-task-detail-loading">
        <div className="dp-tsk-kicker">{t('tasks.detailKicker')}</div>
        <h1 className="dp-tsk-title">{t('tasks.loadingHeading')}</h1>
        <button type="button" className="dp-tsk-back-link" onClick={onBack}>
          ‹ {t('tasks.backToTasks')}
        </button>
        <div className="dp-tsk-empty-card">{t('tasks.loadingDetail')}</div>
      </div>
    );
  }

  const isCompleted = detail.status === 'completed';
  const blocks = detail.sub_blocks || [];
  const doneCount = blocks.filter((b) => b.status === 'completed').length;
  const openBlocks = blocks.filter((b) => b.status !== 'completed');
  const propFailures = detail.propagation_failures || [];
  const hasSpread = Boolean(activeSpread && activeSpread.state === 'pending');

  // Determine which of the 7 detail states (74..80) is active
  let activeScreen = '74-task-detail-open';
  let subtitle = t('tasks.detailOpenSub');
  if (isCompleted) {
    activeScreen = '75-task-detail-completed';
    subtitle = t('tasks.detailCompletedSub');
  } else if (completePrompt) {
    activeScreen = '76-task-detail-unmarked';
    subtitle = t('tasks.detailUnmarkedSub');
  } else if (confirmLocalDelete) {
    activeScreen = '77-task-detail-delete';
    subtitle = t('tasks.detailDeleteSub');
  } else if (hasSpread) {
    activeScreen = '78-task-detail-spread';
    subtitle = t('tasks.detailSpreadSub');
  } else if (editingBlockId != null) {
    activeScreen = '79-task-detail-step-editor';
    subtitle = t('tasks.detailStepEditorSub');
  } else if (propFailures.length > 0 && showPropagationView) {
    activeScreen = '80-task-detail-propagation';
    subtitle = t('tasks.detailPropagationSub');
  }

  const statusLabel = isCompleted ? t('tasks.statusCompleted') : t('tasks.statusInProgress');

  const blockStatusLabel = (st) => {
    const norm = String(st || '').toLowerCase();
    if (norm === 'completed' || norm === 'done') return t('tasks.statusDone');
    if (norm === 'in_progress' || norm === 'active') return t('tasks.statusInProgress');
    return t('tasks.statusOpen');
  };

  const deadlinePillText = (() => {
    if (isCompleted && detail.completed_at) {
      return t('tasks.finishedLabel', { date: formatBlockDateTime(detail.completed_at, lang) });
    }
    if (hasSpread) return t('tasks.deadlineChangedChip');
    if (activeScreen === '80-task-detail-propagation') return t('tasks.syncFailedChip');
    if (!detail.deadline) return t('tasks.noDeadline');
    const d = new Date(detail.deadline);
    const today = new Date();
    if (!Number.isNaN(d.getTime()) && d.toDateString() === today.toDateString()) {
      const tm = formatTimeOnly(detail.deadline, lang);
      return tm ? `${t('day.dueToday')} · ${tm}` : t('day.dueToday');
    }
    return formatBlockDateTime(detail.deadline, lang);
  })();

  return (
    <div className="dp-tsk-root dp-td-root" dir={dir} data-screen={activeScreen}>
      {/* Header (260x44 kicker, Fraunces 30 italic title, italic sub) */}
      <div className="dp-tsk-header-block">
        <div className="dp-tsk-kicker">{t('tasks.detailKicker')}</div>
        <h1 className="dp-tsk-title" dir="auto">{detail.title}</h1>
        <p className="dp-tsk-subtitle">{subtitle}</p>
      </div>

      <button type="button" className="dp-tsk-back-link" onClick={onBack}>
        ‹ {t('tasks.backToTasks')}
      </button>

      {notice && (
        <div className={`dp-tsk-notice${noticeErr ? ' dp-tsk-notice--error' : ''}`}>
          {notice}
        </div>
      )}

      {/* Meta chips row (22px tall, rx 11) */}
      <div className="dp-td-meta-row">
        <span className="dp-td-chip dp-td-chip--solid">{statusLabel}</span>
        {!isCompleted && detail.hard_deadline && activeScreen === '74-task-detail-open' && (
          <span className="dp-td-chip">{t('tasks.hardBadge')}</span>
        )}
        <span className="dp-td-chip">{deadlinePillText}</span>
        {!isCompleted && activeScreen === '74-task-detail-open' && (
          <span className="dp-td-chip">
            {detail.price != null ? `${detail.price} ${t('common.energy')}` : t('tasks.noPriceYet')}
          </span>
        )}
        {(detail.pp_awarded > 0 || detail.estimated_pp > 0) && (
          <span className="dp-td-chip">+{detail.pp_awarded || detail.estimated_pp} PP</span>
        )}
      </div>

      {/* Primary action bar (open 74/76/77/78/79/80 vs read-only bar 75) */}
      {isCompleted ? (
        <>
          <div className="dp-td-readonly-bar">
            <button
              type="button"
              className="dp-td-delete-link"
              disabled={busy}
              onClick={() => setConfirmLocalDelete?.((v) => !v)}
            >
              {t('tasks.deleteInApp')}
            </button>
            <span className="dp-td-readonly-pill">{t('tasks.readOnly')}</span>
          </div>
          {detail.completed_at && (
            <p className="dp-td-closed-line">
              {t('tasks.closedSummary', { time: formatTimeOnly(detail.completed_at, lang) })}
            </p>
          )}
        </>
      ) : (
        <div className="dp-td-action-bar">
          <button
            type="button"
            className="dp-tsk-pill-btn dp-tsk-pill-btn--primary"
            disabled={busy}
            onClick={() => onCompleteTask?.(null)}
          >
            {t('tasks.markComplete')}
          </button>
          <button
            type="button"
            className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost"
            disabled={busy}
            onClick={onMoveTomorrow}
          >
            {t('tasks.moveToTomorrow')}
          </button>
          <button
            type="button"
            className="dp-td-delete-link"
            disabled={busy}
            onClick={() => {
              setConfirmLocalDelete?.((v) => !v);
            }}
          >
            {t('tasks.deleteInApp')}
          </button>
          {propFailures.length > 0 && activeScreen !== '80-task-detail-propagation' && (
            <button
              type="button"
              className="dp-td-sync-alert-link"
              onClick={() => setShowPropagationView?.(true)}
            >
              {t('tasks.syncRetryNeeded')}
            </button>
          )}
        </div>
      )}

      {/* Change deadline row (shown in 74 open and 78 spread) */}
      {!isCompleted && (activeScreen === '74-task-detail-open' || activeScreen === '78-task-detail-spread') && (
        <div className="dp-td-deadline-block">
          <label className="dp-td-deadline-label" htmlFor="dp-td-deadline-input">
            {t('tasks.changeDeadlineLabel')}
          </label>
          {activeScreen === '78-task-detail-spread' ? (
            <div className="dp-td-deadline-diff-field">
              <span className="dp-td-deadline-old">
                {formatDetailDate(activeSpread.old_deadline, lang, t('tasks.noDeadline'))}
              </span>
              <span className="dp-td-arrow">→</span>
              <span className="dp-td-deadline-new">
                {formatDetailDate(activeSpread.proposed_deadline, lang, t('tasks.noDeadline'))}
              </span>
            </div>
          ) : (
            <div className="dp-td-deadline-controls">
              <div className="dp-td-date-field-wrap">
                {editingDateInline ? (
                  <input
                    ref={deadlineInputRef}
                    id="dp-td-deadline-input"
                    type="date"
                    className="dp-td-date-input"
                    value={newDeadline}
                    autoFocus
                    onBlur={() => setEditingDateInline(false)}
                    onChange={(e) => setNewDeadline?.(e.target.value)}
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      className="dp-td-date-display"
                      aria-label={t('tasks.changeDeadlineLabel')}
                      disabled={busy}
                      onClick={() => {
                        const el = deadlineInputRef.current;
                        if (el && typeof el.showPicker === 'function') {
                          try {
                            el.showPicker();
                            return;
                          } catch {}
                        }
                        setEditingDateInline(true);
                      }}
                    >
                      {formatDetailDate(newDeadline || detail.deadline, lang, t('tasks.noDeadline'))}
                    </button>
                    <input
                      ref={deadlineInputRef}
                      id="dp-td-deadline-input"
                      type="date"
                      tabIndex={-1}
                      aria-hidden="true"
                      className="dp-td-date-native-hidden"
                      value={newDeadline}
                      onChange={(e) => setNewDeadline?.(e.target.value)}
                    />
                  </>
                )}
              </div>
              <button
                type="button"
                className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost dp-tsk-pill-btn--sm"
                disabled={busy || !newDeadline}
                onClick={onProposeDeadline}
              >
                {t('tasks.previewNewSpread')}
              </button>
            </div>
          )}
        </div>
      )}

      {/* ── STATE 76: Unmarked blocks warning card ── */}
      {activeScreen === '76-task-detail-unmarked' && (
        <>
          <div className="dp-td-summary-line">
            {t('tasks.blocksSummaryCounts', {
              total: blocks.length,
              done: doneCount,
              unmarked: completePrompt.pending_block_count ?? openBlocks.length,
            })}
          </div>
          <section className="dp-td-warn-card dp-td-warn-card--unmarked">
            <h2 className="dp-td-card-heading">{t('tasks.unmarkedBlocksTitle')}</h2>
            <p className="dp-td-card-sub">{completePrompt.prompt}</p>
            <div className="dp-td-mini-caps">{t('tasks.stillOpenLabel')}</div>
            <div className="dp-td-open-list">
              {openBlocks.map((b) => (
                <div key={b.id} className="dp-td-open-row">
                  <span className="dp-td-open-title" dir="auto">{b.title}</span>
                  <span className="dp-td-open-meta">
                    {b.duration_minutes}m · {formatBlockDateTime(b.scheduled_date, lang)}
                  </span>
                </div>
              ))}
            </div>
            <div className="dp-td-card-actions">
              <button
                type="button"
                className="dp-tsk-pill-btn dp-tsk-pill-btn--primary"
                disabled={busy}
                onClick={() => onCompleteTask?.(true)}
              >
                {t('tasks.markAllBlocksDone', { count: completePrompt.pending_block_count ?? openBlocks.length })}
              </button>
              <button
                type="button"
                className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost"
                disabled={busy}
                onClick={() => onCompleteTask?.(false)}
              >
                {t('common.cancel')}
              </button>
            </div>
          </section>
          <p className="dp-td-footer-note">{t('tasks.unmarkedFooter')}</p>
        </>
      )}

      {/* ── STATE 77: Local-only deletion confirmation card ── */}
      {activeScreen === '77-task-detail-delete' && (
        <section className="dp-td-warn-card dp-td-warn-card--delete">
          <h2 className="dp-td-card-heading">{t('tasks.deleteLocalTitle')}</h2>
          <p className="dp-td-card-sub">{t('tasks.deleteLocalDesc')}</p>
          <div className="dp-td-card-actions">
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--danger"
              disabled={busy}
              onClick={onInAppDelete}
            >
              {t('tasks.deleteLocalConfirm')}
            </button>
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost"
              disabled={busy}
              onClick={() => setConfirmLocalDelete?.(false)}
            >
              {t('common.cancel')}
            </button>
          </div>
        </section>
      )}

      {/* ── STATE 80: External propagation failed card ── */}
      {activeScreen === '80-task-detail-propagation' && (
        <>
          <div className="dp-td-summary-line">
            {t('tasks.propagationSummary', { count: propFailures.length })}
          </div>
          <section className="dp-td-warn-card dp-td-warn-card--propagation">
            <h2 className="dp-td-card-heading">{t('tasks.propagationFailed')}</h2>
            <div className="dp-td-prop-list">
              {propFailures.map((f) => (
                <div key={f.job_id || f.external_id} className="dp-td-prop-line" dir="auto">
                  {f.provider} ({f.external_id}): {f.last_error} ({f.attempts})
                </div>
              ))}
            </div>
            <div className="dp-td-card-actions">
              <button
                type="button"
                className="dp-tsk-pill-btn dp-tsk-pill-btn--primary"
                disabled={busy || retryingProp}
                onClick={() => onRetryPropagation?.(detail.id)}
              >
                {retryingProp ? t('tasks.retrying') : t('tasks.retryPropagation')}
              </button>
            </div>
            <p className="dp-td-card-sub dp-td-prop-footer">{t('tasks.propagationFooter')}</p>
          </section>
          <button
            type="button"
            className="dp-td-prop-toggle-link"
            disabled={busy || retryingProp}
            onClick={() => setShowPropagationView?.(false)}
          >
            {t('tasks.blocksHeading', { count: blocks.length })}
          </button>
        </>
      )}

      {/* ── STATE 78: Proposed spread preview card ── */}
      {activeScreen === '78-task-detail-spread' && (
        <section className="dp-td-surface-card dp-td-spread-card">
          <h2 className="dp-td-card-heading" dir="auto">
            {t('tasks.proposedSpreadHead', { cause: activeSpread.cause || t('draft.deadline') })}
          </h2>
          <p className="dp-td-card-sub">{t('tasks.spreadSub')}</p>

          {activeSpread.proposed_deadline && (
            <div className="dp-td-spread-deadline">
              <span className="dp-td-mini-caps">{t('draft.deadline')}</span>
              <span className="dp-td-muted-strong">
                {formatBlockDateTime(activeSpread.old_deadline, lang)}
              </span>
              <span className="dp-td-arrow">→</span>
              <span className="dp-td-ink-strong">
                {formatBlockDateTime(activeSpread.proposed_deadline, lang)}
              </span>
            </div>
          )}

          <div className="dp-td-table dp-td-table--spread">
            <div className="dp-td-table-head">
              <span>#</span>
              <span>{t('tasks.colBlock')}</span>
              <span>{t('tasks.colMin')}</span>
              <span>{t('tasks.colNow')}</span>
              <span>{t('tasks.colProposed')}</span>
            </div>
            {(activeSpread.blocks || []).map((b) => (
              <div key={b.id} className="dp-td-table-row">
                <span className="dp-td-muted-strong">{b.sequence}</span>
                <span className="dp-td-ink-strong" dir="auto">{b.title}</span>
                <span className="dp-td-muted-strong">{b.duration_minutes}</span>
                <span className="dp-td-muted-strong">
                  {formatBlockDateTime(b.old_scheduled_date || b.scheduled_date, lang)}
                </span>
                <span className="dp-td-proposed-cell">
                  <span className="dp-td-arrow">→</span>
                  <span className="dp-td-ink-strong">{formatBlockDateTime(b.scheduled_date, lang)}</span>
                </span>
              </div>
            ))}
          </div>

          <div className="dp-td-card-actions">
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--primary"
              disabled={busy}
              onClick={onConfirmSpread}
            >
              {t('tasks.confirmSpread')}
            </button>
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost"
              disabled={busy}
              onClick={onCancelSpread}
            >
              {t('common.cancel')}
            </button>
          </div>
        </section>
      )}

      {/* ── STATES 74, 75, 79: Blocks table + inline step editor + Linked Services & Move History ── */}
      {(activeScreen === '74-task-detail-open' ||
        activeScreen === '75-task-detail-completed' ||
        activeScreen === '79-task-detail-step-editor') && (
        <>
          <section className="dp-td-surface-card dp-td-blocks-card">
            <h2 className="dp-td-card-heading">
              {t('tasks.blocksHeading', { count: blocks.length })}
            </h2>

            <div className={`dp-td-table${isCompleted ? ' dp-td-table--readonly' : ' dp-td-table--open'}`}>
              <div className="dp-td-table-head">
                <span>#</span>
                <span>{t('tasks.colBlock')}</span>
                <span>{t('tasks.colMin')}</span>
                <span>{t('tasks.colDate')}</span>
                <span>{t('tasks.colStatus')}</span>
                <span>{t('tasks.colActual')}</span>
                {!isCompleted && <span>{t('tasks.colEdit')}</span>}
                {!isCompleted && <span>{t('tasks.colDone')}</span>}
              </div>

              {blocks.map((blk) => {
                const isEditing = !isCompleted && editingBlockId === blk.id;
                const isDoneBlk = blk.status === 'completed';

                if (isEditing) {
                  return (
                    <div key={blk.id} className="dp-td-block-expanded">
                      <div className="dp-td-block-expanded-top">
                        <span className="dp-td-ink-strong">{blk.sequence}</span>
                        <span className="dp-td-ink-strong" dir="auto">{blk.title}</span>
                        <span className={`dp-td-status-pill${isDoneBlk ? ' is-done' : ''}`}>
                          {blockStatusLabel(blk.status)}
                        </span>
                      </div>
                      <div className="dp-td-block-editor-grid">
                        <label className="dp-td-field-col">
                          <span className="dp-td-mini-caps">{t('tasks.minutesLabel')}</span>
                          <input
                            type="number"
                            min={5}
                            max={120}
                            className="dp-td-edit-input dp-td-edit-input--min"
                            value={blockDuration}
                            onChange={(e) => setBlockDuration?.(e.target.value)}
                          />
                        </label>
                        <label className="dp-td-field-col">
                          <span className="dp-td-mini-caps">{t('tasks.dateLabel')}</span>
                          <input
                            type="date"
                            className="dp-td-edit-input dp-td-edit-input--date"
                            value={blockDate}
                            onChange={(e) => setBlockDate?.(e.target.value)}
                          />
                        </label>
                        <button
                          type="button"
                          className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost dp-tsk-pill-btn--sm"
                          disabled={busy}
                          onClick={() => onProposeBlockEdit?.(blk.id)}
                        >
                          {t('tasks.previewNewSpread')}
                        </button>
                        <button
                          type="button"
                          className="dp-td-action-link dp-td-action-link--muted"
                          onClick={() => setEditingBlockId?.(null)}
                        >
                          {t('common.cancel')}
                        </button>
                      </div>
                      <div className="dp-td-step-hint">{t('tasks.stepEditHint')}</div>
                    </div>
                  );
                }

                return (
                  <div key={blk.id} className="dp-td-table-row">
                    <span className="dp-td-muted-strong">{blk.sequence}</span>
                    <span className="dp-td-ink-strong" dir="auto">{blk.title}</span>
                    <span className="dp-td-muted-strong">{blk.duration_minutes}</span>
                    <span className="dp-td-muted-strong">{formatBlockDateTime(blk.scheduled_date, lang)}</span>
                    <span>
                      <span className={`dp-td-status-pill${isDoneBlk ? ' is-done' : ''}`}>
                        {blockStatusLabel(blk.status)}
                      </span>
                    </span>
                    <span className="dp-td-muted-strong">
                      {blk.actual_cost != null ? `${blk.actual_cost}m` : '—'}
                    </span>
                    {!isCompleted && (
                      <span>
                        <button
                          type="button"
                          className="dp-td-action-link"
                          disabled={busy}
                          onClick={() => {
                            setEditingBlockId?.(blk.id);
                            setBlockDuration?.(blk.duration_minutes);
                            setBlockDate?.(blk.scheduled_date ? String(blk.scheduled_date).slice(0, 10) : '');
                          }}
                        >
                          {t('common.edit')}
                        </button>
                      </span>
                    )}
                    {!isCompleted && (
                      <span>
                        <button
                          type="button"
                          className="dp-td-action-link"
                          disabled={busy || isDoneBlk}
                          onClick={() => onCompleteBlock?.(blk.id)}
                        >
                          {t('common.done')}
                        </button>
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {activeScreen === '79-task-detail-step-editor' ? (
            <p className="dp-td-footer-note">{t('tasks.stepEditFooter')}</p>
          ) : (
            <div className="dp-td-bottom-grid">
              <section className="dp-td-surface-card dp-td-bottom-card">
                <h2 className="dp-td-card-heading">{t('tasks.linkedServices')}</h2>
                {(detail.linked_services || []).length === 0 ? (
                  <p className="dp-td-muted-line">{t('tasks.noLinkedServices')}</p>
                ) : (
                  <div className="dp-td-bottom-lines">
                    {detail.linked_services.map((l, idx) => (
                      <div key={idx} className="dp-td-bottom-line" dir="auto">
                        {l.provider} · {l.status_note || l.external_id}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="dp-td-surface-card dp-td-bottom-card">
                <h2 className="dp-td-card-heading">{t('tasks.moveHistory')}</h2>
                {(detail.move_history || []).length === 0 ? (
                  <p className="dp-td-muted-line">{t('tasks.noMoveHistory')}</p>
                ) : (
                  <div className="dp-td-bottom-lines">
                    {detail.move_history.map((m) => (
                      <div key={m.move_id} className="dp-td-bottom-line" dir="auto">
                        {t('tasks.movedHistoryRow', {
                          from: m.from_date,
                          to: m.to_date,
                          reason: m.reason,
                        })}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}
    </div>
  );
}
