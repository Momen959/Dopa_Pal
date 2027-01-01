import React, { useState } from 'react';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { LOCALE_META } from '../../i18n/localeCatalog';
import InlineErrorLine from '../Common/InlineErrorLine';
import './Proposals.css';

export function formatProposalTimestamp(iso, lang) {
  if (!iso) return '';
  if (!/^\d{4}-\d{2}-\d{2}/.test(String(iso))) return String(iso);
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return iso;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleString(bcp47, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function formatProposalKindLabel(toolName, t) {
  const map = {
    split: 'assistant.kind.split',
    segment_task: 'assistant.kind.split',
    merge: 'assistant.kind.merge',
    merge_tasks: 'assistant.kind.merge',
    move: 'assistant.kind.move',
    move_task: 'assistant.kind.move',
    reschedule: 'assistant.kind.reschedule',
    reschedule_day: 'assistant.kind.reschedule',
    complete: 'assistant.kind.complete',
    complete_task: 'assistant.kind.complete',
    delete: 'assistant.kind.delete',
    delete_task: 'assistant.kind.delete',
    edit_task: 'assistant.kind.edit_task',
    edit_sub_block: 'assistant.kind.edit_sub_block',
    change_set: 'assistant.kind.change_set',
    propose_changes: 'assistant.kind.change_set',
    create_external_task: 'assistant.kind.external',
    update_external_task: 'assistant.kind.external',
  };
  return map[toolName] ? t(map[toolName]) : (toolName || t('assistant.kind.change_set'));
}

function formatStateLabel(state, t) {
  if (state === 'pending') return t('assistant.waitingConfirm');
  if (state === 'expired') return t('assistant.stateExpired');
  if (state === 'accepted') return t('assistant.stateAccepted');
  if (state === 'cancelled') return t('assistant.stateCancelled');
  return state;
}

function formatLandingDate(value, lang) {
  if (!value) return '';
  const str = String(value);
  if (!/^\d{4}-\d{2}-\d{2}/.test(str)) return str;
  const d = new Date(`${str.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return str;
  const bcp47 = LOCALE_META[lang]?.bcp47 || undefined;
  return d.toLocaleDateString(bcp47, { month: 'short', day: 'numeric' });
}

function formatDurationBadge(minutes, t) {
  const raw = String(minutes ?? '').trim();
  if (!raw) return '';
  if (/^\d+$/.test(raw)) {
    return t('assistant.minCompact', { n: raw });
  }
  return raw;
}

/**
 * Pure presentation surface for 69-proposal-card-b, 70-proposal-card-expired-b,
 * and 71-proposal-card-editor-b (plus compact inline card inside conversation).
 *
 * Satisfies SRS v1.4 FR-AST-01..09, AC-AST-01..05, NFR-DLV-01..02.
 */
export function ProposalCardSurface({
  proposal,
  mode = 'page', // 'page' | 'inline'
  editing = false,
  busy = false,
  disabled = false,
  errorMsg = '',
  draftBlocks = [],
  draftTitle = '',
  draftDate = '',
  onChangeBlocks,
  onChangeTitle,
  onChangeDate,
  onStartEdit,
  onCancelEdit,
  onSubmitEdit,
  onAccept,
  onCancel,
  onBack,
  t,
  lang,
  dir,
}) {
  const state = proposal.is_expired
    ? 'expired'
    : (proposal.state || (proposal.status === 'executed' ? 'accepted' : proposal.status) || 'pending');
  const changes = Array.isArray(proposal.changes) ? proposal.changes : [];
  const affectedItems = Array.isArray(proposal.affected_items) ? proposal.affected_items : [];
  const editDiff = Array.isArray(proposal.edit_diff) ? proposal.edit_diff : [];
  const firstItem = changes[0] || null;
  const isSplit = firstItem?.kind === 'split' || (Array.isArray(firstItem?.proposed_blocks) && firstItem.proposed_blocks.length > 0);
  const canEdit =
    state === 'pending' &&
    firstItem &&
    ['split', 'edit_task', 'merge', 'move', 'reschedule'].includes(firstItem.kind);

  const screenId = editing
    ? '71-proposal-card-editor'
    : state === 'expired'
      ? '70-proposal-card-expired'
      : '69-proposal-card';

  const expiryText = editing
    ? t('assistant.notApplied')
    : (proposal.expiry_label ||
      (proposal.expires_at
        ? formatProposalTimestamp(
            state === 'pending' || state === 'expired'
              ? proposal.expires_at
              : (proposal.resolved_at || proposal.expires_at),
            lang
          )
        : ''));

  const totalBlocks = changes.reduce(
    (sum, chg) => sum + (Array.isArray(chg.proposed_blocks) ? chg.proposed_blocks.length : 0),
    0
  );

  const atomicityLine = proposal.atomicity_note
    ? proposal.atomicity_note
    : (typeof proposal.other_tasks_count === 'number' && totalBlocks > 0
        ? t('assistant.atomicityCountNote', {
            otherCount: proposal.other_tasks_count,
            blockCount: totalBlocks,
          })
        : t('assistant.atomicityNote'));

  const cardBody = (
    <article
      className={`dp-prop-detail-card dp-prop-detail-card--${state}${mode === 'inline' ? ' dp-prop-detail-card--inline' : ''}`}
      dir={dir}
      data-screen={mode === 'inline' ? screenId : undefined}
    >
      <div className="dp-prop-detail-head">
        <div className="dp-prop-badges">
          <span className="dp-prop-kind">{formatProposalKindLabel(proposal.tool_name, t)}</span>
          {editing ? (
            <span className="dp-prop-state dp-prop-state--edited">{t('assistant.editedVersion')}</span>
          ) : (
            <>
              <span className={`dp-prop-state dp-prop-state--${state}`}>
                {formatStateLabel(state, t)}
              </span>
              {proposal.parent_proposal_id && (
                <span className="dp-prop-state dp-prop-state--edited">{t('assistant.editedVersion')}</span>
              )}
            </>
          )}
        </div>
        {expiryText && <span className="dp-prop-expiry">{expiryText}</span>}
      </div>

      <h2 className="dp-prop-detail-title" dir="auto">{proposal.summary}</h2>

      {proposal.reason && (
        <p className="dp-prop-detail-reason" dir="auto">{proposal.reason}</p>
      )}

      {!editing && editDiff.length > 0 && (
        <div className="dp-prop-diff">
          <div className="dp-prop-diff-title">{t('assistant.whatChanged')}</div>
          <ul>
            {editDiff.map((line, idx) => <li key={idx} dir="auto">{line}</li>)}
          </ul>
        </div>
      )}

      {!editing && affectedItems.length > 0 && (
        <div className="dp-prop-affected">
          <span className="dp-ast-eyebrow">{t('assistant.affectsLabel')}</span>
          {affectedItems.map((it, idx) => (
            <span key={idx} className="dp-prop-affected-chip" dir="auto">
              {it.display_label ||
                (it.type === 'task'
                  ? (it.title || `#${it.id}`)
                  : it.type === 'block'
                    ? (it.title || `#${it.id}`)
                    : `${it.provider}: ${it.title || it.external_id || ''}`)}
            </span>
          ))}
        </div>
      )}

      {/* Read-only Change List (69 & 70) */}
      {!editing && changes.length > 0 && (
        <>
          {totalBlocks > 0 && (
            <div className="dp-prop-table-head" aria-hidden="true">
              <span>{t('assistant.colChangeList')}</span>
              <span>{t('assistant.colLands')}</span>
              <span className="dp-prop-col-end">{t('assistant.colTime')}</span>
            </div>
          )}
          <div className="dp-prop-table-rows">
            {changes.map((chg, idx) => {
              const hasBlocks = Array.isArray(chg.proposed_blocks) && chg.proposed_blocks.length > 0;
              if (!hasBlocks) {
                return (
                  <div key={idx} className="dp-prop-change-desc-row" dir="auto">
                    {changes.length > 1 ? `${idx + 1}. ` : ''}{chg.description}
                  </div>
                );
              }
              return chg.proposed_blocks.map((blk, bIdx) => (
                <div key={`${idx}-${bIdx}`} className="dp-prop-table-row">
                  <span className="dp-prop-row-title" dir="auto">{blk.title}</span>
                  <span className="dp-prop-row-lands" dir="auto">
                    {blk.landing_label || formatLandingDate(blk.scheduled_date, lang)}
                  </span>
                  <span className="dp-prop-time-pill">
                    {blk.duration_label || formatDurationBadge(blk.duration_minutes, t)}
                  </span>
                </div>
              ));
            })}
          </div>
        </>
      )}

      {/* Editable Block / Field Rows (71-proposal-card-editor-b, FR-AST-08) */}
      {editing && state === 'pending' && (
        <>
          {isSplit ? (
            <>
              <div className="dp-prop-editor-rows">
                {draftBlocks.map((blk, idx) => (
                  <div key={idx} className="dp-prop-editor-row">
                    <input
                      className="dp-prop-editor-title-input"
                      value={blk.title}
                      aria-label={`${t('draft.title')} ${idx + 1}`}
                      onChange={e => {
                        if (!onChangeBlocks) return;
                        const next = draftBlocks.slice();
                        next[idx] = { ...next[idx], title: e.target.value };
                        onChangeBlocks(next);
                      }}
                    />
                    <input
                      className="dp-prop-pill-input"
                      type={/^\d{4}-\d{2}-\d{2}$/.test(String(blk.scheduled_date || '')) ? 'date' : 'text'}
                      aria-label={`${t('assistant.targetDate')} ${idx + 1}`}
                      value={blk.landing_label || blk.scheduled_date || ''}
                      onChange={e => {
                        if (!onChangeBlocks) return;
                        const next = draftBlocks.slice();
                        next[idx] = {
                          ...next[idx],
                          scheduled_date: e.target.value,
                          landing_label: '',
                        };
                        onChangeBlocks(next);
                      }}
                    />
                    <input
                      className="dp-prop-pill-input"
                      type={blk.duration_label ? 'text' : 'number'}
                      min="5"
                      max="120"
                      aria-label={`${t('common.minShort')} ${idx + 1}`}
                      value={blk.duration_label || blk.duration_minutes}
                      onChange={e => {
                        if (!onChangeBlocks) return;
                        const next = draftBlocks.slice();
                        const numeric = String(e.target.value).replace(/[^\d]/g, '');
                        next[idx] = {
                          ...next[idx],
                          duration_minutes: numeric ? Number(numeric) : 0,
                          duration_label: '',
                        };
                        onChangeBlocks(next);
                      }}
                    />
                    <button
                      type="button"
                      className="dp-prop-editor-remove"
                      disabled={draftBlocks.length <= 1}
                      onClick={() => onChangeBlocks && onChangeBlocks(draftBlocks.filter((_, i) => i !== idx))}
                    >
                      {t('assistant.remove')}
                    </button>
                  </div>
                ))}
              </div>
              <button
                type="button"
                className="dp-prop-add-block-btn"
                onClick={() =>
                  onChangeBlocks &&
                  onChangeBlocks([
                    ...draftBlocks,
                    {
                      title: `#${draftBlocks.length + 1}`,
                      duration_minutes: 30,
                      scheduled_date: draftBlocks[draftBlocks.length - 1]?.scheduled_date || '',
                    },
                  ])
                }
              >
                {t('assistant.addBlock')}
              </button>
              <p className="dp-prop-edit-hint">{t('assistant.editFooterHint')}</p>
            </>
          ) : (
            <div className="dp-prop-editor-simple">
              {(firstItem?.kind === 'merge' || firstItem?.kind === 'edit_task') && (
                <label className="dp-prop-editor-field">
                  <span>{t('draft.title')}</span>
                  <input
                    className="dp-prop-pill-input"
                    value={draftTitle}
                    onChange={e => onChangeTitle && onChangeTitle(e.target.value)}
                  />
                </label>
              )}
              {(firstItem?.kind === 'move' || firstItem?.kind === 'reschedule' || firstItem?.kind === 'edit_task') && (
                <label className="dp-prop-editor-field">
                  <span>{t('assistant.targetDate')}</span>
                  <input
                    className="dp-prop-pill-input"
                    type="date"
                    value={draftDate}
                    onChange={e => onChangeDate && onChangeDate(e.target.value)}
                  />
                </label>
              )}
            </div>
          )}

          <InlineErrorLine message={errorMsg} />

          <div className="dp-prop-actions">
            <button
              type="button"
              className="dp-prop-btn-accept"
              disabled={busy || disabled}
              onClick={onSubmitEdit}
            >
              {busy ? t('assistant.preparing') : t('assistant.reviewEdited')}
            </button>
            <button
              type="button"
              className="dp-prop-btn-cancel"
              disabled={busy}
              onClick={onCancelEdit}
            >
              {t('assistant.discardEdit')}
            </button>
          </div>
        </>
      )}

      {/* Non-editing error line (124-inline-error-b) */}
      {!editing && <InlineErrorLine message={errorMsg} />}

      {/* Atomicity reassurance + Primary actions — ONLY for live pending proposals (AC-AST-04) */}
      {!editing && state === 'pending' && (
        <>
          <p className="dp-prop-atomicity-note">{atomicityLine}</p>
          <div className="dp-prop-actions">
            <button
              type="button"
              className="dp-prop-btn-accept"
              disabled={busy || disabled}
              onClick={onAccept}
            >
              {busy ? t('assistant.applying') : t('assistant.acceptProposal')}
            </button>
            {canEdit && (
              <button
                type="button"
                className="dp-prop-btn-paper"
                disabled={busy || disabled}
                onClick={onStartEdit}
              >
                {t('common.edit')}
              </button>
            )}
            <button
              type="button"
              className="dp-prop-btn-cancel"
              disabled={busy || disabled}
              onClick={onCancel}
            >
              {t('common.cancel')}
            </button>
          </div>
        </>
      )}

      {/* Expired notice — ZERO Accept/Edit/Cancel actions (AC-AST-04) */}
      {!editing && state === 'expired' && (
        <div className="dp-prop-expired-block">
          <p className="dp-prop-expired-headline">{t('assistant.expiredHeadline')}</p>
          <p className="dp-prop-expired-followup">{t('assistant.expiredFollowup')}</p>
        </div>
      )}
    </article>
  );

  if (mode === 'inline') {
    return cardBody;
  }

  const pageTitle = editing
    ? t('assistant.editTitle')
    : t('assistant.oneChangeSetTitle');
  const pageSub = editing
    ? t('assistant.editSub')
    : state === 'expired'
      ? t('assistant.expiredSub')
      : t('assistant.oneChangeSetSub');

  return (
    <div className="dp-ast-page" dir={dir} data-screen={screenId}>
      <header className="dp-ast-header">
        <span className="dp-ast-kicker">{t('assistant.kicker')}</span>
        <div className="dp-ast-header-row">
          <h1 className="dp-ast-title">{pageTitle}</h1>
          {onBack && (
            <button type="button" className="dp-ast-top-action" onClick={onBack}>
              {t('assistant.backToInbox')}
            </button>
          )}
        </div>
        <p className="dp-ast-sub">{pageSub}</p>
      </header>
      {cardBody}
    </div>
  );
}

