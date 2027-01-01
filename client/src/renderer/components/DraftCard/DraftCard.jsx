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

function formatEffortDisplay(rawHours) {
  const num = parseFloat(rawHours);
  if (!Number.isFinite(num) || num <= 0) return '';
  const totalMins = Math.round(num * 60);
  const h = Math.floor(totalMins / 60);
  const m = totalMins % 60;
  if (h > 0 && m > 0) return `${h}h ${m}m`;
  if (h > 0) return `${h}h`;
  return `${m}m`;
}

/**
 * Shared Capture Draft Card — Interface System v1.1 (Flow 8 Phase 3, 3-capture Batch 1;
 * SRS v1.4 Flow 1: FR-CAP-03..15, UI/UX Table 16).
 *
 * Covers all four draft-card states identically across every capture door:
 *   - 32-draft-card                  (Ready — sage green pill, clean typography, editable on click)
 *   - 33-draft-card-deadline-missing (Needs a deadline — amber pill, amber-underlined prompt + quick chips)
 *   - 34-draft-card-effort-missing   (Needs an effort — amber pill, quick effort chips + Auto energy + amber guidance)
 *   - 35-draft-card-invalid          (Cannot create — clay pill + clay-underlined error above actions)
 *
 * Never displays a confidence percentage and never creates a task until Confirm & Create is pressed.
 */
