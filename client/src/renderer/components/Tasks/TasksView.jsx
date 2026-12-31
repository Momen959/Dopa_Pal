import React, { useState, useEffect, useCallback } from 'react';
import './Tasks.css';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import TaskDetailView from './TaskDetailView';
import DeadlineDeckView from './DeadlineDeckView';

function formatShortDate(iso, lang, noDeadlineLabel, dueTodayLabel) {
  if (!iso) return noDeadlineLabel;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
  const today = new Date();
  if (dueTodayLabel && d.toDateString() === today.toDateString()) return dueTodayLabel;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleDateString(bcp47, { day: 'numeric', month: 'short' });
}

function formatPreviewDue(iso, lang, t) {
  if (!iso) return t('tasks.noDeadline');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
  const today = new Date();
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  const timeStr = d.toLocaleTimeString(bcp47, { hour: 'numeric', minute: d.getMinutes() ? '2-digit' : undefined });
  if (d.toDateString() === today.toDateString()) {
    return `${t('day.dueToday').toLowerCase()} ${timeStr}`;
  }
  return d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
}

/**
 * Flow 8 Phase 3 — Protected 5-tasks Screens (49-51, 58, 74-80; SRS v1.4 FR-TSK-01..16).
 *
 * Protected visual contract (49-tasks-open-b / 50-tasks-completed-b / 51-tasks-empty/loading):
 * - Soft lavender rows (soft-bg, rx 12, sans 11/600 title, zero shadow)
 * - Uniform pale lavender chips (chip-tasks-bg, chip-tasks-fg text, 9px/600, 18px tall, rx 9)
 * - Right-side SELECTED TASK cream lift preview panel (card-bg, rx 14, lift shadow) with "Open the task"
 * - Full Task Detail view (74-80) and Deadline Deck (58) inside the same Tasks route
 * - Presentation only: zero backend API/schema changes; every visible string from 11-language catalogue.
 */