/**
 * Live Assistant Proposal card (SRS v1.4 FR-AST-01..09, AC-AST-01..05).
 */
export default function ProposalCard({
  proposal,
  mode = 'inline',
  disabled = false,
  onAccepted,
  onCancelled,
  onProposalReplaced,
  onBack,
}) {
  const { t, lang, dir, direction } = useLanguage();
  const effectiveDir = dir || direction || 'ltr';
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const changes = Array.isArray(proposal.changes) ? proposal.changes : [];
  const firstItem = changes[0] || null;
  const isSplit = firstItem?.kind === 'split';

  const [draftBlocks, setDraftBlocks] = useState(() =>
    (firstItem?.proposed_blocks || []).map(b => ({
      title: b.title || '',
      duration_minutes: Number(b.duration_minutes || 30),
      scheduled_date: String(b.scheduled_date || '').slice(0, 10),
    }))
  );
  const [draftTitle, setDraftTitle] = useState(() =>
    firstItem?.arguments?.merged_title || firstItem?.arguments?.title || ''
  );
  const [draftDate, setDraftDate] = useState(() =>
    String(
      firstItem?.arguments?.target_date ||
      firstItem?.arguments?.new_deadline ||
      firstItem?.arguments?.deadline ||
      ''
    ).slice(0, 10)
  );

  const proposalId = proposal.proposal_id || proposal.id;
  const state = proposal.is_expired
    ? 'expired'
    : (proposal.state || (proposal.status === 'executed' ? 'accepted' : proposal.status) || 'pending');

  const handleAccept = async () => {
    setBusy(true);
    setErrorMsg('');
    try {
      const res = await api.acceptAssistantProposal(proposalId);
      if (onAccepted) onAccepted(res.proposal, res);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      const msg =
        (typeof detail === 'object' ? detail?.error : detail) ||
        err?.message ||
        t('assistant.errApplyFailed');
      setErrorMsg(msg);
      if (typeof detail === 'object' && detail?.proposal && onAccepted) {
        onAccepted(detail.proposal, detail);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    setBusy(true);
    setErrorMsg('');
    try {
      const res = await api.cancelAssistantProposal(proposalId);
      if (onCancelled) onCancelled(res.proposal, res);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      setErrorMsg(typeof detail === 'string' ? detail : t('assistant.errCancelFailed'));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitEdit = async () => {
    setBusy(true);
    setErrorMsg('');
    try {
      const payload = { item_index: 0 };
      if (isSplit) {
        payload.blocks = draftBlocks.map(b => ({
          title: b.title,
          duration_minutes: Number(b.duration_minutes),
          scheduled_date: b.scheduled_date || undefined,
        }));
      } else {
        const argUpdates = {};
        if (firstItem.kind === 'merge' && draftTitle.trim()) argUpdates.merged_title = draftTitle.trim();
        if (firstItem.kind === 'edit_task' && draftTitle.trim()) argUpdates.title = draftTitle.trim();
        if (firstItem.kind === 'move' && draftDate) argUpdates.target_date = draftDate;
        if (firstItem.kind === 'reschedule' && draftDate) argUpdates.new_deadline = draftDate;
        if (firstItem.kind === 'edit_task' && draftDate) argUpdates.deadline = draftDate;
        payload.arguments = argUpdates;
      }
      const res = await api.editAssistantProposal(proposalId, payload);
      setEditing(false);
      if (onProposalReplaced) onProposalReplaced(proposalId, res.proposal, res);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      setErrorMsg(typeof detail === 'string' ? detail : t('assistant.errEditInvalid'));
    } finally {
      setBusy(false);
    }
  };

  const resultError =
    !errorMsg && proposal.result?.error && state !== 'accepted'
      ? proposal.result.error
      : '';

  return (
    <ProposalCardSurface
      proposal={proposal}
      mode={mode}
      editing={editing}
      busy={busy}
      disabled={disabled}
      errorMsg={errorMsg || resultError}
      draftBlocks={draftBlocks}
      draftTitle={draftTitle}
      draftDate={draftDate}
      onChangeBlocks={setDraftBlocks}
      onChangeTitle={setDraftTitle}
      onChangeDate={setDraftDate}
      onStartEdit={() => { setEditing(true); setErrorMsg(''); }}
      onCancelEdit={() => { setEditing(false); setErrorMsg(''); }}
      onSubmitEdit={handleSubmitEdit}
      onAccept={handleAccept}
      onCancel={handleCancel}
      onBack={onBack}
      t={t}
      lang={lang}
      dir={effectiveDir}
    />
  );
}
