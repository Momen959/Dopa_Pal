import React, { useState, useEffect, useCallback } from 'react';
import './Tasks.css';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';

function formatShortDate(iso, lang, noDeadlineLabel) {
  if (!iso) return noDeadlineLabel;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleDateString(bcp47, { month: 'short', day: 'numeric', year: 'numeric' });
}

/**
 * Flow 8 — Managing & Moving Work (SRS v1.4 FR-TSK-01..16, AC-TSK-01..08, NFR-DLV-01..02).
 *
 * - Paginated & filtered Open list (completed tasks NEVER accumulate here) + Completed History view
 * - Every row displays deadline, energy price, and progress without opening the task (FR-TSK-15)
 * - Deadline & block edits preview the re-spread before applying; invalid moves refuse with reason (FR-TSK-02..03, 06..07)
 * - One definition of done: completing last block completes task & awards PP once; completing a task with unmarked
 *   blocks prompts to mark them done or cancel (FR-TSK-04, 05, 12)
 * - Move to tomorrow keeps blocks & history and records origin date (FR-TSK-14)
 * - In-app delete removes ONLY the local copy and records a dismissal so sync never re-imports it (FR-TSK-09)
 * - External propagation failures surface explicitly with Retry (FR-TSK-10, 11)
 */
export default function TasksView({ onOpenAddTask, onTasksChanged }) {
  const { t, tp, lang, dir } = useLanguage();
  const [view, setView] = useState('open'); // 'open' | 'completed'
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [providerFilter, setProviderFilter] = useState('');
  const [hardOnly, setHardOnly] = useState(false);

  const [listData, setListData] = useState({ items: [], total: 0, page: 1, total_pages: 1, has_next: false, has_prev: false });
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [notice, setNotice] = useState('');
  const [noticeErr, setNoticeErr] = useState(false);
  const [busy, setBusy] = useState(false);

  // Flow 8 interactive states
  const [newDeadline, setNewDeadline] = useState('');
  const [activeSpread, setActiveSpread] = useState(null);
  const [editingBlockId, setEditingBlockId] = useState(null);
  const [blockDuration, setBlockDuration] = useState(60);
  const [blockDate, setBlockDate] = useState('');
  const [completePrompt, setCompletePrompt] = useState(null);
  const [confirmLocalDelete, setConfirmLocalDelete] = useState(false);

  const flash = useCallback((msg, isErr = false) => {
    setNotice(msg);
    setNoticeErr(isErr);
  }, []);

  const loadList = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getTasksPaged({
        status: view,
        page,
        pageSize: 20,
        search,
        provider: providerFilter,
        hardDeadline: hardOnly ? true : null,
      });
      setListData(res);
    } catch (err) {
      flash('Could not load tasks from server.', true);
    } finally {
      setLoading(false);
    }
  }, [view, page, search, providerFilter, hardOnly, flash]);

  const loadDetail = useCallback(async (tid) => {
    if (!tid) {
      setDetail(null);
      return;
    }
    setDetailLoading(true);
    try {
      const d = await api.getTaskDetail(tid);
      setDetail(d);
      setNewDeadline(d.deadline ? String(d.deadline).slice(0, 10) : '');
      setActiveSpread((d.open_spread_proposals || [])[0] || null);
      setCompletePrompt(null);
      setConfirmLocalDelete(false);
    } catch (err) {
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId) loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const refreshAll = async (keepSelected = true) => {
    await loadList();
    if (keepSelected && selectedId) await loadDetail(selectedId);
    onTasksChanged?.();
  };

  // FR-TSK-02: Propose deadline change -> preview spread without applying
  const handleProposeDeadline = async () => {
    if (!detail || !newDeadline) return;
    setBusy(true);
    try {
      const prop = await api.proposeDeadlineChange(detail.id, `${newDeadline}T17:00:00`);
      setActiveSpread(prop);
      flash('Previewing new block spread — nothing moves until you confirm.');
    } catch (err) {
      flash(err?.response?.data?.detail || 'Deadline change refused.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-06 & FR-TSK-07: Propose block duration/date edit -> refuses invalid moves with reason
  const handleProposeBlockEdit = async (blockId) => {
    if (!detail) return;
    setBusy(true);
    try {
      const prop = await api.proposeBlockChange(detail.id, blockId, {
        durationMinutes: Number(blockDuration),
        scheduledDate: blockDate || null,
      });
      setActiveSpread(prop);
      setEditingBlockId(null);
      flash('Previewing updated block spread — confirm to apply or cancel to keep the original.');
    } catch (err) {
      flash(err?.response?.data?.detail || 'Block change refused.', true);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmSpread = async () => {
    if (!activeSpread) return;
    setBusy(true);
    try {
      await api.confirmSpreadProposal(activeSpread.proposal_id);
      setActiveSpread(null);
      flash('New spread confirmed and applied.');
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || 'Could not apply spread proposal.', true);
    } finally {
      setBusy(false);
    }
  };

  const handleCancelSpread = async () => {
    if (!activeSpread) return;
    setBusy(true);
    try {
      await api.cancelSpreadProposal(activeSpread.proposal_id);
      setActiveSpread(null);
      flash('Cancelled — old deadline and block spread kept unchanged.');
      await refreshAll(true);
    } catch (err) {
      flash('Could not cancel proposal.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-04 & FR-TSK-12: Complete single block -> completes task on last block & awards PP once
  const handleCompleteBlock = async (blockId) => {
    setBusy(true);
    try {
      const res = await api.completeSubBlock(blockId);
      const failedProps = (res.propagation || []).filter(p => p.status === 'failed');
      if (res.task_completed) {
        flash(
          failedProps.length > 0
            ? `Task completed (+${res.pp_awarded} PP). Propagation failed for ${failedProps.map(f => f.provider).join(', ')} — retry available.`
            : `Task completed in the same action (+${res.pp_awarded} PP).`,
          failedProps.length > 0
        );
      } else {
        flash('Block completed.');
      }
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || 'Could not complete block.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-05 & FR-TSK-12: Mark task complete -> prompts if unmarked blocks exist
  const handleCompleteTask = async (markRemainingBlocks = null) => {
    if (!detail) return;
    setBusy(true);
    try {
      const res = await api.completeTask(detail.id, { markRemainingBlocks });
      if (res.needs_confirmation) {
        setCompletePrompt(res);
        return;
      }
      setCompletePrompt(null);
      if (res.cancelled) {
        flash('Cancelled — task and remaining blocks left untouched.');
        return;
      }
      const failedProps = (res.propagation || []).filter(p => p.status === 'failed');
      flash(
        failedProps.length > 0
          ? `Task completed (+${res.pp_awarded} PP). External sync failed for ${failedProps.map(f => f.provider).join(', ')} — retry available.`
          : `Task completed (+${res.pp_awarded} PP).`,
        failedProps.length > 0
      );
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || 'Could not complete task.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-14: Move to tomorrow
  const handleMoveTomorrow = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      const res = await api.moveTaskToTomorrow(detail.id);
      flash(`Moved to tomorrow (${res.to_date}) from ${res.from_date} — blocks & history preserved.`);
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || 'Could not move task to tomorrow.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-09: In-app delete -> removes ONLY DopaPal copy, leaves source untouched, records dismissal
  const handleInAppDelete = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      const res = await api.deleteTask(detail.id);
      const count = (res.dismissals_recorded || []).length;
      flash(
        count > 0
          ? `Deleted locally in DopaPal. Linked source left untouched and dismissed from future sync.`
          : 'Deleted locally in DopaPal.'
      );
      setSelectedId(null);
      setDetail(null);
      setConfirmLocalDelete(false);
      await refreshAll(false);
    } catch (err) {
      flash(err?.response?.data?.detail || 'Could not delete task.', true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-11: Retry failed external propagations
  const handleRetryPropagation = async (taskId) => {
    setBusy(true);
    try {
      const res = await api.retryTaskPropagation(taskId);
      if (res.still_failed_count > 0) {
        flash(`Retried ${res.retried_count} provider(s): ${res.still_failed_count} still failing.`, true);
      } else {
        flash(`Propagation synced cleanly (${res.succeeded_count} succeeded).`);
      }
      await refreshAll(true);
    } catch (err) {
      flash('Could not retry propagation.', true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dp-tsk-root fade-in" dir={dir}>
      <div className="dp-tsk-header">
        <div>
          <h1 className="dp-tsk-title">{t('tasks.title')}</h1>
          <p className="dp-tsk-subtitle">
            {t('tasks.subtitle')}
          </p>
        </div>
        {onOpenAddTask && (
          <button type="button" className="dp-tsk-btn dp-tsk-btn--primary" onClick={onOpenAddTask}>
            {t('day.captureTask')}
          </button>
        )}
      </div>

      {notice && (
        <div className={`dp-tsk-notice${noticeErr ? ' dp-tsk-notice--error' : ''}`}>
          {notice}
        </div>
      )}

      <div className="dp-tsk-controls">
        <div className="dp-tsk-tabs" role="tablist" aria-label={t('tasks.title')}>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'open'}
            className={`dp-tsk-tab${view === 'open' ? ' active' : ''}`}
            onClick={() => { setView('open'); setPage(1); setSelectedId(null); setDetail(null); }}
          >
            {t('tasks.tabOpen')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'completed'}
            className={`dp-tsk-tab${view === 'completed' ? ' active' : ''}`}
            onClick={() => { setView('completed'); setPage(1); setSelectedId(null); setDetail(null); }}
          >
            {t('tasks.tabCompleted')}
          </button>
        </div>

        <div className="dp-tsk-filters">
          <input
            className="dp-tsk-input"
            placeholder={t('tasks.filterTitlePlaceholder')}
            value={search}
            onChange={e => { setSearch(e.target.value); setPage(1); }}
          />
          <select
            className="dp-tsk-select"
            value={providerFilter}
            onChange={e => { setProviderFilter(e.target.value); setPage(1); }}
          >
            <option value="">{t('tasks.allSources')}</option>
            <option value="google">Google</option>
            <option value="notion">Notion</option>
            <option value="jira">Jira</option>
          </select>
          {view === 'open' && (
            <button
              type="button"
              className={`dp-tsk-btn${hardOnly ? ' dp-tsk-btn--primary' : ''}`}
              onClick={() => { setHardOnly(v => !v); setPage(1); }}
            >
              {t('tasks.hardDeadlines')}
            </button>
          )}
        </div>
      </div>

      <div className="dp-tsk-layout">
        {/* Left: paginated task list (FR-TSK-01, 15, 16) */}
        <div>
          {loading ? (
            <div className="dp-tsk-detail">{t('tasks.loading')}</div>
          ) : listData.items.length === 0 ? (
            <div className="dp-tsk-detail">
              {view === 'open'
                ? t('tasks.emptyOpen')
                : t('tasks.emptyCompleted')}
            </div>
          ) : (
            <div className="dp-tsk-list">
              {listData.items.map(task => (
                <div
                  key={task.id}
                  className={`dp-tsk-row${selectedId === task.id ? ' selected' : ''}`}
                  onClick={() => setSelectedId(task.id)}
                >
                  <div className="dp-tsk-row-top">
                    <h3 className="dp-tsk-row-title" dir="auto">{task.title}</h3>
                    {task.hard_deadline && <span className="dp-tsk-chip dp-tsk-chip--clay">{t('tasks.hardBadge')}</span>}
                  </div>

                  {/* FR-TSK-15: deadline, price, and progress visible without opening */}
                  <div className="dp-tsk-meta-strip">
                    <span className="dp-tsk-chip">{formatShortDate(task.deadline, lang, t('tasks.noDeadline'))}</span>
                    <span className="dp-tsk-chip dp-tsk-chip--plum">
                      {task.price != null ? `${task.price} ${t('common.energy')}` : t('tasks.noPriceYet')}
                    </span>
                    {view === 'completed' && (
                      <>
                        {task.actual_cost_total != null && (
                          <span className="dp-tsk-chip dp-tsk-chip--green">{t('tasks.costLabel', { value: task.actual_cost_total })}</span>
                        )}
                        {task.pp_awarded > 0 && (
                          <span className="dp-tsk-chip dp-tsk-chip--plum">+{task.pp_awarded} PP</span>
                        )}
                        {task.completed_at && (
                          <span className="dp-tsk-chip">{t('tasks.finishedLabel', { date: formatShortDate(task.completed_at, lang, t('tasks.noDeadline')) })}</span>
                        )}
                      </>
                    )}
                    {task.moved_from_date && (
                      <span className="dp-tsk-chip">{t('tasks.movedFromLabel', { date: task.moved_from_date })}</span>
                    )}
                    {(task.linked_services || []).map((l, i) => (
                      <span key={i} className="dp-tsk-chip">{l.provider}</span>
                    ))}
                    {task.has_propagation_divergence && (
                      <span className="dp-tsk-chip dp-tsk-chip--clay">{t('tasks.syncRetryNeeded')}</span>
                    )}
                  </div>

                  <div className="dp-tsk-progress-wrap">
                    <div className="dp-tsk-progress-bar">
                      <div
                        className="dp-tsk-progress-fill"
                        style={{ width: `${task.progress?.percent || 0}%` }}
                      />
                    </div>
                    <span className="dp-tsk-progress-label">
                      {t('tasks.blocksProgress', {
                        done: task.progress?.completed_blocks || 0,
                        total: task.progress?.total_blocks || 0,
                        pct: task.progress?.percent || 0,
                      })}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="dp-tsk-pager">
            <span>
              {t('tasks.pageSummary', {
                page: listData.page,
                totalPages: listData.total_pages,
                tasksPhrase: tp('plural.tasks', listData.total),
              })}
            </span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="dp-tsk-btn"
                disabled={!listData.has_prev}
                onClick={() => setPage(p => Math.max(1, p - 1))}
              >
                {t('common.previous')}
              </button>
              <button
                type="button"
                className="dp-tsk-btn"
                disabled={!listData.has_next}
                onClick={() => setPage(p => p + 1)}
              >
                {t('common.next')}
              </button>
            </div>
          </div>
        </div>

        {/* Right: Task Detail & Work Controls */}
        <div className="dp-tsk-detail">
          {!selectedId ? (
            <p className="dp-tsk-subtitle">{t('tasks.selectPrompt')}</p>
          ) : detailLoading || !detail ? (
            <p className="dp-tsk-subtitle">{t('tasks.loadingDetail')}</p>
          ) : (
            <>
              <div>
                <h2 style={{ margin: '0 0 6px', fontSize: '1.15rem' }} dir="auto">{detail.title}</h2>
                <div className="dp-tsk-meta-strip">
                  <span className="dp-tsk-chip">{detail.status}</span>
                  <span className="dp-tsk-chip">{formatShortDate(detail.deadline, lang, t('tasks.noDeadline'))}</span>
                  {detail.price != null && <span className="dp-tsk-chip dp-tsk-chip--plum">{detail.price} {t('common.energy')}</span>}
                  {detail.pp_awarded > 0 && <span className="dp-tsk-chip dp-tsk-chip--green">+{detail.pp_awarded} PP</span>}
                </div>
              </div>

              {/* Action bar (open tasks only) */}
              {detail.status !== 'completed' && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  <button
                    type="button"
                    className="dp-tsk-btn dp-tsk-btn--primary"
                    disabled={busy}
                    onClick={() => handleCompleteTask(null)}
                  >
                    {t('tasks.markComplete')}
                  </button>
                  <button
                    type="button"
                    className="dp-tsk-btn"
                    disabled={busy}
                    onClick={handleMoveTomorrow}
                  >
                    {t('tasks.moveToTomorrow')}
                  </button>
                  <button
                    type="button"
                    className="dp-tsk-btn dp-tsk-btn--clay"
                    disabled={busy}
                    onClick={() => setConfirmLocalDelete(v => !v)}
                  >
                    {t('tasks.deleteInApp')}
                  </button>
                </div>
              )}

              {/* FR-TSK-05: Prompt when completing a task that still has unmarked blocks */}
              {completePrompt && (
                <div className="dp-tsk-preview dp-tsk-preview--warn">
                  <strong style={{ display: 'block', marginBottom: 6 }}>{t('tasks.unmarkedBlocksTitle')}</strong>
                  <p className="dp-tsk-subtitle" style={{ marginBottom: 10 }}>{completePrompt.prompt}</p>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="dp-tsk-btn dp-tsk-btn--primary"
                      disabled={busy}
                      onClick={() => handleCompleteTask(true)}
                    >
                      {t('tasks.markAllBlocksDone', { count: completePrompt.pending_block_count })}
                    </button>
                    <button
                      type="button"
                      className="dp-tsk-btn"
                      disabled={busy}
                      onClick={() => handleCompleteTask(false)}
                    >
                      {t('common.cancel')}
                    </button>
                  </div>
                </div>
              )}

              {/* FR-TSK-09: Local-only deletion confirmation */}
              {confirmLocalDelete && (
                <div className="dp-tsk-preview dp-tsk-preview--warn">
                  <strong style={{ display: 'block', color: 'var(--color-due)', marginBottom: 6 }}>
                    {t('tasks.deleteLocalTitle')}
                  </strong>
                  <p className="dp-tsk-subtitle" style={{ marginBottom: 10 }}>
                    {t('tasks.deleteLocalDesc')}
                  </p>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      type="button"
                      className="dp-tsk-btn dp-tsk-btn--clay-solid"
                      disabled={busy}
                      onClick={handleInAppDelete}
                    >
                      {t('tasks.deleteLocalConfirm')}
                    </button>
                    <button type="button" className="dp-tsk-btn" onClick={() => setConfirmLocalDelete(false)}>
                      {t('common.cancel')}
                    </button>
                  </div>
                </div>
              )}

              {/* FR-TSK-02 & FR-TSK-03: Change deadline with preview-before-apply */}
              {detail.status !== 'completed' && (
                <div className="dp-tsk-detail-section">
                  <div className="dp-tsk-section-label">{t('tasks.changeDeadlineLabel')}</div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <input
                      type="date"
                      className="dp-tsk-input"
                      value={newDeadline}
                      onChange={e => setNewDeadline(e.target.value)}
                    />
                    <button
                      type="button"
                      className="dp-tsk-btn"
                      disabled={busy || !newDeadline}
                      onClick={handleProposeDeadline}
                    >
                      {t('tasks.previewNewSpread')}
                    </button>
                  </div>
                </div>
              )}

              {/* Pending Spread Proposal Preview (FR-TSK-02, 03, 06) */}
              {activeSpread && activeSpread.state === 'pending' && (
                <div className="dp-tsk-preview">
                  <strong style={{ display: 'block', marginBottom: 6 }}>
                    {t('tasks.proposedSpreadHead', { cause: activeSpread.cause })}
                  </strong>
                  {activeSpread.proposed_deadline && activeSpread.proposed_deadline !== activeSpread.old_deadline && (
                    <p className="dp-tsk-subtitle" style={{ marginBottom: 8 }}>
                      {t('draft.deadline')}: {formatShortDate(activeSpread.old_deadline, lang, t('tasks.noDeadline'))} → <strong>{formatShortDate(activeSpread.proposed_deadline, lang, t('tasks.noDeadline'))}</strong>
                    </p>
                  )}
                  {(activeSpread.blocks || []).map(b => (
                    <div key={b.id} className="dp-tsk-spread-row">
                      <span dir="auto">#{b.sequence} {b.title} ({b.duration_minutes}m)</span>
                      <span>
                        {b.old_scheduled_date && b.old_scheduled_date !== b.scheduled_date
                          ? `${b.old_scheduled_date} → `
                          : ''}
                        <strong>{b.scheduled_date}</strong>
                      </span>
                    </div>
                  ))}
                  <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
                    <button
                      type="button"
                      className="dp-tsk-btn dp-tsk-btn--primary"
                      disabled={busy}
                      onClick={handleConfirmSpread}
                    >
                      {t('tasks.confirmSpread')}
                    </button>
                    <button
                      type="button"
                      className="dp-tsk-btn"
                      disabled={busy}
                      onClick={handleCancelSpread}
                    >
                      {t('common.cancel')}
                    </button>
                  </div>
                </div>
              )}

              {/* Blocks list (FR-TSK-04, 06, 07) */}
              <div className="dp-tsk-detail-section">
                <div className="dp-tsk-section-label">{t('tasks.blocksHeading', { count: (detail.sub_blocks || []).length })}</div>
                {(detail.sub_blocks || []).map(blk => (
                  <div key={blk.id} className="dp-tsk-block">
                    <div className="dp-tsk-block-head">
                      <div>
                        <strong style={{ fontSize: '0.88rem' }} dir="auto">
                          #{blk.sequence} {blk.title}
                        </strong>
                        <div className="dp-tsk-subtitle">
                          {blk.duration_minutes} {t('common.minShort')} · {blk.scheduled_date} · {blk.status}
                          {blk.actual_cost != null ? ` · ${t('tasks.costLabel', { value: blk.actual_cost })}` : ''}
                        </div>
                      </div>
                      {blk.status !== 'completed' && detail.status !== 'completed' && (
                        <div style={{ display: 'flex', gap: 6 }}>
                          <button
                            type="button"
                            className="dp-tsk-btn"
                            onClick={() => {
                              if (editingBlockId === blk.id) {
                                setEditingBlockId(null);
                              } else {
                                setEditingBlockId(blk.id);
                                setBlockDuration(blk.duration_minutes);
                                setBlockDate(blk.scheduled_date || '');
                              }
                            }}
                          >
                            {t('common.edit')}
                          </button>
                          <button
                            type="button"
                            className="dp-tsk-btn dp-tsk-btn--primary"
                            disabled={busy}
                            onClick={() => handleCompleteBlock(blk.id)}
                          >
                            {t('common.done')}
                          </button>
                        </div>
                      )}
                    </div>

                    {editingBlockId === blk.id && (
                      <div className="dp-tsk-block-edit">
                        <input
                          type="number"
                          min={5}
                          max={120}
                          className="dp-tsk-input"
                          style={{ width: 90 }}
                          value={blockDuration}
                          onChange={e => setBlockDuration(e.target.value)}
                          aria-label={t('common.minShort')}
                        />
                        <input
                          type="date"
                          className="dp-tsk-input"
                          value={blockDate}
                          onChange={e => setBlockDate(e.target.value)}
                          aria-label={t('assistant.targetDate')}
                        />
                        <button
                          type="button"
                          className="dp-tsk-btn dp-tsk-btn--primary"
                          disabled={busy}
                          onClick={() => handleProposeBlockEdit(blk.id)}
                        >
                          {t('tasks.previewRespread')}
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {/* Linked services & propagation status (FR-TSK-10, 11) */}
              {(detail.linked_services || []).length > 0 && (
                <div className="dp-tsk-detail-section">
                  <div className="dp-tsk-section-label">{t('tasks.linkedServices')}</div>
                  <div className="dp-tsk-meta-strip">
                    {detail.linked_services.map((l, i) => (
                      <span key={i} className="dp-tsk-chip">
                        {l.provider}: {l.external_id}
                      </span>
                    ))}
                  </div>
                  {(detail.propagation_failures || []).length > 0 && (
                    <div className="dp-tsk-preview dp-tsk-preview--warn" style={{ marginTop: 8 }}>
                      <strong style={{ display: 'block', color: 'var(--color-due)', marginBottom: 4 }}>
                        {t('tasks.propagationFailed')}
                      </strong>
                      {detail.propagation_failures.map(f => (
                        <div key={f.job_id} className="dp-tsk-subtitle">
                          {f.provider} ({f.external_id}): {f.last_error} ({f.attempts})
                        </div>
                      ))}
                      <button
                        type="button"
                        className="dp-tsk-btn dp-tsk-btn--clay"
                        style={{ marginTop: 8 }}
                        disabled={busy}
                        onClick={() => handleRetryPropagation(detail.id)}
                      >
                        {t('tasks.retryPropagation')}
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* Move history (FR-TSK-14) */}
              {(detail.move_history || []).length > 0 && (
                <div className="dp-tsk-detail-section">
                  <div className="dp-tsk-section-label">{t('tasks.moveHistory')}</div>
                  {detail.move_history.map(m => (
                    <div key={m.move_id} className="dp-tsk-subtitle">
                      {t('tasks.movedHistoryRow', { from: m.from_date, to: m.to_date, reason: m.reason })}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