export default function TasksView({ onOpenAddTask, onTasksChanged }) {
  const { t, tp, lang, dir } = useLanguage();
  const [surface, setSurface] = useState('list'); // 'list' | 'detail' | 'deck'
  const [view, setView] = useState('open'); // 'open' | 'completed'
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [providerFilter, setProviderFilter] = useState('');
  const [hardOnly, setHardOnly] = useState(false);

  const [listData, setListData] = useState({
    items: [],
    total: 0,
    page: 1,
    total_pages: 1,
    has_next: false,
    has_prev: false,
  });
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [notice, setNotice] = useState('');
  const [noticeErr, setNoticeErr] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retryingProp, setRetryingProp] = useState(false);

  // Interactive Task Detail states (74..80)
  const [newDeadline, setNewDeadline] = useState('');
  const [activeSpread, setActiveSpread] = useState(null);
  const [editingBlockId, setEditingBlockId] = useState(null);
  const [blockDuration, setBlockDuration] = useState(30);
  const [blockDate, setBlockDate] = useState('');
  const [completePrompt, setCompletePrompt] = useState(null);
  const [confirmLocalDelete, setConfirmLocalDelete] = useState(false);
  const [showPropagationView, setShowPropagationView] = useState(false);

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
      const items = res?.items || [];
      setSelectedId((prev) => {
        if (prev && items.some((it) => it.id === prev)) return prev;
        return items.length > 0 ? items[0].id : null;
      });
    } catch {
      flash(t('tasks.noticeLoadFailed'), true);
    } finally {
      setLoading(false);
    }
  }, [view, page, search, providerFilter, hardOnly, flash, t]);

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
      setEditingBlockId(null);
      setShowPropagationView((d.propagation_failures || []).length > 0);
    } catch {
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
    else setDetail(null);
  }, [selectedId, loadDetail]);

  const refreshAll = async (keepSelected = true) => {
    await loadList();
    if (keepSelected && selectedId) await loadDetail(selectedId);
    onTasksChanged?.();
  };

  // FR-TSK-02: Propose deadline change -> preview spread without applying (78)
  const handleProposeDeadline = async () => {
    if (!detail || !newDeadline) return;
    setBusy(true);
    try {
      const prop = await api.proposeDeadlineChange(detail.id, `${newDeadline}T17:00:00`);
      setActiveSpread(prop);
      setShowPropagationView(false);
      flash(t('tasks.noticeSpreadPreview'));
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeSpreadRefused'), true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-06 & FR-TSK-07: Propose block duration/date edit -> refuses invalid moves with reason (79 -> 78)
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
      setShowPropagationView(false);
      flash(t('tasks.noticeSpreadPreview'));
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeBlockRefused'), true);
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
      flash(t('tasks.noticeSpreadConfirmed'));
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeSpreadRefused'), true);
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
      flash(t('tasks.noticeSpreadCancelled'));
      await refreshAll(true);
    } catch {
      flash(t('tasks.noticeSpreadRefused'), true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-04 & FR-TSK-12: Complete single block
  const handleCompleteBlock = async (blockId) => {
    setBusy(true);
    try {
      const res = await api.completeSubBlock(blockId);
      const failedProps = (res.propagation || []).filter((p) => p.status === 'failed');
      if (res.task_completed) {
        flash(
          failedProps.length > 0
            ? t('tasks.noticeTaskCompletedRetry', {
                pp: res.pp_awarded,
                providers: failedProps.map((f) => f.provider).join(', '),
              })
            : t('tasks.noticeTaskCompleted', { pp: res.pp_awarded }),
          failedProps.length > 0
        );
      } else {
        flash(t('tasks.noticeBlockCompleted'));
      }
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeBlockRefused'), true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-05 & FR-TSK-12: Mark task complete -> prompts if unmarked blocks exist (76)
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
        flash(t('tasks.noticeSpreadCancelled'));
        return;
      }
      const failedProps = (res.propagation || []).filter((p) => p.status === 'failed');
      flash(
        failedProps.length > 0
          ? t('tasks.noticeTaskCompletedRetry', {
              pp: res.pp_awarded,
              providers: failedProps.map((f) => f.provider).join(', '),
            })
          : t('tasks.noticeTaskCompleted', { pp: res.pp_awarded }),
        failedProps.length > 0
      );
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeBlockRefused'), true);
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
      flash(t('tasks.noticeMovedTomorrow', { to: res.to_date, from: res.from_date }));
      await refreshAll(true);
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeSpreadRefused'), true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-09: In-app delete -> removes ONLY DopaPal copy, leaves source untouched, records dismissal (77)
  const handleInAppDelete = async () => {
    if (!detail) return;
    setBusy(true);
    try {
      const res = await api.deleteTask(detail.id);
      const count = (res.dismissals_recorded || []).length;
      flash(count > 0 ? t('tasks.noticeDeletedLocalDismissed') : t('tasks.noticeDeletedLocal'));
      setSelectedId(null);
      setDetail(null);
      setConfirmLocalDelete(false);
      setSurface('list');
      await refreshAll(false);
    } catch (err) {
      flash(err?.response?.data?.detail || t('tasks.noticeLoadFailed'), true);
    } finally {
      setBusy(false);
    }
  };

  // FR-TSK-11: Retry failed external propagations (80)
  const handleRetryPropagation = async (taskId) => {
    setRetryingProp(true);
    setBusy(true);
    try {
      const res = await api.retryTaskPropagation(taskId);
      if (res.still_failed_count > 0) {
        flash(
          t('tasks.noticeRetryStillFailed', {
            retried: res.retried_count,
            failed: res.still_failed_count,
          }),
          true
        );
      } else {
        flash(t('tasks.noticeRetryClean', { succeeded: res.succeeded_count }));
        setShowPropagationView(false);
      }
      await refreshAll(true);
    } catch {
      flash(t('tasks.noticeLoadFailed'), true);
    } finally {
      setRetryingProp(false);
      setBusy(false);
    }
  };

  // Build deadline deck cards when any loaded tasks carry open deadline spread proposals
  const deckTasks = (listData.items || []).filter(
    (it) => it.has_open_spread_proposal
  );

  if (surface === 'deck') {
    const cards = deckTasks.map((it) => ({
      id: it.id,
      title: it.title,
      source: (it.linked_services?.[0]?.provider || t('nav.week')),
      description: it.moved_from_date
        ? t('tasks.movedFromLabel', { date: it.moved_from_date })
        : t('tasks.deadlineChangedChip'),
      dueLabel: formatShortDate(it.deadline, lang, t('tasks.noDeadline'), t('day.dueToday')),
      lengthLabel: it.estimated_hours ? `${Math.round(it.estimated_hours * 60)}m` : '—',
      steps: (detail && detail.id === it.id ? detail.sub_blocks || [] : []).map((b) => ({
        id: b.id,
        title: b.title,
        durationLabel: `${b.duration_minutes}m`,
      })),
    }));
    return (
      <DeadlineDeckView
        cards={cards}
        onClose={() => setSurface('list')}
      />
    );
  }

  if (surface === 'detail' && selectedId) {
    return (
      <TaskDetailView
        detail={detail}
        loading={detailLoading}
        busy={busy}
        retryingProp={retryingProp}
        notice={notice}
        noticeErr={noticeErr}
        newDeadline={newDeadline}
        setNewDeadline={setNewDeadline}
        activeSpread={activeSpread}
        editingBlockId={editingBlockId}
        setEditingBlockId={setEditingBlockId}
        blockDuration={blockDuration}
        setBlockDuration={setBlockDuration}
        blockDate={blockDate}
        setBlockDate={setBlockDate}
        completePrompt={completePrompt}
        confirmLocalDelete={confirmLocalDelete}
        setConfirmLocalDelete={setConfirmLocalDelete}
        showPropagationView={showPropagationView}
        setShowPropagationView={setShowPropagationView}
        onBack={() => {
          setSurface('list');
          setCompletePrompt(null);
          setConfirmLocalDelete(false);
          setEditingBlockId(null);
        }}
        onCompleteTask={handleCompleteTask}
        onMoveTomorrow={handleMoveTomorrow}
        onProposeDeadline={handleProposeDeadline}
        onProposeBlockEdit={handleProposeBlockEdit}
        onConfirmSpread={handleConfirmSpread}
        onCancelSpread={handleCancelSpread}
        onCompleteBlock={handleCompleteBlock}
        onInAppDelete={handleInAppDelete}
        onRetryPropagation={handleRetryPropagation}
      />
    );
  }

  const isEmpty = !loading && listData.items.length === 0;
  const screenId = loading
    ? '51-tasks-loading'
    : isEmpty
      ? '51-tasks-empty'
      : view === 'completed'
        ? '50-tasks-completed'
        : '49-tasks-open';

  const pageTitle = loading
    ? t('tasks.loadingHeading')
    : isEmpty
      ? t('tasks.emptyHeading')
      : view === 'completed'
        ? t('tasks.completedHeading')
        : t('tasks.openHeading');

  const pageSub = loading
    ? t('tasks.loadingSub')
    : isEmpty
      ? t('tasks.emptySub')
      : view === 'completed'
        ? t('tasks.completedSub')
        : t('tasks.openSub');

  const selectedRow = listData.items.find((it) => it.id === selectedId) || null;
  const previewDetail = detail && detail.id === selectedId ? detail : null;
  const previewSteps = previewDetail?.sub_blocks || [];

  return (
    <div className="dp-tsk-root" dir={dir} data-screen={screenId}>
      {/* Header (x=260, y=44 kicker, Fraunces 30 italic title, italic sub) */}
      <div className="dp-tsk-header-block">
        <div className="dp-tsk-kicker">{t('tasks.title')}</div>
        <h1 className="dp-tsk-title">{pageTitle}</h1>
        <p className="dp-tsk-subtitle">{pageSub}</p>
      </div>

      {notice && (
        <div className={`dp-tsk-notice${noticeErr ? ' dp-tsk-notice--error' : ''}`}>
          {notice}
        </div>
      )}

      {/* Indented body column starting at +40px (x=300 on 1100w) matching 49/50/51 SVGs */}
      <div className="dp-tsk-body">
        {/* Tabs: Open | Completed History */}
        <div className="dp-tsk-tabs" role="tablist" aria-label={t('tasks.title')}>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'open'}
            className={`dp-tsk-tab${view === 'open' ? ' is-active' : ''}`}
            onClick={() => {
              setView('open');
              setPage(1);
            }}
          >
            {t('tasks.tabOpen')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'completed'}
            className={`dp-tsk-tab${view === 'completed' ? ' is-active' : ''}`}
            onClick={() => {
              setView('completed');
              setPage(1);
            }}
          >
            {t('tasks.tabCompleted')}
          </button>
        </div>

        {/* Sub-header row: Tasks + Capture task link (x=300..820) */}
        <div className="dp-tsk-subhead">
          <span className="dp-tsk-subhead-label">{t('tasks.title')}</span>
          <div className="dp-tsk-subhead-actions">
            {deckTasks.length > 0 && (
              <button
                type="button"
                className="dp-tsk-link-btn"
                onClick={() => setSurface('deck')}
              >
                {t('tasks.openDeckBtn', { count: deckTasks.length })}
              </button>
            )}
            {onOpenAddTask && (
              <button type="button" className="dp-tsk-link-btn" onClick={onOpenAddTask}>
                {t('day.captureTask')}
              </button>
            )}
          </div>
        </div>

        {/* Filter bar: 240px search + 140px sources + 120px hard toggle */}
        <div className="dp-tsk-filters">
          <input
            className="dp-tsk-field dp-tsk-field--search"
            placeholder={t('tasks.filterTitlePlaceholder')}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
          <select
            className="dp-tsk-field dp-tsk-field--source"
            aria-label={t('tasks.allSources')}
            value={providerFilter}
            onChange={(e) => {
              setProviderFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">{t('tasks.allSources')}</option>
            <option value="google">Google</option>
            <option value="notion">Notion</option>
            <option value="jira">Jira</option>
          </select>
          <button
            type="button"
            className={`dp-tsk-field dp-tsk-field--hard${hardOnly ? ' is-active' : ''}`}
            aria-pressed={hardOnly}
            onClick={() => {
              setHardOnly((v) => !v);
              setPage(1);
            }}
          >
            {t('tasks.hardDeadlines')}
          </button>
        </div>

        {/* Main content area */}
        {loading ? (
          <div className="dp-tsk-empty-card">{t('tasks.loading')}</div>
        ) : isEmpty ? (
          <div className="dp-tsk-empty-card">
            {view === 'open' ? t('tasks.emptyOpen') : t('tasks.emptyCompleted')}
          </div>
        ) : (
          <div className="dp-tsk-split">
            {/* Left column (420px): Protected soft lavender rows + quiet pager */}
            <div className="dp-tsk-list-col">
              <div className="dp-tsk-list">
                {listData.items.map((task) => {
                  const isSel = selectedId === task.id;
                  const rightMeta =
                    view === 'completed'
                      ? t('tasks.costEnergyLabel', { value: task.actual_cost_total ?? task.price ?? 0 })
                      : t('tasks.blocksProgress', {
                          done: task.progress?.completed_blocks || 0,
                          total: task.progress?.total_blocks || 0,
                          pct: task.progress?.percent || 0,
                        });

                  return (
                    <div
                      key={task.id}
                      role="button"
                      tabIndex={0}
                      className={`dp-tsk-row${isSel ? ' is-selected' : ''}`}
                      onClick={() => setSelectedId(task.id)}
                      onDoubleClick={() => {
                        setSelectedId(task.id);
                        setSurface('detail');
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setSelectedId(task.id);
                        }
                      }}
                    >
                      <div className="dp-tsk-row-top">
                        <span className="dp-tsk-row-title" dir="auto">{task.title}</span>
                        <span className="dp-tsk-row-metric">{rightMeta}</span>
                      </div>

                      <div className="dp-tsk-chips">
                        {view === 'completed' ? (
                          <>
                            {task.completed_at && (
                              <span className="dp-tsk-chip">
                                {t('tasks.finishedLabel', {
                                  date: formatShortDate(task.completed_at, lang, t('tasks.noDeadline')),
                                })}
                              </span>
                            )}
                            {task.pp_awarded > 0 && (
                              <span className="dp-tsk-chip">+{task.pp_awarded} PP</span>
                            )}
                          </>
                        ) : (
                          <>
                            {task.hard_deadline && (
                              <span className="dp-tsk-chip">{t('tasks.hardBadge')}</span>
                            )}
                            {task.deadline && (
                              <span className="dp-tsk-chip">
                                {formatShortDate(task.deadline, lang, t('tasks.noDeadline'), t('day.dueToday'))}
                              </span>
                            )}
                            {task.price != null ? (
                              <span className="dp-tsk-chip">
                                {task.price} {t('common.energy')}
                              </span>
                            ) : (
                              !task.moved_from_date && (
                                <span className="dp-tsk-chip">{t('tasks.noPriceYet')}</span>
                              )
                            )}
                            {task.has_propagation_divergence && (
                              <span className="dp-tsk-chip">{t('tasks.syncRetryNeeded')}</span>
                            )}
                            {task.moved_from_date && (
                              <span className="dp-tsk-chip">
                                {t('tasks.movedFromLabel', { date: task.moved_from_date })}
                              </span>
                            )}
                            {(task.linked_services || []).map((l, idx) => (
                              <span key={idx} className="dp-tsk-chip">{l.provider}</span>
                            ))}
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

              <div className="dp-tsk-pager">
                <span>
                  {t('tasks.pageSummary', {
                    page: listData.page,
                    totalPages: listData.total_pages,
                    tasksPhrase: tp('plural.tasks', listData.total),
                  })}
                </span>
                {(listData.has_prev || listData.has_next) && (
                  <div className="dp-tsk-pager-btns">
                    <button
                      type="button"
                      className="dp-tsk-link-btn"
                      disabled={!listData.has_prev}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      {t('common.previous')}
                    </button>
                    <button
                      type="button"
                      className="dp-tsk-link-btn"
                      disabled={!listData.has_next}
                      onClick={() => setPage((p) => p + 1)}
                    >
                      {t('common.next')}
                    </button>
                  </div>
                )}
              </div>
            </div>

            {/* Right column (320px): Cream SELECTED TASK preview panel (card-bg, rx 14, lift shadow) */}
            {selectedRow && (
              <aside className="dp-tsk-preview-panel" aria-label={t('tasks.selectedTask')}>
                <div className="dp-tsk-preview-kicker">{t('tasks.selectedTask')}</div>
                <h2 className="dp-tsk-preview-title" dir="auto">{selectedRow.title}</h2>
                <div className="dp-tsk-preview-meta" dir="auto">
                  {selectedRow.category ? `${selectedRow.category} · ` : ''}
                  {formatPreviewDue(selectedRow.deadline, lang, t)}
                </div>

                <div className="dp-tsk-preview-steps-label">
                  {t('tasks.stepsPreviewMeta', {
                    count: previewSteps.length || selectedRow.progress?.total_blocks || 0,
                  })}
                </div>

                <div className="dp-tsk-preview-steps">
                  {detailLoading && previewSteps.length === 0 ? (
                    <span className="dp-tsk-preview-meta">{t('tasks.loadingDetail')}</span>
                  ) : (
                    previewSteps.slice(0, 5).map((blk) => (
                      <div key={blk.id} className="dp-tsk-preview-step" dir="auto">
                        {blk.title}
                      </div>
                    ))
                  )}
                </div>

                <button
                  type="button"
                  className="dp-tsk-link-btn dp-tsk-open-link"
                  onClick={() => setSurface('detail')}
                >
                  {t('tasks.openTheTask')}
                </button>
              </aside>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
