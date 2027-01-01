import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import api from '../../services/api';
import './CaptureSheet.css';

/**
 * Pure presentational Capture Sheet surface covering all three 31-capture states
 * (Flow 8 Phase 3, 3-capture Batch 1; SRS FR-CAP-01..04, FR-CAP-14..15):
 *   - 31-capture-sheet   (empty input, quiet guidance lines)
 *   - 31b-capture-reading (typed input with plum caret, "Reading the sentence…")
 *   - 31-capture-draft   (typed input + nested understood draft preview with Confirm & Create / Discard)
 */
export function CaptureSheetSurface({
  t,
  dir,
  value = '',
  onChangeValue,
  reading = false,
  draft = null,
  busy = false,
  errorMsg = '',
  showPageHeader = true,
  onSubmitLine,
  onConfirmDraft,
  onDiscardDraft,
  onClose,
}) {
  const screenId = draft
    ? '31-capture-draft'
    : reading
      ? '31b-capture-reading'
      : '31-capture-sheet';

  const steps = Array.isArray(draft?.blocks) ? draft.blocks : [];
  const deadlineLabel = draft?.deadline_raw || draft?.deadline_display || '';

  return (
    <div
      className={`dp-cap-page${showPageHeader ? '' : ' dp-cap-page--overlay'}`}
      dir={dir}
      data-screen={screenId}
    >
      {showPageHeader && (
        <header className="dp-cap-header">
          <div className="dp-cap-kicker">{t('capture.kicker')}</div>
          <h1 className="dp-cap-title">{t('capture.sheetPageTitle')}</h1>
          <p className="dp-cap-sub">
            {reading ? t('capture.sheetReadingSub') : t('capture.sheetPageSub')}
          </p>
        </header>
      )}

      <div
        className="dp-cap-scrim"
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose?.();
        }}
      >
        <section
          className={`dp-cap-sheet${draft ? ' dp-cap-sheet--with-draft' : ''}`}
          role="dialog"
          aria-modal="true"
          aria-label={t('capture.kicker')}
        >
          <h2 className="dp-cap-sheet-title">{t('capture.kicker')}</h2>

          <form
            className="dp-cap-field-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!busy && !reading && value.trim()) {
                onSubmitLine?.(value.trim());
              }
            }}
          >
            <div className={`dp-cap-field-wrap${reading ? ' is-reading' : ''}`}>
              {reading ? (
                <div className="dp-cap-reading-display" dir="auto">
                  <span className="dp-cap-reading-text">{value}</span>
                  <span className="dp-cap-caret" aria-hidden="true" />
                </div>
              ) : (
                <input
                  type="text"
                  className="dp-cap-input"
                  dir="auto"
                  aria-label={t('capture.placeholder')}
                  placeholder={t('capture.placeholder')}
                  value={value}
                  disabled={busy}
                  onChange={(e) => onChangeValue?.(e.target.value)}
                />
              )}
            </div>
          </form>

          {errorMsg && (
            <p className="dp-cap-error-line" role="alert">{errorMsg}</p>
          )}

          {reading ? (
            <p className="dp-cap-reading-line" role="status">
              {t('capture.readingLine')}
            </p>
          ) : draft ? (
            <div className="dp-cap-draft-card" data-draft-id={draft.id}>
              <div className="dp-cap-draft-kicker">{t('capture.understoodLabel')}</div>
              <div className="dp-cap-draft-title-row">
                <h3 className="dp-cap-draft-title" dir="auto">{draft.title}</h3>
                {draft.energy_price != null && (
                  <span className="dp-cap-energy-pill">
                    {draft.energy_price} {t('common.energy')}
                  </span>
                )}
              </div>

              {deadlineLabel && (
                <div className="dp-cap-draft-meta" dir="auto">
                  {t('capture.deadlinePrefix', { deadline: deadlineLabel })}
                </div>
              )}

              <div className="dp-cap-draft-meta">
                {t('draft.stepsHeader', { count: steps.length })}
              </div>

              {steps.length > 0 && (
                <ol className="dp-cap-step-list">
                  {steps.map((step, idx) => (
                    <li key={step.id || `${idx}-${step.title}`} className="dp-cap-step-item">
                      <span className="dp-cap-step-seq">{idx + 1}</span>
                      <span className="dp-cap-step-title" dir="auto">{step.title}</span>
                      <span className="dp-cap-step-dur">{step.duration_minutes}m</span>
                    </li>
                  ))}
                </ol>
              )}

              <div className="dp-cap-draft-actions">
                <button
                  type="button"
                  className="dp-cap-confirm-btn"
                  disabled={busy}
                  onClick={() => onConfirmDraft?.(draft)}
                >
                  {busy ? t('common.saving') : t('draft.confirmCreate')}
                </button>
                <button
                  type="button"
                  className="dp-cap-discard-btn"
                  disabled={busy}
                  onClick={() => onDiscardDraft?.(draft.id)}
                >
                  {t('draft.discard')}
                </button>
              </div>
            </div>
          ) : (
            <div className="dp-cap-empty-notes">
              <p className="dp-cap-empty-line">{t('capture.emptyLine')}</p>
              <p className="dp-cap-empty-line">{t('capture.emptyNote')}</p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

/**
 * Interactive Capture Sheet (31-capture-sheet / 31b-capture-reading / 31-capture-draft).
 * Routes every capture door through `api.createDraft` — never creates a task until Confirm.
 */
export default function CaptureSheet({
  sourceDoor = 'sheet',
  showPageHeader = false,
  onCreated,
  onClose,
}) {
  const { t, dir } = useLanguage();
  const [value, setValue] = useState('');
  const [reading, setReading] = useState(false);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const handleSubmitLine = async (rawText) => {
    setReading(true);
    setErrorMsg('');
    try {
      const res = await api.createDraft({ raw_text: rawText, source_door: sourceDoor });
      if (res?.draft) {
        setDraft(res.draft);
      } else {
        setErrorMsg(t('capture.emptyLine'));
      }
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || t('capture.emptyLine'));
    } finally {
      setReading(false);
    }
  };

  const handleConfirmDraft = async (activeDraft) => {
    if (!activeDraft || busy) return;
    setBusy(true);
    setErrorMsg('');
    try {
      const res = await api.confirmDraft(
        activeDraft.id,
        Boolean(activeDraft.no_deadline_confirmed)
      );
      onCreated?.(res?.draft || activeDraft);
      setDraft(null);
      setValue('');
      onClose?.();
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || t('draft.errNeedDeadline'));
    } finally {
      setBusy(false);
    }
  };

  const handleDiscardDraft = async (draftId) => {
    if (!draftId || busy) return;
    setBusy(true);
    setErrorMsg('');
    try {
      await api.discardDraft(draftId);
      setDraft(null);
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || '');
    } finally {
      setBusy(false);
    }
  };

  return (
    <CaptureSheetSurface
      t={t}
      dir={dir}
      value={value}
      onChangeValue={(next) => {
        setValue(next);
        if (draft) setDraft(null);
        if (errorMsg) setErrorMsg('');
      }}
      reading={reading}
      draft={draft}
      busy={busy}
      errorMsg={errorMsg}
      showPageHeader={showPageHeader}
      onSubmitLine={handleSubmitLine}
      onConfirmDraft={handleConfirmDraft}
      onDiscardDraft={handleDiscardDraft}
      onClose={onClose}
    />
  );
}
