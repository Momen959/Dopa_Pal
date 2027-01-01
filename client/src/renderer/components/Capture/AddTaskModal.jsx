import React, { useEffect, useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './AddTaskModal.css';

const LEVEL_BAR_HEIGHTS = [6, 12, 18, 24, 18, 12, 6];

function formatRecordingTimer(seconds) {
  const safe = Math.max(0, Math.floor(Number(seconds) || 0));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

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

function CloseIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" className="dp-atm-close-svg">
      <line x1="1" y1="1" x2="13" y2="13" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <line x1="13" y1="1" x2="1" y2="13" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  );
}

function SparkIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <path
        d="M11 1 L13.4 8.6 L21 11 L13.4 13.4 L11 21 L8.6 13.4 L1 11 L8.6 8.6 Z"
        fill="currentColor"
      />
    </svg>
  );
}

function MicIcon() {
  return (
    <svg width="22" height="26" viewBox="0 0 22 26" aria-hidden="true">
      <rect x="6" y="2" width="10" height="16" rx="5" fill="currentColor" />
      <path d="M2 16 Q11 26 20 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function FormLinesIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
      <rect x="1" y="1" width="16" height="3.2" rx="1.6" fill="currentColor" />
      <rect x="1" y="8" width="16" height="3.2" rx="1.6" fill="currentColor" />
      <rect x="1" y="15" width="9" height="3.2" rx="1.6" fill="currentColor" />
    </svg>
  );
}

/**
 * Pure presentational Add Task Modal surface covering all six 36-add-task-modal-* states
 * (Flow 8 Phase 3, 3-capture Batch 2; SRS FR-CAP-01..16):
 *   - 36-add-task-modal-options (3 lifted door rows + quiet note)
 *   - 36-add-task-modal-voice   (Voice Memo row active recording with clay dot, timer, 7 level bars)
 *   - 36-add-task-modal-ai      (unstructured thought textarea + full-width Review Draft pill + note)
 *   - 36-add-task-modal-manual  (4 stacked labeled fields + full-width Review Task Draft pill)
 *   - 36-add-task-modal-draft   (nested lifted draft card + solid Confirm & Create + Discard)
 *   - 36-add-task-modal-saving  (nested lifted draft card + disabled lavender Saving… + double-press note)
 */
