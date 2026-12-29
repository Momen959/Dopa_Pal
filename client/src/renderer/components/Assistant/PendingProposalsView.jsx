import React, { useCallback, useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import ProposalCard from './ProposalCard';
import './Proposals.css';

/**
 * Flow 5: Pending Proposals Screen (ProposalInbox — SRS v1.4 FR-AST-06, AC-AST-04, NFR-DLV-01..02).
 *
 * - Shows every live (unexpired, pending) assistant proposal in one warm-paper view.
 * - Expired proposals never appear in the waiting list; they remain readable in the
 *   collapsible "Earlier" section with their expiry time and cannot be accepted.
 */
export default function PendingProposalsView({ onTasksChanged, embedded = false }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, tp, dir } = useLanguage();
  const [proposals, setProposals] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showHistory, setShowHistory] = useState(false);

  const loadInbox = useCallback(async () => {
    try {
      const res = await api.getAssistantProposals(true);
      setProposals(Array.isArray(res?.proposals) ? res.proposals : []);
      setHistory(Array.isArray(res?.history) ? res.history : []);
    } catch {
      // Keep prior state if offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadInbox();
  }, [loadInbox]);

  const handleAccepted = async () => {
    await loadInbox();
    if (onTasksChanged) onTasksChanged();
  };

  const handleCancelled = async () => {
    await loadInbox();
  };

  const handleReplaced = async () => {
    await loadInbox();
  };

  return (
    <div className="dp-prop-root" dir={dir} style={embedded ? { padding: '20px 26px 34px' } : undefined}>
      <header className="dp-prop-header">
        <div>
          <span className="dp-prop-kicker">{t('assistant.inboxKicker')}</span>
          <h1 className="dp-prop-title">
            {loading
              ? t('assistant.checkingProposals')
              : proposals.length > 0
                ? t('assistant.waitingCount', { proposalsPhrase: tp('plural.proposals', proposals.length) })
                : t('assistant.noPending')}
          </h1>
          <p className="dp-prop-sub">
            {t('assistant.inboxSub')}
          </p>
        </div>

        <div className="dp-prop-header-right">
          <button
            type="button"
            className="dp-prop-btn-paper"
            onClick={loadInbox}
          >
            {t('common.refresh')}
          </button>
          <DopaPalOrb
            state="idle"
            material={orbMaterial}
            paletteId={orbPalette}
            size={56}
            reducedMotion={reducedMotion}
          />
        </div>
      </header>

      {!loading && proposals.length === 0 ? (
        <div className="dp-prop-empty">
          <p className="dp-prop-empty-serif">{t('assistant.emptyInboxTitle')}</p>
          <p className="dp-prop-sub">
            {t('assistant.emptyInboxSub')}
          </p>
        </div>
      ) : (
        <div className="dp-prop-stack">
          {proposals.map(p => (
            <ProposalCard
              key={p.proposal_id || p.id}
              proposal={p}
              onAccepted={handleAccepted}
              onCancelled={handleCancelled}
              onProposalReplaced={handleReplaced}
            />
          ))}
        </div>
      )}

      {history.length > 0 && (
        <section className="dp-prop-history-section" aria-label={t('assistant.tabPending')}>
          <button
            type="button"
            className="dp-prop-history-toggle"
            onClick={() => setShowHistory(v => !v)}
          >
            {showHistory
              ? t('assistant.hideEarlier', { count: history.length })
              : t('assistant.showEarlier', { count: history.length })}
          </button>
          {showHistory && (
            <div className="dp-prop-stack" style={{ marginTop: 12 }}>
              {history.map(p => (
                <ProposalCard
                  key={p.proposal_id || p.id}
                  proposal={p}
                />
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
