import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalOrb from '../Orb/DopaPalOrb';
import DraftCard from '../DraftCard/DraftCard';
import { useTheme } from '../../contexts/ThemeContext';
import './SyncQueue.css';

function formatQueueDate(dateStr, deadlineIso) {
  if (deadlineIso) {
    const d = new Date(deadlineIso);
    if (!Number.isNaN(d.getTime())) {
      return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
    }
  }
  if (dateStr) {
    const d = new Date(`${dateStr}T12:00:00`);
    if (!Number.isNaN(d.getTime())) {
      return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
    }
    return dateStr;
  }
  return 'No date';
}

function formatSubSource(item) {
  if (item.sub_source === 'google_tasks') return 'Google · Tasks';
  if (item.sub_source === 'google_calendar') return 'Google · Calendar';
  return item.provider_label || item.provider;
}

function formatNextAttempt(iso) {
  if (!iso) return 'next scheduled run';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/**
 * Flow 4: The Daily Sync Queue — UI/UX Design v1.4 Screen 7 of 13 (FR-SYN-01..13, AC-SYN-01..06).
 *
 * - Presents items from Google, Notion, and Jira grouped by service, ordered by parser confidence by default.
 * - Never creates a task until the person keeps an item AND confirms the resulting Flow 1 DraftCard.
 * - Dismissing asks "Not real work" vs "Not mine" in one inline control and never writes to the source service.
 * - Reports any failed service as one line with next attempt while keeping other services' items usable.
 */
export default function SyncQueueView({ onTasksChanged }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [queueData, setQueueData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [dismissPromptId, setDismissPromptId] = useState(null);
  const [activeDraftsByItem, setActiveDraftsByItem] = useState({});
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
      setFeedback('Sync complete. Nothing was added to your tasks.');
    } catch (err) {
      setFeedback(err?.response?.data?.detail || 'Could not complete sync right now.');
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
      await loadQueue();
    } finally {
      setBusyId(null);
    }
  };

  const totalCount = queueData?.total_count ?? 0;
  const order = queueData?.order || 'confidence';
  const groups = queueData?.groups || [];
  const failures = queueData?.failures || [];
  const openKeptEntries = Object.entries(activeDraftsByItem);

  return (
    <div className="dp-sq-root">
      <header className="dp-sq-header">
        <div>
          <span className="dp-sq-kicker">Daily sync queue</span>
          <h1 className="dp-sq-title">
            {loading
              ? 'Reading your sync queue…'
              : totalCount > 0
                ? `${totalCount} ${totalCount === 1 ? 'item' : 'items'} found today`
                : 'Nothing new waiting in the queue'}
          </h1>
          <p className="dp-sq-sub">
            Items from Google, Notion, and Jira wait here until you keep or dismiss them. Nothing becomes a task on its own.
          </p>
        </div>

        <div className="dp-sq-header-right">
          <button
            type="button"
            className="dp-sq-run-btn"
            disabled={running}
            onClick={handleRunSync}
          >
            {running ? 'Syncing…' : 'Run sync now'}
          </button>
          <DopaPalOrb
            state={running ? 'thinking' : 'idle'}
            material={orbMaterial}
            paletteId={orbPalette}
            size={60}
            reducedMotion={reducedMotion}
          />
        </div>
      </header>

      {/* Order controls (FR-SYN-04, AC-SYN-02) */}
      <div className="dp-sq-controls">
        <div className="dp-sq-order-group" role="group" aria-label="Order sync queue">
          <span className="dp-sq-order-label">Order by</span>
          {[
            { id: 'confidence', label: 'Confidence' },
            { id: 'date', label: 'Date' },
            { id: 'service', label: 'Service' },
          ].map(opt => (
            <button
              key={opt.id}
              type="button"
              className={`dp-sq-order-btn${order === opt.id ? ' active' : ''}`}
              disabled={busyId === 'order'}
              onClick={() => handleChangeOrder(opt.id)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {feedback && <span className="dp-sq-sub" style={{ margin: 0 }}>{feedback}</span>}
      </div>

      {/* Per-service failure lines (FR-SYN-10, AC-SYN-06) */}
      {failures.length > 0 && (
        <section className="dp-sq-failures" aria-label="Sync service failures">
          {failures.map(f => (
            <div key={f.provider} className="dp-sq-failure-line">
              <span>
                <span className="dp-sq-failure-svc">{f.label}:</span> {f.error}
              </span>
              <span className="dp-sq-failure-next">
                Next attempt: {formatNextAttempt(f.next_attempt_at)}
              </span>
            </div>
          ))}
        </section>
      )}

      {/* Kept items currently open as Flow 1 DraftCards (FR-SYN-07, AC-SYN-04) */}
      {openKeptEntries.length > 0 && (
        <section className="dp-sq-drafts-section" aria-label="Kept drafts awaiting confirmation">
          <h2 className="dp-sq-section-heading">
            Kept — confirm draft to add to tasks ({openKeptEntries.length})
          </h2>
          {openKeptEntries.map(([itemId, draft]) => (
            <DraftCard
              key={draft.id}
              draft={draft}
              disabled={busyId === itemId}
              onSyncDraft={(draftId, patch) => handleSyncDraft(itemId, draftId, patch)}
              onConfirm={(d, patch, allowNoDeadline) => handleConfirmDraft(itemId, d, patch, allowNoDeadline)}
              onDiscard={(draftId) => handleDiscardDraft(itemId, draftId)}
            />
          ))}
        </section>
      )}

      {/* Queued items grouped by service (FR-SYN-02, FR-SYN-03) */}
      {!loading && groups.length === 0 ? (
        <div className="dp-sq-empty-card">
          <p className="dp-sq-empty-serif">
            {queueData?.empty_message || 'Nothing new was found today.'}
          </p>
          <p className="dp-sq-empty-sub">
            Connected services: {(queueData?.connected_services || []).length > 0
              ? queueData.connected_services.join(', ')
              : 'none yet (connect Google, Notion, or Jira in Settings).'}
          </p>
        </div>
      ) : (
        <div className="dp-sq-groups">
          {groups.map(group => (
            <section key={group.provider} className="dp-sq-group" aria-label={group.label}>
              <div className="dp-sq-group-head">
                <h2 className="dp-sq-group-title">{group.label}</h2>
                <span className="dp-sq-group-count">
                  {group.count} {group.count === 1 ? 'item' : 'items'}
                </span>
              </div>

              <div className="dp-sq-list">
                {group.items.map(item => {
                  const pct = Math.round((Number(item.confidence) || 0) * 100);
                  const askingReason = dismissPromptId === item.item_id;
                  return (
                    <article key={item.item_id} className="dp-sq-row">
                      <div className="dp-sq-row-main">
                        <div className="dp-sq-row-info">
                          <div className="dp-sq-row-title-line">
                            <span className="dp-sq-svc-chip">{formatSubSource(item)}</span>
                            <span className="dp-sq-item-title" dir="auto">{item.title}</span>
                          </div>
                          <div className="dp-sq-item-meta">
                            <span>{formatQueueDate(item.item_date, item.deadline_at)}</span>
                            <span>·</span>
                            <span className="dp-sq-conf-chip">{pct}% parser confidence</span>
                            {item.interest_tag && (
                              <>
                                <span>·</span>
                                <span>{item.interest_tag}</span>
                              </>
                            )}
                          </div>
                        </div>

                        <div className="dp-sq-row-actions">
                          <button
                            type="button"
                            className="dp-sq-keep-btn"
                            disabled={busyId === item.item_id}
                            onClick={() => handleKeepItem(item.item_id)}
                          >
                            Keep
                          </button>

                          {!askingReason ? (
                            <button
                              type="button"
                              className="dp-sq-dismiss-btn"
                              disabled={busyId === item.item_id}
                              onClick={() => setDismissPromptId(item.item_id)}
                            >
                              Dismiss
                            </button>
                          ) : (
                            <div className="dp-sq-dismiss-choice" role="group" aria-label="Dismissal reason">
                              <button
                                type="button"
                                className="dp-sq-reason-btn"
                                disabled={busyId === item.item_id}
                                onClick={() => handleDismissItem(item.item_id, 'not_work')}
                              >
                                Not real work
                              </button>
                              <button
                                type="button"
                                className="dp-sq-reason-btn"
                                disabled={busyId === item.item_id}
                                onClick={() => handleDismissItem(item.item_id, 'not_mine')}
                              >
                                Not mine
                              </button>
                              <button
                                type="button"
                                className="dp-sq-dismiss-btn"
                                onClick={() => setDismissPromptId(null)}
                              >
                                Cancel
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}

      <p className="dp-sq-footer-note">
        Dismissing removes an item here permanently and never changes or closes it in Google, Notion, or Jira.
      </p>
    </div>
  );
}