export function AddTaskModalSurface({
  t,
  dir,
  view = 'options', // 'options' | 'ai' | 'manual' | 'draft'
  isRecording = false,
  recordingSeconds = 0,
  isSaving = false,
  isSubmitting = false,
  aiText = '',
  setAiText,
  taskData = { title: '', duration: '', due: '', notes: '' },
  setTaskData,
  draft = null,
  showPageHeader = false,
  onSelectView,
  onToggleRecording,
  onSubmitAi,
  onSubmitManual,
  onConfirmDraft,
  onDiscardDraft,
  onClose,
}) {
  const effectiveSaving = view === 'draft' && (isSaving || isSubmitting);
  const screenId =
    view === 'ai'
      ? '36-add-task-modal-ai'
      : view === 'manual'
        ? '36-add-task-modal-manual'
        : view === 'draft'
          ? (effectiveSaving ? '36-add-task-modal-saving' : '36-add-task-modal-draft')
          : (isRecording ? '36-add-task-modal-voice' : '36-add-task-modal-options');

  const pageSub =
    screenId === '36-add-task-modal-ai'
      ? t('modal.pageSubAi')
      : screenId === '36-add-task-modal-voice'
        ? t('modal.pageSubVoice')
        : screenId === '36-add-task-modal-manual'
          ? t('modal.pageSubManual')
          : screenId === '36-add-task-modal-saving'
            ? t('modal.pageSubSaving')
            : screenId === '36-add-task-modal-draft'
              ? t('modal.pageSubDraft')
              : t('modal.pageSubOptions');

  const blocks = Array.isArray(draft?.blocks) ? draft.blocks : [];
  const effortText = formatEffortDisplay(draft?.estimated_hours);
  const deadlineRaw =
    draft?.deadline_raw || (draft?.deadline ? String(draft.deadline).slice(0, 16).replace('T', ' ') : '');

  const isMissingDeadline =
    !draft?.no_deadline_confirmed && (Boolean(draft?.needs_deadline) || (!deadlineRaw && !draft?.deadline));
  const isMissingEffort = Boolean(draft?.needs_effort) && !effortText;
  const draftStatusTone = isMissingDeadline || isMissingEffort ? 'warn' : 'ready';
  const draftStatusText = isMissingDeadline
    ? t('draft.statusNeedsDeadline')
    : isMissingEffort
      ? t('draft.statusNeedsEffort')
      : t('draft.statusReady');

  const dialogModClass =
    screenId === '36-add-task-modal-ai'
      ? ' dp-atm-dialog--ai'
      : screenId === '36-add-task-modal-voice'
        ? ' dp-atm-dialog--voice'
        : screenId === '36-add-task-modal-manual'
          ? ' dp-atm-dialog--manual'
          : screenId === '36-add-task-modal-saving'
            ? ' dp-atm-dialog--saving'
            : screenId === '36-add-task-modal-draft'
              ? ' dp-atm-dialog--draft'
              : ' dp-atm-dialog--options';

  return (
    <div
      className={`dp-atm-page${showPageHeader ? '' : ' dp-atm-page--overlay'}`}
      dir={dir}
      data-screen={screenId}
    >
      {showPageHeader && (
        <header className="dp-atm-header">
          <div className="dp-atm-kicker">{t('bubble.newTask')}</div>
          <h1 className="dp-atm-page-title">{t('modal.pageTitle')}</h1>
          <p className="dp-atm-page-sub">{pageSub}</p>
        </header>
      )}

      <div
        className="dp-atm-scrim"
        onClick={(e) => {
          if (e.target === e.currentTarget && !effectiveSaving) onClose?.();
        }}
      >
        <section
          className={`dp-atm-dialog${dialogModClass}`}
          role="dialog"
          aria-modal="true"
          aria-label={t('bubble.newTask')}
        >
          <div className="dp-atm-dialog-head">
            <h2 className="dp-atm-dialog-title">{t('bubble.newTask')}</h2>
            <button
              type="button"
              className="dp-atm-close-btn"
              aria-label={t('common.close')}
              disabled={effectiveSaving}
              onClick={onClose}
            >
              <CloseIcon />
            </button>
          </div>

          {/* 36-options & 36-voice (recording inline inside Voice Memo row) */}
          {view === 'options' && (
            <div className="dp-atm-options">
              <button
                type="button"
                className="dp-atm-door-row"
                aria-disabled={isRecording || undefined}
                onClick={() => {
                  if (!isRecording) onSelectView?.('ai');
                }}
              >
                <span className="dp-atm-icon-well" aria-hidden="true">
                  <SparkIcon />
                </span>
                <span className="dp-atm-door-text">
                  <span className="dp-atm-door-title">{t('bubble.aiSmartInput')}</span>
                  <span className="dp-atm-door-desc">{t('bubble.aiSmartInputDesc')}</span>
                </span>
              </button>

              <button
                type="button"
                className={`dp-atm-door-row${isRecording ? ' is-recording' : ''}`}
                onClick={onToggleRecording}
              >
                <span className={`dp-atm-icon-well${isRecording ? ' is-recording' : ''}`} aria-hidden="true">
                  {isRecording ? <span className="dp-atm-rec-dot" /> : <MicIcon />}
                </span>
                <span className="dp-atm-door-text">
                  <span className="dp-atm-door-title">
                    {isRecording ? t('modal.recordingStop') : t('bubble.voiceMemo')}
                  </span>
                  <span className="dp-atm-door-desc">
                    {isRecording ? (
                      <>
                        <span className="dp-atm-rec-time" dir="ltr">
                          {formatRecordingTimer(recordingSeconds)}
                        </span>
                        {' · '}
                        {t('modal.recordingOngoing')}
                      </>
                    ) : (
                      t('bubble.voiceMemoDesc')
                    )}
                  </span>
                </span>
                {isRecording && (
                  <span className="dp-atm-level-bars" aria-hidden="true">
                    {LEVEL_BAR_HEIGHTS.map((h, i) => (
                      <span
                        key={i}
                        className="dp-atm-level-bar"
                        style={{ height: `${h}px` }}
                      />
                    ))}
                  </span>
                )}
              </button>

              <button
                type="button"
                className="dp-atm-door-row"
                aria-disabled={isRecording || undefined}
                onClick={() => {
                  if (!isRecording) onSelectView?.('manual');
                }}
              >
                <span className="dp-atm-icon-well" aria-hidden="true">
                  <FormLinesIcon />
                </span>
                <span className="dp-atm-door-text">
                  <span className="dp-atm-door-title">{t('bubble.manualEntry')}</span>
                  <span className="dp-atm-door-desc">{t('bubble.manualEntryDesc')}</span>
                </span>
              </button>

              {!isRecording && (
                <p className="dp-atm-note">{t('modal.optionsNote')}</p>
              )}
            </div>
          )}

          {/* 36-ai: Smart Input */}
          {view === 'ai' && (
            <form
              className="dp-atm-ai-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (!isSubmitting && aiText.trim()) onSubmitAi?.();
              }}
            >
              <textarea
                className="dp-atm-textarea"
                dir="auto"
                aria-label={t('bubble.aiSmartInput')}
                placeholder={t('modal.pasteTaskPlaceholder')}
                value={aiText}
                disabled={isSubmitting}
                onChange={(e) => setAiText?.(e.target.value)}
              />
              <button
                type="submit"
                className="dp-atm-full-btn"
                disabled={isSubmitting}
              >
                {isSubmitting ? t('bubble.drafting') : t('bubble.reviewDraft')}
              </button>
              <p className="dp-atm-note">{t('modal.aiNote')}</p>
            </form>
          )}

          {/* 36-manual: Structured 4-field Manual Form */}
          {view === 'manual' && (
            <form
              className="dp-atm-manual-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (!isSubmitting && taskData.title?.trim()) onSubmitManual?.();
              }}
            >
              <label className="dp-atm-field">
                <span className="dp-atm-field-label">{t('modal.fieldTaskTitle')}</span>
                <input
                  type="text"
                  className="dp-atm-field-input"
                  dir="auto"
                  placeholder={t('bubble.taskPlaceholder')}
                  value={taskData.title || ''}
                  disabled={isSubmitting}
                  onChange={(e) => setTaskData?.({ ...taskData, title: e.target.value })}
                />
              </label>

              <label className="dp-atm-field">
                <span className="dp-atm-field-label">{t('modal.fieldDuration')}</span>
                <input
                  type="text"
                  className="dp-atm-field-input"
                  dir="auto"
                  placeholder={t('modal.durationPlaceholder')}
                  value={taskData.duration || ''}
                  disabled={isSubmitting}
                  onChange={(e) => setTaskData?.({ ...taskData, duration: e.target.value })}
                />
              </label>

              <label className="dp-atm-field">
                <span className="dp-atm-field-label">{t('modal.fieldDueDate')}</span>
                <input
                  type="text"
                  className="dp-atm-field-input"
                  dir="auto"
                  placeholder={t('modal.dueDatePlaceholder')}
                  value={taskData.due || ''}
                  disabled={isSubmitting}
                  onChange={(e) => setTaskData?.({ ...taskData, due: e.target.value })}
                />
              </label>

              <label className="dp-atm-field">
                <span className="dp-atm-field-label">{t('modal.fieldNotes')}</span>
                <textarea
                  className="dp-atm-field-input dp-atm-field-input--notes"
                  dir="auto"
                  placeholder={t('modal.notesPlaceholder')}
                  value={taskData.notes || ''}
                  disabled={isSubmitting}
                  onChange={(e) => setTaskData?.({ ...taskData, notes: e.target.value })}
                />
              </label>

              <button
                type="submit"
                className="dp-atm-full-btn dp-atm-full-btn--manual"
                disabled={isSubmitting}
              >
                {isSubmitting ? t('bubble.drafting') : t('modal.reviewTaskDraft')}
              </button>
            </form>
          )}

          {/* 36-draft & 36-saving: Nested Draft Card + Confirm & Create / Saving… */}
          {view === 'draft' && draft && (
            <div className="dp-atm-draft-wrap">
              <div className="dp-atm-nested-draft" data-draft-id={draft.id}>
                <div className="dp-atm-nested-head">
                  <span className="dp-atm-kind-pill">{t('draft.kicker')}</span>
                  <span className={`dp-atm-status-pill dp-atm-status-pill--${draftStatusTone}`}>
                    {draftStatusText}
                  </span>
                </div>

                <div className="dp-atm-nested-sec">
                  <div className="dp-atm-nested-label">{t('draft.title')}</div>
                  <div className="dp-atm-nested-title" dir="auto">{draft.title}</div>
                </div>

                <div className="dp-atm-nested-rule" aria-hidden="true" />

                <div className="dp-atm-nested-sec">
                  <div className="dp-atm-nested-label">{t('draft.deadline')}</div>
                  <div className="dp-atm-nested-val" dir="auto">
                    {draft.no_deadline_confirmed
                      ? t('draft.noDeadline')
                      : (deadlineRaw || draft.deadline_display || t('draft.whenDue'))}
                  </div>
                  {!draft.no_deadline_confirmed && draft.deadline_display && (
                    <div className="dp-atm-nested-sub" dir="auto">
                      {t('draft.understood')} {draft.deadline_display}
                    </div>
                  )}
                </div>

                <div className="dp-atm-nested-rule" aria-hidden="true" />

                <div className="dp-atm-nested-sec">
                  <div className="dp-atm-nested-label">{t('draft.effortHours')}</div>
                  <div className="dp-atm-nested-effort-row">
                    <span className="dp-atm-nested-val">
                      {effortText || t('draft.howLong')}
                    </span>
                    <span className="dp-atm-energy-pill">
                      {draft.energy_price != null
                        ? `${draft.energy_price} ${t('common.energy')}`
                        : t('draft.auto')}
                    </span>
                  </div>
                </div>

                <div className="dp-atm-nested-rule" aria-hidden="true" />

                <div className="dp-atm-nested-sec">
                  <div className="dp-atm-nested-label">
                    {t('draft.stepsHeader', { count: blocks.length })}
                  </div>
                  {blocks.length > 0 ? (
                    <div className="dp-atm-nested-steps">
                      {blocks.map((b, idx) => (
                        <div key={b.id || `${idx}-${b.title}`} className="dp-atm-nested-step-row">
                          <span className="dp-atm-nested-step-title" dir="auto">{b.title}</span>
                          <span className="dp-atm-nested-step-mins">{b.duration_minutes ?? 30}m</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="dp-atm-nested-sub">{t('draft.noStepsYet')}</div>
                  )}
                </div>
              </div>

              <div className="dp-atm-draft-actions">
                <button
                  type="button"
                  className={`dp-atm-confirm-btn${effectiveSaving ? ' is-saving' : ''}`}
                  disabled={effectiveSaving}
                  onClick={() => onConfirmDraft?.(draft)}
                >
                  {effectiveSaving ? t('common.saving') : t('draft.confirmCreate')}
                </button>
                <button
                  type="button"
                  className="dp-atm-discard-btn"
                  disabled={effectiveSaving}
                  onClick={() => onDiscardDraft?.(draft.id)}
                >
                  {t('draft.discard')}
                </button>
              </div>

              {effectiveSaving && (
                <p className="dp-atm-note dp-atm-note--saving">{t('modal.savingNote')}</p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

/**
 * Interactive Add Task Modal (36-add-task-modal-options/ai/voice/manual/draft/saving).
 * Manages live recording elapsed seconds and routes every door through the TaskDraft flow.
 */
export default function AddTaskModal({
  view = 'options',
  isRecording = false,
  isSubmitting = false,
  aiText = '',
  setAiText,
  taskData,
  setTaskData,
  draft = null,
  onSelectView,
  onToggleRecording,
  onSubmitAi,
  onSubmitManual,
  onConfirmDraft,
  onDiscardDraft,
  onClose,
}) {
  const { t, dir } = useLanguage();
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    if (!isRecording) {
      setRecordingSeconds(0);
      return undefined;
    }
    const id = setInterval(() => {
      setRecordingSeconds((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(id);
  }, [isRecording]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !isSaving) onClose?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isSaving, onClose]);

  const handleConfirm = async (activeDraft) => {
    if (isSaving || isSubmitting || !activeDraft) return;
    setIsSaving(true);
    try {
      await onConfirmDraft?.(activeDraft, {}, Boolean(activeDraft.no_deadline_confirmed));
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <AddTaskModalSurface
      t={t}
      dir={dir}
      view={view}
      isRecording={isRecording}
      recordingSeconds={recordingSeconds}
      isSaving={isSaving}
      isSubmitting={isSubmitting}
      aiText={aiText}
      setAiText={setAiText}
      taskData={taskData}
      setTaskData={setTaskData}
      draft={draft}
      showPageHeader={false}
      onSelectView={onSelectView}
      onToggleRecording={onToggleRecording}
      onSubmitAi={onSubmitAi}
      onSubmitManual={onSubmitManual}
      onConfirmDraft={handleConfirm}
      onDiscardDraft={onDiscardDraft}
      onClose={onClose}
    />
  );
}
