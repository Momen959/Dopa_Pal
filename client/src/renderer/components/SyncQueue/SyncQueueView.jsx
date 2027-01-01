import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import DraftCard from '../DraftCard/DraftCard';
import SyncDeckView from './SyncDeckView';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import './SyncQueue.css';

function formatQueueDate(dateStr, deadlineIso, lang, noDateLabel, displayDate) {
  if (displayDate) return displayDate;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  if (deadlineIso) {
    const d = new Date(deadlineIso);
    if (!Number.isNaN(d.getTime())) {
      return d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
    }
  }
  if (dateStr) {
    const d = new Date(`${dateStr}T12:00:00`);
    if (!Number.isNaN(d.getTime())) {
      return d.toLocaleDateString(bcp47, { weekday: 'short', day: 'numeric', month: 'short' });
    }
    return dateStr;
  }
  return noDateLabel;
}

function formatSubSource(item) {
  if (item.source_chip) return item.source_chip;
  if (item.sub_source === 'google_tasks') return 'Tasks';
  if (item.sub_source === 'google_calendar') return 'Calendar';
  return item.provider_label || item.provider;
}

function formatNextAttempt(iso, lang) {
  if (!iso) return '';
  if (/^\d{1,2}:\d{2}$/.test(String(iso))) return String(iso);
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleTimeString(bcp47, { hour: '2-digit', minute: '2-digit' });
}

/**
 * Pure presentational Daily Sync Queue surface covering all 6 Run 5a states
 * on the unified v1.0 Purple & White shell:
 *   - 81-sync-queue-b              (kept banner + grouped service rows)
 *   - 82-sync-queue-loading-b      (single quiet reading card)
 *   - 83-sync-queue-empty-b        (empty card with connected services + Run sync now)
 *   - 84-sync-queue-empty-none-b   (empty card with none connected hint + Run sync now)
 *   - 85-sync-queue-failure-b      (blush failure box with next attempt + remaining groups)
 *   - 86-sync-queue-reason-b       (inline full-width dismiss reason strip under row)
 *
 * Satisfies SRS v1.4 FR-SYN-01..13, AC-SYN-01..06.
 */