export default function DraftCard({
  draft,
  compact = false,
  disabled = false,
  initialError = '',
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
  const [intensityClass, setIntensityClass] = useState(draft?.intensity_class || 'standard');
  const [blocks, setBlocks] = useState(() => (Array.isArray(draft?.blocks) ? draft.blocks : []));
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState(initialError || '');

  // Inline click-to-edit toggles keep resting state identical to v1.1 references 32..35
  const [editingDeadline, setEditingDeadline] = useState(false);
  const [editingEffort, setEditingEffort] = useState(false);
  const [editingEnergy, setEditingEnergy] = useState(false);
  const [editingStepIdx, setEditingStepIdx] = useState(null);

  useEffect(() => {
    setTitle(draft?.title || '');
    setNoDeadline(Boolean(draft?.no_deadline_confirmed));
    setDeadlineInput(
      draft?.no_deadline_confirmed
        ? ''
        : (draft?.deadline_raw || (draft?.deadline ? String(draft.deadline).slice(0, 16).replace('T', ' ') : ''))
    );
    setEffortInput(draft?.estimated_hours != null ? String(draft.estimated_hours) : '');
    setEnergyInput(draft?.energy_price != null ? String(draft.energy_price) : '');
    setIntensityClass(draft?.intensity_class || 'standard');
    setBlocks(Array.isArray(draft?.blocks) ? draft.blocks : []);
    setLocalError(initialError || '');
    setEditingDeadline(false);
    setEditingEffort(false);
    setEditingEnergy(false);
    setEditingStepIdx(null);
  }, [
    draft?.id,
    draft?.status,
    draft?.title,
    draft?.deadline,
    draft?.deadline_raw,
    draft?.no_deadline_confirmed,
    draft?.estimated_hours,
    draft?.energy_price,
    draft?.intensity_class,
    draft?.blocks,
    initialError,
  ]);

  if (!draft) return null;

  const isBusy = disabled || busy;

  const hasDeadlineValue =
    noDeadline || Boolean(String(deadlineInput || '').trim()) || Boolean(draft.deadline);
  const isMissingDeadline = !noDeadline && (Boolean(draft.needs_deadline) || !hasDeadlineValue);
  const parsedEffort = parseFloat(effortInput);
  const hasEffortValue = Number.isFinite(parsedEffort) && parsedEffort >= 0.25;
  const isMissingEffort = Boolean(draft.needs_effort) && !hasEffortValue;
  const hasError = Boolean(localError);

  const cardState = !isOpen
    ? draft.status
    : hasError
      ? 'invalid'
      : isMissingDeadline
        ? 'needs-deadline'
        : isMissingEffort
          ? 'needs-effort'
          : 'ready';

  const screenId =
    cardState === 'invalid'
      ? '35-draft-card-invalid'
      : cardState === 'needs-deadline'
        ? '33-draft-card-deadline-missing'
        : cardState === 'needs-effort'
          ? '34-draft-card-effort-missing'
          : '32-draft-card';

  const statusPillText =
    cardState === 'invalid'
      ? t('draft.statusCannotCreate')
      : cardState === 'needs-deadline'
        ? t('draft.statusNeedsDeadline')
        : cardState === 'needs-effort'
          ? t('draft.statusNeedsEffort')
          : cardState === 'ready'
            ? t('draft.statusReady')
            : draft.status;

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
      setLocalError(err?.response?.data?.detail || err?.message || t('draft.errNeedDeadline'));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmClick = async () => {
    if (!isOpen || isBusy) return;
    setLocalError('');

    if (isMissingDeadline) {
      setLocalError(t('draft.errNeedDeadline'));
      return;
    }
    const hasEffort = hasEffortValue || blocks.length > 0;
    if (!hasEffort) {
      setLocalError(t('draft.errNeedEffort'));
      return;
    }

    setBusy(true);
    try {
      const patch = buildPatch({ sendBlocks: blocks.length > 0 });
      await onConfirm?.(draft, patch, Boolean(noDeadline));
    } catch (err) {
      setLocalError(err?.response?.data?.detail || err?.message || t('draft.errNeedDeadline'));
    } finally {
      setBusy(false);
    }
  };

  const handleDiscardClick = async () => {
    if (!isOpen || isBusy) return;
    setBusy(true);
    setLocalError('');
    try {
      await onDiscard?.(draft.id);
    } catch (err) {
      setLocalError(err?.response?.data?.detail || err?.message || '');
    } finally {
      setBusy(false);
    }
  };

  const handleBlockChange = (idx, field, val) => {
    setBlocks((prev) => prev.map((b, i) => (i === idx ? { ...b, [field]: val } : b)));
  };

  const handleAddBlock = () => {
    const nextIdx = blocks.length + 1;
    setBlocks((prev) => [
      ...prev,
      {
        sequence: nextIdx,
        title: `${(title || draft.title || 'Task').trim()} — Step ${nextIdx}`,
        duration_minutes: 30,
      },
    ]);
    setEditingStepIdx(blocks.length);
  };

  const handleRemoveBlock = (idx) => {
    setBlocks((prev) => prev.filter((_, i) => i !== idx));
    setEditingStepIdx(null);
  };

  const effortFormatted = formatEffortDisplay(effortInput);

  return (
    <div
      className={`dp-draft-card dp-draft-card--${cardState}${compact ? ' dp-draft-card--compact' : ''}`}
      data-draft-id={draft.id}
      data-screen={screenId}
      dir={dir}
    >
      {/* Top pill header: Task draft (left) + Ready / Needs a deadline / Needs an effort / Cannot create (right) */}
      <div className="dp-draft-head">
        <span className="dp-draft-kind-pill">{t('draft.kicker')}</span>
        <span className={`dp-draft-status-pill dp-draft-status-pill--${cardState}`}>
          {statusPillText}
        </span>
      </div>

      {!isOpen ? (
        <div className="dp-draft-closed">
          <div className="dp-draft-closed-title" dir="auto">{draft.title}</div>
          {draft.deadline_display && (
            <div className="dp-draft-closed-meta">{draft.deadline_display}</div>
          )}
          {draft.status === 'discarded' && (
            <div className="dp-draft-closed-note">{t('draft.discardedNote')}</div>
          )}
        </div>
      ) : (
        <div className="dp-draft-body">
          {/* 1. TITLE (FR-CAP-04) */}
          <div className="dp-draft-section">
            <label className="dp-draft-label" htmlFor={`dp-draft-title-${draft.id}`}>
              {t('draft.title')}
            </label>
            <input
              id={`dp-draft-title-${draft.id}`}
              type="text"
              className="dp-draft-title-input"
              dir="auto"
              value={title}
              disabled={isBusy}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>

          <div className="dp-draft-rule" aria-hidden="true" />

          {/* 2. DEADLINE (FR-CAP-04, FR-CAP-05, FR-CAP-08..11) */}
          <div className="dp-draft-section">
            <div className="dp-draft-label-row">
              <span className="dp-draft-label">{t('draft.deadline')}</span>
              <label className="dp-draft-nodl">
                <input
                  type="checkbox"
                  className="dp-draft-checkbox-native"
                  checked={noDeadline}
                  disabled={isBusy}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setNoDeadline(checked);
                    setEditingDeadline(false);
                    if (checked) {
                      setDeadlineInput('');
                      applyServerPatch({ no_deadline_confirmed: true, deadline: '' });
                    }
                  }}
                />
                <span className={`dp-draft-checkbox-box${noDeadline ? ' is-checked' : ''}`} aria-hidden="true">
                  {noDeadline && '✓'}
                </span>
                <span>{t('draft.noDeadline')}</span>
              </label>
            </div>

            {noDeadline ? (
              <div className="dp-draft-value-muted">{t('draft.noDeadline')}</div>
            ) : editingDeadline ? (
              <div className="dp-draft-inline-edit">
                <input
                  type="text"
                  className="dp-draft-edit-input"
                  dir="auto"
                  autoFocus
                  aria-label={t('draft.deadline')}
                  placeholder={t('draft.deadlinePlaceholder')}
                  value={deadlineInput}
                  disabled={isBusy}
                  onChange={(e) => setDeadlineInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && deadlineInput.trim()) {
                      e.preventDefault();
                      setEditingDeadline(false);
                      applyServerPatch({ deadline: deadlineInput, no_deadline_confirmed: false });
                    } else if (e.key === 'Escape') {
                      setEditingDeadline(false);
                    }
                  }}
                />
                <button
                  type="button"
                  className="dp-draft-mini-btn"
                  disabled={isBusy || !deadlineInput.trim()}
                  onClick={() => {
                    setEditingDeadline(false);
                    applyServerPatch({ deadline: deadlineInput, no_deadline_confirmed: false });
                  }}
                >
                  {t('common.apply')}
                </button>
              </div>
            ) : isMissingDeadline ? (
              <div className="dp-draft-ask">
                <button
                  type="button"
                  className="dp-draft-question-btn"
                  disabled={isBusy}
                  onClick={() => setEditingDeadline(true)}
                >
                  <span className="dp-draft-warn-underline">{t('draft.whenDue')}</span>
                </button>
                {Array.isArray(draft.suggested_deadlines) && draft.suggested_deadlines.length > 0 && (
                  <div className="dp-draft-chips dp-draft-chips--deadline">
                    {draft.suggested_deadlines.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        className="dp-draft-choice-pill dp-draft-choice-pill--md"
                        disabled={isBusy}
                        onClick={() => {
                          setDeadlineInput(opt.label || opt.value.slice(0, 16).replace('T', ' '));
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
            ) : (
              <div className="dp-draft-deadline-filled">
                <button
                  type="button"
                  className="dp-draft-plain-value"
                  dir="auto"
                  disabled={isBusy}
                  onClick={() => setEditingDeadline(true)}
                >
                  {deadlineInput || draft.deadline_display}
                </button>
                {draft.deadline_display && (
                  <div className="dp-draft-resolved" dir="auto">
                    {t('draft.understood')} {draft.deadline_display}
                    {draft.deadline_ambiguous && draft.deadline_matched_text && (
                      <span className="dp-draft-clay-note"> · {t('draft.dayFirst')} ({draft.deadline_matched_text})</span>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="dp-draft-rule" aria-hidden="true" />

          {/* 3. EFFORT (HOURS) & ENERGY PRICE (FR-CAP-04, Rule #5) */}
          <div className="dp-draft-split-row">
            <div className="dp-draft-split-col">
              <span className="dp-draft-label">{t('draft.effortHours')}</span>
              {editingEffort ? (
                <div className="dp-draft-inline-edit">
                  <input
                    type="number"
                    min="0.25"
                    max="200"
                    step="0.25"
                    autoFocus
                    className="dp-draft-edit-input"
                    aria-label={t('draft.effortHours')}
                    placeholder="1.5"
                    value={effortInput}
                    disabled={isBusy}
                    onChange={(e) => setEffortInput(e.target.value)}
                    onBlur={() => {
                      setEditingEffort(false);
                      const val = parseFloat(effortInput);
                      if (Number.isFinite(val) && val >= 0.25 && val !== Number(draft.estimated_hours)) {
                        applyServerPatch({ estimated_hours: val });
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        setEditingEffort(false);
                        const val = parseFloat(effortInput);
                        if (Number.isFinite(val) && val >= 0.25) {
                          applyServerPatch({ estimated_hours: val });
                        }
                      }
                    }}
                  />
                </div>
              ) : isMissingEffort ? (
                <div className="dp-draft-ask dp-draft-ask--tight">
                  <button
                    type="button"
                    className="dp-draft-plain-value"
                    disabled={isBusy}
                    onClick={() => setEditingEffort(true)}
                  >
                    {t('draft.howLong')}
                  </button>
                  <div className="dp-draft-chips">
                    {EFFORT_CHIPS.map((chip) => (
                      <button
                        key={chip.label}
                        type="button"
                        className="dp-draft-choice-pill dp-draft-choice-pill--sm"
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
              ) : (
                <button
                  type="button"
                  className="dp-draft-plain-value"
                  disabled={isBusy}
                  onClick={() => setEditingEffort(true)}
                >
                  {effortFormatted || t('draft.howLong')}
                </button>
              )}
            </div>

            <div className="dp-draft-split-col dp-draft-split-col--price">
              <span className="dp-draft-label">{t('draft.energyPrice')}</span>
              {editingEnergy ? (
                <input
                  type="number"
                  min="1"
                  max="5000"
                  step="1"
                  autoFocus
                  className="dp-draft-edit-input dp-draft-edit-input--sm"
                  aria-label={t('draft.energyPrice')}
                  placeholder={t('draft.auto')}
                  value={energyInput}
                  disabled={isBusy}
                  onChange={(e) => setEnergyInput(e.target.value)}
                  onBlur={() => {
                    setEditingEnergy(false);
                    const val = parseFloat(energyInput);
                    if (Number.isFinite(val) && val >= 1 && val !== Number(draft.energy_price)) {
                      applyServerPatch({ energy_price: val });
                    }
                  }}
                />
              ) : (
                <button
                  type="button"
                  className="dp-draft-energy-pill"
                  disabled={isBusy}
                  onClick={() => setEditingEnergy(true)}
                >
                  {energyInput && !isMissingEffort
                    ? `${energyInput} ${t('common.energy')}`
                    : t('draft.auto')}
                </button>
              )}
            </div>
          </div>

          <div className="dp-draft-rule" aria-hidden="true" />

          {/* 4. KIND OF WORK (INTENSITY) — 6-pill row matching 32..35 */}
          <div className="dp-draft-section">
            <span className="dp-draft-label">{t('draft.intensity')}</span>
            <div className="dp-draft-intensity-row" role="radiogroup" aria-label={t('draft.intensity')}>
              {INTENSITY_KEYS.map((val) => {
                const selected = (intensityClass || 'standard') === val;
                return (
                  <button
                    key={val}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    className={`dp-draft-intensity-pill${selected ? ' is-selected' : ''}`}
                    disabled={isBusy}
                    onClick={() => {
                      setIntensityClass(val);
                      applyServerPatch({ intensity_class: val });
                    }}
                  >
                    {t(`draft.intensity.${val}`)}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="dp-draft-rule" aria-hidden="true" />

          {/* 5. STEPS (FR-CAP-04, FR-CAP-06, FR-CAP-07) */}
          <div className="dp-draft-section dp-draft-section--steps">
            <span className="dp-draft-label">
              {t('draft.stepsHeader', { count: blocks.length })}
            </span>

            {blocks.length > 0 ? (
              <>
                <div className="dp-draft-steps-list">
                  {blocks.map((blk, idx) => (
                    editingStepIdx === idx ? (
                      <div key={`${blk.sequence || idx}-${idx}`} className="dp-draft-step-edit-row">
                        <input
                          type="text"
                          className="dp-draft-edit-input"
                          dir="auto"
                          autoFocus
                          aria-label={`${t('draft.title')} ${idx + 1}`}
                          value={blk.title || ''}
                          disabled={isBusy}
                          onChange={(e) => handleBlockChange(idx, 'title', e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === 'Escape') setEditingStepIdx(null);
                          }}
                        />
                        <input
                          type="number"
                          min="5"
                          max="120"
                          step="5"
                          className="dp-draft-edit-mins"
                          aria-label={`${t('common.minShort')} ${idx + 1}`}
                          value={blk.duration_minutes ?? 30}
                          disabled={isBusy}
                          onChange={(e) => handleBlockChange(idx, 'duration_minutes', e.target.value)}
                        />
                        <span className="dp-draft-step-unit">m</span>
                        {blocks.length > 1 && (
                          <button
                            type="button"
                            className="dp-draft-step-del"
                            aria-label={`${t('assistant.remove')} ${idx + 1}`}
                            disabled={isBusy}
                            onClick={() => handleRemoveBlock(idx)}
                          >
                            ×
                          </button>
                        )}
                      </div>
                    ) : (
                      <button
                        key={`${blk.sequence || idx}-${idx}`}
                        type="button"
                        className="dp-draft-step-row"
                        disabled={isBusy}
                        onClick={() => setEditingStepIdx(idx)}
                      >
                        <span className="dp-draft-step-title" dir="auto">{blk.title}</span>
                        <span className="dp-draft-step-mins">{blk.duration_minutes ?? 30}m</span>
                      </button>
                    )
                  ))}
                </div>
                <button
                  type="button"
                  className="dp-draft-add-step-link"
                  disabled={isBusy}
                  onClick={handleAddBlock}
                >
                  {t('draft.addStep')}
                </button>
              </>
            ) : (
              <div className="dp-draft-no-steps-wrap">
                <div className="dp-draft-no-steps">{t('draft.noStepsYet')}</div>
                {isMissingEffort && !hasError && (
                  <div className="dp-draft-effort-guidance">
                    <span className="dp-draft-warn-underline">{t('draft.errNeedEffort')}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          {!(blocks.length === 0 && isMissingEffort && !hasError) && (
            <div className="dp-draft-rule dp-draft-rule--footer" aria-hidden="true" />
          )}

          {/* 35-draft-card-invalid clay failure line */}
          {hasError && (
            <div className="dp-draft-failure-wrap" role="alert">
              <span className="dp-draft-failure-line">{localError}</span>
            </div>
          )}

          {/* 6. Confirm & Create / Discard (FR-CAP-14, FR-CAP-15, NFR-USE-02) */}
          <div className="dp-draft-actions">
            <button
              type="button"
              className="dp-draft-confirm-btn"
              disabled={isBusy}
              onClick={handleConfirmClick}
            >
              {busy ? t('common.saving') : t('draft.confirmCreate')}
            </button>
            <button
              type="button"
              className="dp-draft-discard-btn"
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

/**
 * Full-page Task Draft view matching 32..35 references inside AppRail.
 */
export function DraftCardPage({
  draft,
  initialError = '',
  disabled = false,
  onSyncDraft,
  onConfirm,
  onDiscard,
}) {
  const { t, dir } = useLanguage();
  const isMissingDeadline =
    !draft?.no_deadline_confirmed && (Boolean(draft?.needs_deadline) || !draft?.deadline);
  const isMissingEffort = Boolean(draft?.needs_effort) && draft?.estimated_hours == null;

  let pageTitle = t('draft.pageTitleReady');
  let pageSub = t('draft.pageSubReady');
  if (initialError) {
    pageTitle = t('draft.pageTitleInvalid');
    pageSub = t('draft.pageSubInvalid');
  } else if (isMissingDeadline) {
    pageTitle = t('draft.pageTitleDeadline');
    pageSub = t('draft.pageSubDeadline');
  } else if (isMissingEffort) {
    pageTitle = t('draft.pageTitleEffort');
    pageSub = t('draft.pageSubEffort');
  }

  return (
    <div className="dp-draft-page" dir={dir}>
      <header className="dp-draft-page-header">
        <div className="dp-draft-page-kicker">{t('draft.kicker')}</div>
        <h1 className="dp-draft-page-title">{pageTitle}</h1>
        <p className="dp-draft-page-sub">{pageSub}</p>
      </header>
      <div className="dp-draft-page-stage">
        <DraftCard
          draft={draft}
          initialError={initialError}
          disabled={disabled}
          onSyncDraft={onSyncDraft}
          onConfirm={onConfirm}
          onDiscard={onDiscard}
        />
      </div>
    </div>
  );
}
