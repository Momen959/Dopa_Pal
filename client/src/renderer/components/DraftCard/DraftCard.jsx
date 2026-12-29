import React, { useEffect, useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './DraftCard.css';

const EFFORT_CHIPS = [
  { label: '15m', hours: 0.25 },
  { label: '30m', hours: 0.5 },
  { label: '1h', hours: 1.0 },
  { label: '2h', hours: 2.0 },
];

const INTENSITY_KEYS = [
  'deep_work',
  'creative',
  'standard',
  'coordination',
  'admin',
  'routine',
];

/**
 * Shared Capture Draft Card (SRS v1.4 Flow 1: FR-CAP-03..15, UI/UX Table 16).
 *
 * Used identically across every capture door (Bubble, Assistant chat, Add Target modal):
 * - Editable title, deadline (full date display + day-first reading + no-deadline gate),
 *   estimated effort, energy price, and every block's title & duration (<= 120m).
 * - Never displays a confidence percentage (UI/UX v1.4 Table 16).
 * - Never creates a task until Confirm is pressed.
 */
export default function DraftCard({
  draft,
  compact = false,
  disabled = false,
  onSyncDraft,
  onConfirm,
  onDiscard,
}) {
  const { t, dir } = useLanguage();
  const isOpen = draft?.status === 'draft' || !draft?.status;

  const [title, setTitle] = useState(draft?.title || '');
  const [deadlineInput, setDeadlineInput] = useState('');
  const [noDeadline, setNoDeadline] = useState(Boolean(draft?.no_deadline_confirmed));
  const [effortInput, setEffortInput] = useState(
    draft?.estimated_hours != null ? String(draft.estimated_hours) : ''
  );
  const [energyInput, setEnergyInput] = useState(
    draft?.energy_price != null ? String(draft.energy_price) : ''
  );
  const [intensityClass, setIntensityClass] = useState(draft?.intensity_class || '');
  const [blocks, setBlocks] = useState(() => Array.isArray(draft?.blocks) ? draft.blocks : []);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState('');

  useEffect(() => {
    setTitle(draft?.title || '');
    setNoDeadline(Boolean(draft?.no_deadline_confirmed));
    setDeadlineInput(
      draft?.no_deadline_confirmed
        ? ''
        : (draft?.deadline ? String(draft.deadline).slice(0, 16).replace('T', ' ') : '')
    );
    setEffortInput(draft?.estimated_hours != null ? String(draft.estimated_hours) : '');
    setEnergyInput(draft?.energy_price != null ? String(draft.energy_price) : '');
    setIntensityClass(draft?.intensity_class || '');
    setBlocks(Array.isArray(draft?.blocks) ? draft.blocks : []);
    setLocalError('');
  }, [
    draft?.id,
    draft?.status,
    draft?.title,
    draft?.deadline,
    draft?.no_deadline_confirmed,
    draft?.estimated_hours,
    draft?.energy_price,
    draft?.intensity_class,
    draft?.blocks,
  ]);

  if (!draft) return null;

  const isBusy = disabled || busy;

  const buildPatch = (overrides = {}) => {
    const nextNoDeadline = overrides.no_deadline_confirmed ?? noDeadline;
    const nextDeadline = overrides.deadline !== undefined ? overrides.deadline : deadlineInput;
    const nextEffortRaw = overrides.estimated_hours !== undefined ? overrides.estimated_hours : effortInput;
    const nextEnergyRaw = overrides.energy_price !== undefined ? overrides.energy_price : energyInput;
    const nextIntensity = overrides.intensity_class !== undefined ? overrides.intensity_class : intensityClass;
    const nextBlocks = overrides.blocks !== undefined ? overrides.blocks : blocks;

    const patch = {
      title: (overrides.title !== undefined ? overrides.title : title).trim() || draft.title,
    };
    if (nextIntensity) {
      patch.intensity_class = nextIntensity;
    }
    if (nextNoDeadline) {
      patch.no_deadline_confirmed = true;
    } else if (String(nextDeadline || '').trim()) {
      patch.deadline = String(nextDeadline).trim();
      patch.no_deadline_confirmed = false;
    }
    const parsedHours = parseFloat(nextEffortRaw);
    if (Number.isFinite(parsedHours) && parsedHours >= 0.25) {
      patch.estimated_hours = parsedHours;
    }
    const parsedEnergy = parseFloat(nextEnergyRaw);
    if (
      overrides.energy_price !== undefined
      || (Number.isFinite(parsedEnergy) && parsedEnergy >= 1 && parsedEnergy !== Number(draft.energy_price))
    ) {
      if (Number.isFinite(parsedEnergy) && parsedEnergy >= 1) {
        patch.energy_price = parsedEnergy;
      }
    }
    if (Array.isArray(nextBlocks) && nextBlocks.length > 0 && overrides.sendBlocks) {
      patch.blocks = nextBlocks.map((b, idx) => ({
        title: String(b.title || '').trim() || `${patch.title} — Step ${idx + 1}`,
        duration_minutes: Math.max(5, Math.min(120, parseInt(b.duration_minutes, 10) || 30)),
        scheduled_date: b.scheduled_date,
      }));
    }
    return patch;
  };

  const applyServerPatch = async (overrides = {}) => {
    if (!onSyncDraft || !isOpen) return null;
    setBusy(true);
    setLocalError('');
    try {
      const updated = await onSyncDraft(draft.id, buildPatch(overrides));
      return updated;
    } catch (err) {
      setLocalError(err?.response?.data?.detail || err?.message || 'Could not update draft.');
      return null;
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmClick = async () => {
    if (!isOpen || isBusy) return;
    setLocalError('');

    const hasDeadline = noDeadline || Boolean(String(deadlineInput || '').trim()) || Boolean(draft.deadline);
    if (!hasDeadline) {
      setLocalError(t('draft.errNeedDeadline'));
      return;
    }
    const parsedHours = parseFloat(effortInput);
    const hasEffort = (Number.isFinite(parsedHours) && parsedHours >= 0.25) || blocks.length > 0;
    if (!hasEffort) {
      setLocalError(t('draft.errNeedEffort'));
      return;
    }

    setBusy(true);
    try {
      const patch = buildPatch({ sendBlocks: blocks.length > 0 });
      await onConfirm(draft, patch, Boolean(noDeadline));
    } catch (err) {
      setLocalError(err?.response?.data?.detail || err?.message || 'Could not confirm draft.');
    } finally {
      setBusy(false);
    }
  };

  const handleDiscardClick = async () => {
    if (!isOpen || isBusy) return;
    setBusy(true);
    setLocalError('');
    try {
      await onDiscard(draft.id);
    } catch (err) {
      setLocalError(err?.response?.data?.detail || err?.message || 'Could not discard draft.');
    } finally {
      setBusy(false);
    }
  };

  const handleBlockChange = (idx, field, val) => {
    setBlocks(prev => prev.map((b, i) => (i === idx ? { ...b, [field]: val } : b)));
  };

  const handleAddBlock = () => {
    const nextIdx = blocks.length + 1;
    setBlocks(prev => [
      ...prev,
      {
        sequence: nextIdx,
        title: `${(title || draft.title || 'Task').trim()} — Step ${nextIdx}`,
        duration_minutes: 30,
      },
    ]);
  };

  const handleRemoveBlock = (idx) => {
    setBlocks(prev => prev.filter((_, i) => i !== idx));
  };

  const statusLabel = draft.status || 'draft';

  return (
    <div
      className={`dp-draft-card dp-draft-card--${statusLabel}${compact ? ' dp-draft-card--compact' : ''}`}
      data-draft-id={draft.id}
      dir={dir}
    >
      <div className="dp-draft-head">
        <span className="dp-draft-kicker">
          {t('draft.kicker')}
          {draft.energy_price != null ? ` · ${draft.energy_price} ${t('common.energy')}` : ''}
        </span>
        <span className={`dp-draft-status dp-draft-status--${statusLabel}`}>
          {statusLabel}
        </span>
      </div>

      {!isOpen ? (
        <div className="dp-draft-closed">
          <div className="dp-draft-closed-title" dir="auto">{draft.title}</div>
          {draft.deadline_display && (
            <div className="dp-draft-closed-meta">{draft.deadline_display}</div>
          )}
          {statusLabel === 'discarded' && (
            <div className="dp-draft-closed-note">{t('draft.discardedNote')}</div>
          )}
        </div>
      ) : (
        <div className="dp-draft-body">
          {/* 1. Title (FR-CAP-04) */}
          <label className="dp-draft-field">
            <span className="dp-draft-label">{t('draft.title')}</span>
            <input
              type="text"
              className="dp-draft-input dp-draft-input--title"
              aria-label={t('draft.title')}
              value={title}
              disabled={isBusy}
              onChange={e => setTitle(e.target.value)}
            />
          </label>

          {/* 2. Deadline (FR-CAP-04, FR-CAP-05, FR-CAP-08..11, Table 15) */}
          <div className="dp-draft-field">
            <div className="dp-draft-label-row">
              <span className="dp-draft-label">{t('draft.deadline')}</span>
              <label className="dp-draft-nodl">
                <input
                  type="checkbox"
                  checked={noDeadline}
                  disabled={isBusy}
                  onChange={e => {
                    const checked = e.target.checked;
                    setNoDeadline(checked);
                    if (checked) {
                      setDeadlineInput('');
                      applyServerPatch({ no_deadline_confirmed: true, deadline: '' });
                    }
                  }}
                />
                <span>{t('draft.noDeadline')}</span>
              </label>
            </div>

            {!noDeadline && (
              <div className="dp-draft-inline">
                <input
                  type="text"
                  className="dp-draft-input"
                  aria-label={t('draft.deadline')}
                  placeholder={t('draft.deadlinePlaceholder')}
                  value={deadlineInput}
                  disabled={isBusy}
                  onChange={e => setDeadlineInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && deadlineInput.trim()) {
                      e.preventDefault();
                      applyServerPatch({ deadline: deadlineInput, no_deadline_confirmed: false });
                    }
                  }}
                />
                <button
                  type="button"
                  className="dp-draft-mini-btn"
                  disabled={isBusy || !deadlineInput.trim()}
                  onClick={() => applyServerPatch({ deadline: deadlineInput, no_deadline_confirmed: false })}
                >
                  {t('common.apply')}
                </button>
              </div>
            )}

            {!noDeadline && draft.deadline_display && (
              <div className="dp-draft-resolved">
                {t('draft.understood')} <strong>{draft.deadline_display}</strong>
                {draft.deadline_ambiguous && draft.deadline_matched_text && (
                  <span className="dp-draft-clay"> · {t('draft.dayFirst')} ({draft.deadline_matched_text})</span>
                )}
              </div>
            )}

            {!noDeadline && draft.needs_deadline && (
              <div className="dp-draft-ask">
                <span className="dp-draft-clay">{t('draft.whenDue')}</span>
                {Array.isArray(draft.suggested_deadlines) && draft.suggested_deadlines.length > 0 && (
                  <div className="dp-draft-chips">
                    {draft.suggested_deadlines.map(opt => (
                      <button
                        key={opt.value}
                        type="button"
                        className="dp-draft-chip"
                        disabled={isBusy}
                        onClick={() => {
                          setDeadlineInput(opt.value.slice(0, 16).replace('T', ' '));
                          setNoDeadline(false);
                          applyServerPatch({ deadline: opt.value, no_deadline_confirmed: false });
                        }}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 3. Effort & Energy Price (FR-CAP-04, Rule #5) */}
          <div className="dp-draft-row-2">
            <label className="dp-draft-field">
              <span className="dp-draft-label">{t('draft.effortHours')}</span>
              <input
                type="number"
                min="0.25"
                max="200"
                step="0.25"
                className="dp-draft-input"
                aria-label={t('draft.effortHours')}
                placeholder="1.5"
                value={effortInput}
                disabled={isBusy}
                onChange={e => setEffortInput(e.target.value)}
                onBlur={() => {
                  const val = parseFloat(effortInput);
                  if (Number.isFinite(val) && val >= 0.25 && val !== Number(draft.estimated_hours)) {
                    applyServerPatch({ estimated_hours: val });
                  }
                }}
              />
            </label>
            <label className="dp-draft-field">
              <span className="dp-draft-label">{t('draft.energyPrice')}</span>
              <input
                type="number"
                min="1"
                max="5000"
                step="1"
                className="dp-draft-input"
                aria-label={t('draft.energyPrice')}
                placeholder={t('draft.auto')}
                value={energyInput}
                disabled={isBusy}
                onChange={e => setEnergyInput(e.target.value)}
                onBlur={() => {
                  const val = parseFloat(energyInput);
                  if (Number.isFinite(val) && val >= 1 && val !== Number(draft.energy_price)) {
                    applyServerPatch({ energy_price: val });
                  }
                }}
              />
            </label>
          </div>

          <label className="dp-draft-field">
            <span className="dp-draft-label">{t('draft.intensity')}</span>
            <select
              className="dp-draft-input"
              aria-label={t('draft.intensity')}
              value={intensityClass}
              disabled={isBusy}
              onChange={e => {
                const nextCls = e.target.value;
                setIntensityClass(nextCls);
                if (nextCls) applyServerPatch({ intensity_class: nextCls });
              }}
            >
              <option value="">{t('draft.autoFromTitle')}</option>
              {INTENSITY_KEYS.map(val => (
                <option key={val} value={val}>{t(`draft.intensity.${val}`)}</option>
              ))}
            </select>
          </label>

          {draft.needs_effort && !effortInput && (
            <div className="dp-draft-ask">
              <span className="dp-draft-clay">{t('draft.howLong')}</span>
              <div className="dp-draft-chips">
                {EFFORT_CHIPS.map(chip => (
                  <button
                    key={chip.label}
                    type="button"
                    className="dp-draft-chip"
                    disabled={isBusy}
                    onClick={() => {
                      setEffortInput(String(chip.hours));
                      applyServerPatch({ estimated_hours: chip.hours });
                    }}
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* 4. Editable Blocks <= 120m (FR-CAP-04, FR-CAP-06, FR-CAP-07) */}
          <div className="dp-draft-field">
            <div className="dp-draft-label-row">
              <span className="dp-draft-label">
                {t('draft.stepsHeader', { count: blocks.length })}
              </span>
              <button
                type="button"
                className="dp-draft-link-btn"
                disabled={isBusy}
                onClick={handleAddBlock}
              >
                {t('draft.addStep')}
              </button>
            </div>
            {blocks.length > 0 && (
              <div className="dp-draft-blocks">
                {blocks.map((blk, idx) => (
                  <div key={`${blk.sequence || idx}-${idx}`} className="dp-draft-block-row">
                    <input
                      type="text"
                      className="dp-draft-block-title"
                      aria-label={`${t('draft.title')} ${idx + 1}`}
                      value={blk.title || ''}
                      disabled={isBusy}
                      onChange={e => handleBlockChange(idx, 'title', e.target.value)}
                    />
                    <input
                      type="number"
                      min="5"
                      max="120"
                      step="5"
                      className="dp-draft-block-mins"
                      aria-label={`${t('common.minShort')} ${idx + 1}`}
                      value={blk.duration_minutes ?? 30}
                      disabled={isBusy}
                      onChange={e => handleBlockChange(idx, 'duration_minutes', e.target.value)}
                    />
                    <span className="dp-draft-block-unit">m</span>
                    {blocks.length > 1 && (
                      <button
                        type="button"
                        className="dp-draft-block-del"
                        aria-label={`${t('assistant.remove')} ${idx + 1}`}
                        disabled={isBusy}
                        onClick={() => handleRemoveBlock(idx)}
                      >
                        ×
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {localError && <div className="dp-draft-error">{localError}</div>}

          {/* 5. Confirm / Discard (FR-CAP-14, FR-CAP-15, NFR-USE-02) */}
          <div className="dp-draft-actions">
            <button
              type="button"
              className="dp-draft-btn dp-draft-btn--primary"
              disabled={isBusy}
              onClick={handleConfirmClick}
            >
              {busy ? t('common.saving') : t('draft.confirmCreate')}
            </button>
            <button
              type="button"
              className="dp-draft-btn dp-draft-btn--quiet"
              disabled={isBusy}
              onClick={handleDiscardClick}
            >
              {t('draft.discard')}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