export function SyncQueueSurface({
  t,
  lang = 'en',
  dir,
  direction,
  orbMaterial,
  orbPalette,
  reducedMotion,
  queueData = null,
  loading = false,
  running = false,
  busyId = null,
  dismissPromptId = null,
  setDismissPromptId,
  activeDraftsByItem = {},
  expandedDraftId = null,
  setExpandedDraftId,
  feedback = '',
  onChangeOrder,
  onRunSync,
  onKeepItem,
  onDismissItem,
  onSyncDraft,
  onConfirmDraft,
  onDiscardDraft,
}) {
  const effectiveDir = dir || direction || 'ltr';
  const order = queueData?.order || 'confidence';
  const groups = queueData?.groups || [];
  const failures = queueData?.failures || [];
  const connectedServices = queueData?.connected_services || [];
  const keptEntries = Object.entries(activeDraftsByItem);

  const isEmpty = !loading && groups.length === 0;
  const hasFailures = failures.length > 0;
  const hasDismissOpen = Boolean(dismissPromptId);

  const screenId = loading
    ? '82-sync-queue-loading'
    : isEmpty
      ? (connectedServices.length > 0 ? '83-sync-queue-empty' : '84-sync-queue-empty-none')
      : hasFailures
        ? '85-sync-queue-failure'
        : hasDismissOpen
          ? '86-sync-queue-reason'
          : '81-sync-queue';

  const subtitle = loading
    ? t('sync.subLoading')
    : isEmpty
      ? t('sync.subEmpty')
      : hasFailures
        ? t('sync.subFailure')
        : hasDismissOpen
          ? t('sync.subReason')
          : t('sync.subDefault');

  return (
    <div className="dp-sq-root" dir={effectiveDir} data-screen={screenId}>
      <header className="dp-sq-header">
        <span className="dp-sq-kicker">{t('sync.kickerShort')}</span>
        <h1 className="dp-sq-title">{t('sync.pageTitle')}</h1>
        <p className="dp-sq-sub">{subtitle}</p>
      </header>

      {/* Order pills + Run sync now CTA with inline mini bubble */}
      <div className="dp-sq-controls">
        <div className="dp-sq-order-row" role="group" aria-label={t('sync.orderBy')}>
          <span className="dp-sq-order-label">{t('sync.orderBy')}</span>
          {[
            { id: 'confidence', label: t('sync.orderConfidence') },
            { id: 'date', label: t('sync.orderDate') },
            { id: 'service', label: t('sync.orderService') },
          ].map(opt => (
            <button
              key={opt.id}
              type="button"
              className={`dp-sq-order-pill${order === opt.id ? ' active' : ''}`}
              aria-pressed={order === opt.id}
              disabled={busyId === 'order'}
              onClick={() => onChangeOrder?.(opt.id)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="dp-sq-controls-end">
          {feedback && <span className="dp-sq-feedback" role="status">{feedback}</span>}
          <button
            type="button"
            className="dp-sq-run-pill"
            disabled={running}
            onClick={() => onRunSync?.()}
          >
            <span className="dp-sq-run-label">{running ? t('sync.syncing') : t('sync.runNow')}</span>
            <span className="dp-sq-run-bubble" aria-hidden="true">
              <DopaPalBubble
                state={running ? 'thinking' : 'idle'}
                material={orbMaterial}
                paletteId={orbPalette}
                size={22}
                reducedMotion={reducedMotion}
              />
            </span>
          </button>
        </div>
      </div>

      {/* 85-sync-queue-failure-b: blush failure panel with next attempt (FR-SYN-10, AC-SYN-06) */}
      {hasFailures && (
        <section className="dp-sq-failures" role="alert" aria-label={t('sync.kickerShort')}>
          {failures.map(f => (
            <div key={f.provider} className="dp-sq-failure-row">
              <span className="dp-sq-failure-text" dir="auto">
                <strong className="dp-sq-failure-svc">{f.label}:</strong> {f.error}
              </span>
              <span className="dp-sq-failure-next">
                {t('sync.nextAttempt', { time: formatNextAttempt(f.next_attempt_at, lang) })}
              </span>
            </div>
          ))}
        </section>
      )}

      {/* Kept Today bar + expandable Flow 1 DraftCard (FR-SYN-07, AC-SYN-04) */}
      {!loading && keptEntries.length > 0 && (
        <section className="dp-sq-kept-section" aria-label={t('sync.keptTodayCount', { count: keptEntries.length })}>
          <span className="dp-sq-kept-kicker">
            {t('sync.keptTodayCount', { count: keptEntries.length })}
          </span>
          <div className="dp-sq-kept-stack">
            {keptEntries.map(([itemId, draft]) => {
              const isExpanded = expandedDraftId === itemId;
              return (
                <div key={draft.id || itemId} className="dp-sq-kept-entry">
                  <div className="dp-sq-kept-bar">
                    <span className="dp-sq-kept-title dp-bidi-auto" dir="auto">
                      {draft.title}
                    </span>
                    <span className="dp-sq-draft-pill">{t('sync.draftBadge')}</span>
                    <button
                      type="button"
                      className="dp-sq-open-draft-btn"
                      aria-expanded={isExpanded}
                      onClick={() => setExpandedDraftId?.(isExpanded ? null : itemId)}
                    >
                      {isExpanded ? t('sync.hideDraft') : t('sync.openDraft')}
                    </button>
                  </div>
                  {isExpanded && (
                    <div className="dp-sq-kept-draft-wrap">
                      <DraftCard
                        draft={draft}
                        disabled={busyId === itemId}
                        onSyncDraft={(draftId, patch) => onSyncDraft?.(itemId, draftId, patch)}
                        onConfirm={(d, patch, allowNoDeadline) => onConfirmDraft?.(itemId, d, patch, allowNoDeadline)}
                        onDiscard={(draftId) => onDiscardDraft?.(itemId, draftId)}
                      />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* 82-sync-queue-loading-b | 83/84-sync-queue-empty | 81/85/86 service groups */}
      {loading ? (
        <section className="dp-sq-state-card dp-sq-state-card--loading" role="status" aria-live="polite">
          <p className="dp-sq-state-serif">{t('sync.reading')}</p>
        </section>
      ) : isEmpty ? (
        <section className="dp-sq-state-card dp-sq-state-card--empty">
          <p className="dp-sq-state-serif">
            {queueData?.empty_message || t('sync.emptyDefault')}
          </p>
          <p className="dp-sq-state-sub" dir="auto">
            {t('sync.connectedServices')}{' '}
            {connectedServices.length > 0
              ? connectedServices.join(', ')
              : t('sync.noneConnected')}
          </p>
          <div className="dp-sq-empty-actions">
            <button
              type="button"
              className="dp-sq-empty-run-btn"
              disabled={running}
              onClick={() => onRunSync?.()}
            >
              {running ? t('sync.syncing') : t('sync.runNow')}
            </button>
          </div>
        </section>
      ) : (
        <>
          <div className="dp-sq-groups">
            {groups.map(group => (
              <section key={group.provider} className="dp-sq-group" aria-label={group.label}>
                <div className="dp-sq-group-head">
                  <h2 className="dp-sq-group-title">{group.label}</h2>
                  <span className="dp-sq-group-count">{group.count ?? group.items.length}</span>
                </div>

                <div className="dp-sq-list">
                  {group.items.map(item => {
                    const pct = Math.round((Number(item.confidence) || 0) * 100);
                    const askingReason = dismissPromptId === item.item_id;
                    return (
                      <article key={item.item_id} className="dp-sq-row">
                        <div className="dp-sq-row-grid">
                          <span className="dp-sq-svc-chip">{formatSubSource(item)}</span>
                          <span className="dp-sq-item-title dp-bidi-auto" dir="auto">{item.title}</span>
                          <span className="dp-sq-item-date">
                            {formatQueueDate(item.item_date, item.deadline_at, lang, t('sync.noDate'), item.display_date)}
                          </span>
                          <span className="dp-sq-conf-pill">{t('sync.parserConfidence', { pct })}</span>
                          <span className="dp-sq-item-tag" dir="auto">{item.interest_tag || ''}</span>
                          <div className="dp-sq-row-actions">
                            <button
                              type="button"
                              className="dp-sq-keep-link"
                              disabled={busyId === item.item_id}
                              onClick={() => onKeepItem?.(item.item_id)}
                            >
                              {t('sync.keep')}
                            </button>
                            <button
                              type="button"
                              className="dp-sq-dismiss-link"
                              disabled={busyId === item.item_id}
                              onClick={() => setDismissPromptId?.(askingReason ? null : item.item_id)}
                            >
                              {t('sync.dismiss')}
                            </button>
                          </div>
                        </div>

                        {/* 86-sync-queue-reason-b: inline reason bar directly beneath the row */}
                        {askingReason && (
                          <div className="dp-sq-reason-bar" role="group" aria-label={t('sync.dismiss')}>
                            <span className="dp-sq-reason-prompt" dir="auto">
                              {t('sync.dismissingPrompt', { title: item.title })}
                            </span>
                            <div className="dp-sq-reason-pills">
                              <button
                                type="button"
                                className="dp-sq-reason-pill"
                                disabled={busyId === item.item_id}
                                onClick={() => onDismissItem?.(item.item_id, 'not_work')}
                              >
                                {t('sync.notRealWork')}
                              </button>
                              <button
                                type="button"
                                className="dp-sq-reason-pill"
                                disabled={busyId === item.item_id}
                                onClick={() => onDismissItem?.(item.item_id, 'not_mine')}
                              >
                                {t('sync.notMine')}
                              </button>
                            </div>
                            <button
                              type="button"
                              className="dp-sq-reason-cancel"
                              onClick={() => setDismissPromptId?.(null)}
                            >
                              {t('common.cancel')}
                            </button>
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              </section>
            ))}
          </div>

          <p className="dp-sq-footer-note">{t('sync.footerNote')}</p>
        </>
      )}
    </div>
  );
}

/**
 * Flow 4: The Daily Sync Queue (SRS v1.4 FR-SYN-01..13, AC-SYN-01..06, 6-sync/81..86).
 */
export default function SyncQueueView({ onTasksChanged }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, lang, dir, direction } = useLanguage();
  const [queueData, setQueueData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [dismissPromptId, setDismissPromptId] = useState(null);
  const [activeDraftsByItem, setActiveDraftsByItem] = useState({});
  const [expandedDraftId, setExpandedDraftId] = useState(null);
  const [deckMode, setDeckMode] = useState(false);
  const [feedback, setFeedback] = useState('');

  const loadQueue = useCallback(async () => {
    try {
      const res = await api.getSyncQueue();
      setQueueData(res);
      const pendingMap = {};
      for (const kept of res?.kept_pending || []) {
        if (kept?.draft) pendingMap[kept.item_id] = kept.draft;
      }
      setActiveDraftsByItem(pendingMap);
    } catch {
      // Keep previous state if offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadQueue();
  }, [loadQueue]);

  const handleChangeOrder = async (nextOrder) => {
    setBusyId('order');
    try {
      const res = await api.updateSyncQueueOrder(nextOrder);
      setQueueData(res);
    } finally {
      setBusyId(null);
    }
  };

  const handleRunSync = async () => {
    setRunning(true);
    setFeedback('');
    try {
      const res = await api.runSyncQueueNow();
      if (res?.queue) setQueueData(res.queue);
      else await loadQueue();
      setFeedback(t('sync.completeNotice'));
    } catch (err) {
      setFeedback(err?.response?.data?.detail || t('sync.errorNotice'));
    } finally {
      setRunning(false);
    }
  };

  const handleKeepItem = async (itemId) => {
    setBusyId(itemId);
    setDismissPromptId(null);
    try {
      const res = await api.keepSyncQueueItem(itemId);
      if (res?.draft) {
        setActiveDraftsByItem(prev => ({ ...prev, [itemId]: res.draft }));
        setExpandedDraftId(itemId);
      }
      await loadQueue();
    } finally {
      setBusyId(null);
    }
  };

  const handleDismissItem = async (itemId, reason) => {
    setBusyId(itemId);
    try {
      await api.dismissSyncQueueItem(itemId, reason);
      setDismissPromptId(null);
      await loadQueue();
    } finally {
      setBusyId(null);
    }
  };

  const handleSyncDraft = async (itemId, draftId, patch) => {
    const res = await api.updateDraft(draftId, patch);
    if (res?.draft) {
      setActiveDraftsByItem(prev => ({ ...prev, [itemId]: res.draft }));
      return res.draft;
    }
    return null;
  };

  const handleConfirmDraft = async (itemId, draft, patch, allowNoDeadline) => {
    setBusyId(itemId);
    try {
      const upd = await api.updateDraft(draft.id, patch);
      const latest = upd?.draft || draft;
      await api.confirmDraft(latest.id, Boolean(allowNoDeadline || latest.no_deadline_confirmed));
      setActiveDraftsByItem(prev => {
        const copy = { ...prev };
        delete copy[itemId];
        return copy;
      });
      if (expandedDraftId === itemId) setExpandedDraftId(null);
      await loadQueue();
      if (onTasksChanged) onTasksChanged();
    } finally {
      setBusyId(null);
    }
  };

  const handleDiscardDraft = async (itemId, draftId) => {
    setBusyId(itemId);
    try {
      await api.discardDraft(draftId);
      setActiveDraftsByItem(prev => {
        const copy = { ...prev };
        delete copy[itemId];
        return copy;
      });
      if (expandedDraftId === itemId) setExpandedDraftId(null);
      await loadQueue();
    } finally {
      setBusyId(null);
    }
  };

  const flatDeckItems = (queueData?.groups || []).flatMap(g =>
    (g.items || []).map(it => ({ ...it, source_chip: formatSubSource(it) }))
  );

  if (deckMode && flatDeckItems.length > 0) {
    return (
      <SyncDeckView
        items={flatDeckItems}
        busy={busyId != null}
        onKeepItem={handleKeepItem}
        onBack={() => setDeckMode(false)}
      />
    );
  }

  return (
    <SyncQueueSurface
      t={t}
      lang={lang}
      dir={dir}
      direction={direction}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      queueData={queueData}
      loading={loading}
      running={running}
      busyId={busyId}
      dismissPromptId={dismissPromptId}
      setDismissPromptId={setDismissPromptId}
      activeDraftsByItem={activeDraftsByItem}
      expandedDraftId={expandedDraftId}
      setExpandedDraftId={setExpandedDraftId}
      feedback={feedback}
      onChangeOrder={handleChangeOrder}
      onRunSync={handleRunSync}
      onKeepItem={handleKeepItem}
      onDismissItem={handleDismissItem}
      onSyncDraft={handleSyncDraft}
      onConfirmDraft={handleConfirmDraft}
      onDiscardDraft={handleDiscardDraft}
    />
  );
}
