import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import ProposalCard, { formatProposalKindLabel, formatProposalTimestamp } from './ProposalCard';
import './Proposals.css';

/**
 * Pure presentation surface for 67-proposals-inbox-b and 68-proposals-inbox-empty-b.
 * Shares the v1.1 Purple & White header and underline tab bar with Conversation (65, 66).
 */
export function PendingProposalsSurface({
  proposals = [],
  history = [],
  historyCount = null,
  loading = false,
  showHistory = false,
  onToggleHistory,
  onRefresh,
  onReviewProposal,
  onOpenConversation,
  t,
  lang,
  dir,
}) {
  const isEmpty = !loading && proposals.length === 0;
  const resolvedHistoryCount = historyCount != null ? historyCount : history.length;

  return (
    <div
      className="dp-ast-page"
      dir={dir}
      data-screen={isEmpty ? '68-proposals-inbox-empty' : '67-proposals-inbox'}
    >
      <header className="dp-ast-header">
        <span className="dp-ast-kicker">{t('assistant.kicker')}</span>
        <div className="dp-ast-header-row">
          <h1 className="dp-ast-title">{t('assistant.inboxTitle')}</h1>
          <button type="button" className="dp-ast-top-action" onClick={onRefresh}>
            {t('common.refresh')}
          </button>
        </div>
        {!isEmpty && (
          <p className="dp-ast-sub">{t('assistant.inboxSub')}</p>
        )}
      </header>

      <div className="dp-ast-tabs" role="tablist" aria-label={t('assistant.kicker')}>
        <button
          type="button"
          role="tab"
          aria-selected={false}
          className="dp-ast-tab"
          onClick={onOpenConversation}
        >
          {t('assistant.tabConversation')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={true}
          className="dp-ast-tab is-active has-badge"
        >
          <span>{t('assistant.tabPending')}</span>
          <span className="dp-ast-tab-count">{proposals.length}</span>
        </button>
      </div>

      {isEmpty ? (
        <section className="dp-prop-empty-card" aria-label={t('assistant.emptyInboxTitle')}>
          <h2 className="dp-prop-empty-serif">{t('assistant.emptyInboxTitle')}</h2>
          <p className="dp-prop-empty-sub">{t('assistant.emptyInboxSub')}</p>
          <button
            type="button"
            className="dp-prop-open-chat-btn"
            onClick={onOpenConversation}
          >
            {t('assistant.openConversation')}
          </button>
        </section>
      ) : (
        <div className="dp-ast-body">
          <div className="dp-prop-summary-stack">
            {proposals.map((p) => {
              const id = p.proposal_id || p.id;
              const expiry = p.expiry_label || formatProposalTimestamp(p.expires_at, lang);
              return (
                <article key={id} className="dp-prop-summary-card">
                  <div className="dp-prop-summary-head">
                    <div className="dp-prop-badges">
                      <span className="dp-prop-kind">{formatProposalKindLabel(p.tool_name, t)}</span>
                      <span className="dp-prop-state dp-prop-state--pending">
                        {t('assistant.waitingConfirm')}
                      </span>
                      {expiry && <span className="dp-prop-expiry">{expiry}</span>}
                    </div>
                    <button
                      type="button"
                      className="dp-prop-review-btn"
                      onClick={() => onReviewProposal && onReviewProposal(p)}
                    >
                      {t('assistant.review')}
                    </button>
                  </div>
                  <h2 className="dp-prop-summary-title" dir="auto">{p.summary}</h2>
                  {p.reason && (
                    <p className="dp-prop-summary-reason" dir="auto">{p.reason}</p>
                  )}
                </article>
              );
            })}
          </div>

          {resolvedHistoryCount > 0 && (
            <section className="dp-prop-history-section" aria-label={t('assistant.tabPending')}>
              <button
                type="button"
                className="dp-prop-history-toggle"
                onClick={onToggleHistory}
              >
                {showHistory
                  ? t('assistant.hideEarlier', { count: resolvedHistoryCount })
                  : t('assistant.showEarlier', { count: resolvedHistoryCount })}
              </button>
              {showHistory && history.length > 0 && (
                <div className="dp-prop-summary-stack">
                  {history.map((p) => {
                    const id = p.proposal_id || p.id;
                    const st = p.is_expired ? 'expired' : (p.state || p.status || 'expired');
                    const expiry = p.expiry_label || formatProposalTimestamp(p.resolved_at || p.expires_at, lang);
                    return (
                      <article key={id} className="dp-prop-summary-card">
                        <div className="dp-prop-summary-head">
                          <div className="dp-prop-badges">
                            <span className="dp-prop-kind">{formatProposalKindLabel(p.tool_name, t)}</span>
                            <span className={`dp-prop-state dp-prop-state--${st}`}>
                              {st === 'expired'
                                ? t('assistant.stateExpired')
                                : st === 'accepted'
                                  ? t('assistant.stateAccepted')
                                  : t('assistant.stateCancelled')}
                            </span>
                            {expiry && <span className="dp-prop-expiry">{expiry}</span>}
                          </div>
                          <button
                            type="button"
                            className="dp-prop-review-btn"
                            onClick={() => onReviewProposal && onReviewProposal(p)}
                          >
                            {t('assistant.review')}
                          </button>
                        </div>
                        <h2 className="dp-prop-summary-title" dir="auto">{p.summary}</h2>
                        {p.reason && (
                          <p className="dp-prop-summary-reason" dir="auto">{p.reason}</p>
                        )}
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * Flow 5 + Flow 8 Run 6: Pending Proposals Screen (ProposalInbox — SRS v1.4 FR-AST-06, AC-AST-04).
 *
 * - Lists every live pending proposal as a scannable lifted card (67) or empty card (68).
 * - Clicking Review opens the single-proposal change-set view (69 / 70 / 71) with Back to inbox.
 */
export default function PendingProposalsView({
  onTasksChanged,
  onOpenConversation,
  onCountChanged,
}) {
  const { t, lang, dir, direction } = useLanguage();
  const effectiveDir = dir || direction || 'ltr';
  const [proposals, setProposals] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showHistory, setShowHistory] = useState(false);
  const [selectedProposal, setSelectedProposal] = useState(null);

  const loadInbox = useCallback(async () => {
    try {
      const res = await api.getAssistantProposals(true);
      const nextProps = Array.isArray(res?.proposals) ? res.proposals : [];
      const nextHist = Array.isArray(res?.history) ? res.history : [];
      setProposals(nextProps);
      setHistory(nextHist);
      if (onCountChanged) onCountChanged(nextProps.length);
    } catch {
      // Keep prior state if offline
    } finally {
      setLoading(false);
    }
  }, [onCountChanged]);

  useEffect(() => {
    loadInbox();
  }, [loadInbox]);

  const handleAccepted = async () => {
    setSelectedProposal(null);
    await loadInbox();
    if (onTasksChanged) onTasksChanged();
  };

  const handleCancelled = async () => {
    setSelectedProposal(null);
    await loadInbox();
  };

  const handleReplaced = async (_oldId, newProp) => {
    await loadInbox();
    if (newProp) {
      setSelectedProposal(newProp);
    } else {
      setSelectedProposal(null);
    }
  };

  if (selectedProposal) {
    return (
      <ProposalCard
        key={selectedProposal.proposal_id || selectedProposal.id}
        proposal={selectedProposal}
        mode="page"
        onBack={() => setSelectedProposal(null)}
        onAccepted={handleAccepted}
        onCancelled={handleCancelled}
        onProposalReplaced={handleReplaced}
      />
    );
  }

  return (
    <PendingProposalsSurface
      proposals={proposals}
      history={history}
      loading={loading}
      showHistory={showHistory}
      onToggleHistory={() => setShowHistory(v => !v)}
      onRefresh={loadInbox}
      onReviewProposal={(p) => setSelectedProposal(p)}
      onOpenConversation={onOpenConversation}
      t={t}
      lang={lang}
      dir={effectiveDir}
    />
  );
}
