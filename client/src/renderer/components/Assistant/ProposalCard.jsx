import React, { useState } from 'react';
import api from '../../services/api';
import './Proposals.css';

function formatTimestamp(iso) {
  if (!iso) return '';
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString([], {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatKindLabel(toolName) {
  const map = {
    split: 'Split',
    segment_task: 'Split',
    merge: 'Merge',
    merge_tasks: 'Merge',
    move: 'Move',
    move_task: 'Move',
    reschedule: 'Reschedule',
    reschedule_day: 'Reschedule',
    complete: 'Complete',
    complete_task: 'Complete',
    delete: 'Delete',
    delete_task: 'Delete',
    edit_task: 'Edit task',
    edit_sub_block: 'Edit block',
    change_set: 'Change set',
    propose_changes: 'Change set',
    create_external_task: 'External create',
    update_external_task: 'External update',
  };
  return map[toolName] || toolName || 'Proposal';
}

/**
 * Reusable warm-paper Assistant Proposal card (SRS v1.4 FR-AST-01..09, AC-AST-01..05).
 *
 * - Displays affected items, exact change set, 1-sentence split rationale (FR-AST-07),
 *   edit diff notes (FR-AST-08 / UC-AST-03), and expiry status (FR-AST-06 / AC-AST-04).
 * - Editing NEVER applies immediately: it calls `POST /assistant/proposals/{id}/edit` and
 *   surfaces the brand-new pending proposal via `onProposalReplaced`.
 */
export default function ProposalCard({
  proposal,
  disabled = false,
  onAccepted,
  onCancelled,
  onProposalReplaced,
}) {
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const state = proposal.is_expired ? 'expired' : (proposal.state || (proposal.status === 'executed' ? 'accepted' : proposal.status) || 'pending');
  const changes = Array.isArray(proposal.changes) ? proposal.changes : [];
  const affectedItems = Array.isArray(proposal.affected_items) ? proposal.affected_items : [];
  const editDiff = Array.isArray(proposal.edit_diff) ? proposal.edit_diff : [];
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
  const canEdit =
    state === 'pending' &&
    firstItem &&
    ['split', 'edit_task', 'merge', 'move', 'reschedule'].includes(firstItem.kind);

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
        'Proposal could not be applied.';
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
      setErrorMsg(typeof detail === 'string' ? detail : 'Could not cancel proposal.');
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
      setErrorMsg(typeof detail === 'string' ? detail : 'Edit is invalid and was not applied.');
    } finally {
      setBusy(false);
    }
  };

  const resultError =
    !errorMsg && proposal.result?.error && state !== 'accepted'
      ? proposal.result.error
      : '';

  return (
    <article className={`dp-prop-card dp-prop-card--${state}`}>
      <div className="dp-prop-card-head">
        <div className="dp-prop-badges">
          <span className="dp-prop-kind">{formatKindLabel(proposal.tool_name)}</span>
          <span className={`dp-prop-state dp-prop-state--${state}`}>
            {state === 'pending' ? 'Waiting for confirmation' : state}
          </span>
          {proposal.parent_proposal_id && (
            <span className="dp-prop-state dp-prop-state--pending">Edited version</span>
          )}
        </div>
        {proposal.expires_at && (
          <span className="dp-prop-expiry">
            {state === 'expired'
              ? `Expired ${formatTimestamp(proposal.expires_at)}`
              : state === 'pending'
                ? `Expires ${formatTimestamp(proposal.expires_at)}`
                : `Resolved ${formatTimestamp(proposal.resolved_at || proposal.expires_at)}`}
          </span>
        )}
      </div>

      <h3 className="dp-prop-summary" dir="auto">{proposal.summary}</h3>

      {/* FR-AST-07: one-sentence split rationale grounded in stored data */}
      {proposal.reason && (
        <p className="dp-prop-reason">{proposal.reason}</p>
      )}

      {/* FR-AST-08 / UC-AST-03: show what changed on an edited proposal */}
      {editDiff.length > 0 && (
        <div className="dp-prop-diff">
          <div className="dp-prop-diff-title">What changed from the previous proposal:</div>
          <ul>
            {editDiff.map((line, idx) => <li key={idx}>{line}</li>)}
          </ul>
        </div>
      )}

      {/* FR-AST-02: explicitly name every affected item */}
      {affectedItems.length > 0 && (
        <div className="dp-prop-affected">
          <span>Affects:</span>
          {affectedItems.map((it, idx) => (
            <span key={idx} className="dp-prop-affected-chip" dir="auto">
              {it.type === 'task'
                ? `#${it.id} ${it.title}`
                : it.type === 'block'
                  ? `Block #${it.id} (${it.title})`
                  : `${it.provider}: ${it.title || it.external_id || ''}`}
            </span>
          ))}
        </div>
      )}

      {/* Exact ChangeSet breakdown */}
      {changes.length > 0 && (
        <div className="dp-prop-changes-list">
          {changes.map((chg, idx) => (
            <div key={idx} className="dp-prop-change-item">
              <div className="dp-prop-change-desc" dir="auto">
                {changes.length > 1 ? `${idx + 1}. ` : ''}{chg.description}
              </div>
              {chg.kind === 'split' && chg.reason && changes.length > 1 && (
                <div className="dp-prop-reason">{chg.reason}</div>
              )}
              {Array.isArray(chg.proposed_blocks) && chg.proposed_blocks.length > 0 && (
                <div className="dp-prop-blocks">
                  {chg.proposed_blocks.map((blk, bIdx) => (
                    <div key={bIdx} className="dp-prop-block-row">
                      <span dir="auto">{blk.sequence || bIdx + 1}. {blk.title}</span>
                      <span className="dp-prop-block-meta">
                        {blk.duration_minutes} min{blk.scheduled_date ? ` · ${blk.scheduled_date}` : ''}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Inline Editor (FR-AST-08 / UC-AST-03) */}
      {editing && state === 'pending' && (
        <div className="dp-prop-editor">
          {isSplit ? (
            <>
              <div style={{ fontSize: 12.5, fontWeight: 700 }}>
                Edit blocks (re-shown as a new proposal — nothing applies until you accept it)
              </div>
              {draftBlocks.map((blk, idx) => (
                <div key={idx} className="dp-prop-editor-row">
                  <input
                    className="dp-prop-input"
                    value={blk.title}
                    aria-label={`Block ${idx + 1} title`}
                    onChange={e => {
                      const next = draftBlocks.slice();
                      next[idx] = { ...next[idx], title: e.target.value };
                      setDraftBlocks(next);
                    }}
                  />
                  <input
                    className="dp-prop-input"
                    type="number"
                    min="5"
                    max="120"
                    aria-label={`Block ${idx + 1} minutes`}
                    value={blk.duration_minutes}
                    onChange={e => {
                      const next = draftBlocks.slice();
                      next[idx] = { ...next[idx], duration_minutes: e.target.value };
                      setDraftBlocks(next);
                    }}
                  />
                  <input
                    className="dp-prop-input"
                    type="date"
                    aria-label={`Block ${idx + 1} date`}
                    value={blk.scheduled_date}
                    onChange={e => {
                      const next = draftBlocks.slice();
                      next[idx] = { ...next[idx], scheduled_date: e.target.value };
                      setDraftBlocks(next);
                    }}
                  />
                  {draftBlocks.length > 1 && (
                    <button
                      type="button"
                      className="dp-prop-btn-cancel"
                      style={{ minHeight: 32, padding: '2px 8px' }}
                      onClick={() => setDraftBlocks(draftBlocks.filter((_, i) => i !== idx))}
                    >
                      Remove
                    </button>
                  )}
                </div>
              ))}
              <div>
                <button
                  type="button"
                  className="dp-prop-btn-paper"
                  style={{ minHeight: 32, padding: '4px 10px', fontSize: 12 }}
                  onClick={() =>
                    setDraftBlocks([
                      ...draftBlocks,
                      {
                        title: `Step ${draftBlocks.length + 1}`,
                        duration_minutes: 30,
                        scheduled_date: draftBlocks[draftBlocks.length - 1]?.scheduled_date || '',
                      },
                    ])
                  }
                >
                  + Add block
                </button>
              </div>
            </>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(firstItem?.kind === 'merge' || firstItem?.kind === 'edit_task') && (
                <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12.5 }}>
                  <span>Title</span>
                  <input
                    className="dp-prop-input"
                    value={draftTitle}
                    onChange={e => setDraftTitle(e.target.value)}
                  />
                </label>
              )}
              {(firstItem?.kind === 'move' || firstItem?.kind === 'reschedule' || firstItem?.kind === 'edit_task') && (
                <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12.5 }}>
                  <span>Target date</span>
                  <input
                    className="dp-prop-input"
                    type="date"
                    value={draftDate}
                    onChange={e => setDraftDate(e.target.value)}
                  />
                </label>
              )}
            </div>
          )}

          <div className="dp-prop-actions">
            <button
              type="button"
              className="dp-prop-btn-accept"
              disabled={busy || disabled}
              onClick={handleSubmitEdit}
            >
              {busy ? 'Preparing…' : 'Review edited proposal'}
            </button>
            <button
              type="button"
              className="dp-prop-btn-cancel"
              disabled={busy}
              onClick={() => { setEditing(false); setErrorMsg(''); }}
            >
              Discard edit
            </button>
          </div>
        </div>
      )}

      {/* Validation / staleness / expiry messages */}
      {(errorMsg || resultError) && (
        <div className="dp-prop-error" role="alert">
          {errorMsg || resultError}
        </div>
      )}

      {state === 'expired' && (
        <div className="dp-prop-expired-note">
          This proposal expired{proposal.expires_at ? ` at ${formatTimestamp(proposal.expires_at)}` : ''} and can no longer be accepted. Ask the assistant again for a fresh proposal.
        </div>
      )}

      {/* Primary actions — ONLY for live pending proposals (AC-AST-04) */}
      {state === 'pending' && !editing && (
        <div className="dp-prop-actions">
          <button
            type="button"
            className="dp-prop-btn-accept"
            disabled={busy || disabled}
            onClick={handleAccept}
          >
            {busy ? 'Applying…' : 'Accept proposal'}
          </button>
          {canEdit && (
            <button
              type="button"
              className="dp-prop-btn-paper"
              disabled={busy || disabled}
              onClick={() => { setEditing(true); setErrorMsg(''); }}
            >
              Edit
            </button>
          )}
          <button
            type="button"
            className="dp-prop-btn-cancel"
            disabled={busy || disabled}
            onClick={handleCancel}
          >
            Cancel
          </button>
        </div>
      )}
    </article>
  );
}
