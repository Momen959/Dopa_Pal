import React from 'react';
import SettingsShell, { isolateLtr } from './SettingsShell';

const FOUR_STEPS = [
  { n: 1, titleKey: 'settings.moveStep1Title', descKey: 'settings.moveStep1Desc' },
  { n: 2, titleKey: 'settings.moveStep2Title', descKey: 'settings.moveStep2Desc' },
  { n: 3, titleKey: 'settings.moveStep3Title', descKey: 'settings.moveStep3Desc' },
  { n: 4, titleKey: 'settings.moveStep4Title', descKey: 'settings.moveStep4Desc' },
];

/**
 * 112-settings-storage-b
 * Storage overview: current store, 4 big Fraunces count tiles, what leaves, what is encrypted,
 * and Review the four steps CTA.
 */
export function SettingsStorageOverviewSurface({
  currentStoreLine,
  backupNoticeText = '',
  counts = [
    { id: 'tasks', value: '1 284', labelKey: 'settings.countTasks' },
    { id: 'blocks', value: '3 902', labelKey: 'settings.countBlocks' },
    { id: 'notes', value: '86', labelKey: 'settings.countNotes' },
    { id: 'recordings', value: '11', labelKey: 'settings.countRecordings' },
  ],
  leavesBody,
  encryptedBody,
  moveBody,
  onReviewSteps,
  onOpenExport,
  onSelectCategory,
  t,
  dir,
}) {
  return (
    <SettingsShell
      screenId="112-settings-storage"
      activeCategory="privacy"
      subOverride={t('settings.privacySub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('dashboard.catPrivacy')}</span>
          <p className="dp-set-pane-sub">{t('settings.privacyOverviewSub')}</p>
        </div>
        {onOpenExport ? (
          <button
            type="button"
            className="dp-set-sub-link"
            data-set-action="open-storage-export"
            onClick={onOpenExport}
          >
            {t('settings.subTabExport')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.whereDataLives')}</span>
        <div className="dp-set-hairline" />
        <p className="dp-set-store-lead">{currentStoreLine || t('settings.currentStoreServer')}</p>
        {backupNoticeText ? (
          <p className="dp-set-store-backup-note" dir="auto">{backupNoticeText}</p>
        ) : null}

        <div className="dp-set-count-grid">
          {counts.map((c) => (
            <div key={c.id} className="dp-set-count-tile">
              <span className="dp-set-count-num">{isolateLtr(c.value)}</span>
              <span className="dp-set-count-lbl">{c.label || t(c.labelKey)}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.whatLeavesDevice')}</span>
        <div className="dp-set-hairline" />
        <p className="dp-set-store-body">{leavesBody || t('settings.leavesDefaultBody')}</p>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.whatIsEncrypted')}</span>
        <div className="dp-set-hairline" />
        <p className="dp-set-store-body">{encryptedBody || t('settings.encryptedDefaultBody')}</p>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.moveStorage')}</span>
        <div className="dp-set-hairline" />
        <p className="dp-set-store-body">{moveBody || t('settings.moveOverviewBody')}</p>
        <div className="dp-set-signout-row">
          <button
            type="button"
            className="dp-set-soft-pill-btn"
            data-set-action="review-four-steps"
            onClick={onReviewSteps}
          >
            {t('settings.reviewFourSteps')}
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 112-settings-storage-export-b
 * Two lifted cards: Export my data (JSON) and Review account deletion.
 */
export function SettingsStorageExportSurface({
  exportBusy = false,
  importBusy = false,
  deleteBusy = false,
  deviceCopyDeleted = false,
  exportFeedback = '',
  onExportNow,
  onImportFile,
  onDeleteLocalCopy,
  onReviewDeletion,
  onOpenOverview,
  onSelectCategory,
  t,
  dir,
}) {
  return (
    <SettingsShell
      screenId="112-settings-storage-export"
      activeCategory="privacy"
      subOverride={t('settings.privacySub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('dashboard.catPrivacy')}</span>
          <p className="dp-set-pane-sub">{t('settings.privacyExportSub')}</p>
        </div>
        {onOpenOverview ? (
          <button
            type="button"
            className="dp-set-sub-link"
            data-set-action="open-storage-overview"
            onClick={onOpenOverview}
          >
            {t('settings.subTabOverview')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.exportDeleteHeading')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-export-card">
          <strong className="dp-set-row-strong">{t('settings.exportMyDataTitle')}</strong>
          <span className="dp-set-row-italic">{t('settings.exportMyDataSub')}</span>
          <div className="dp-set-export-actions">
            <button
              type="button"
              className="dp-set-cta-pill dp-set-cta-pill--sm"
              data-set-action="export-now"
              disabled={exportBusy}
              onClick={onExportNow}
            >
              {exportBusy ? t('settings.exporting') : t('settings.exportNow')}
            </button>

            {onImportFile ? (
              <label className="dp-set-soft-pill-btn dp-set-soft-pill-btn--sm dp-set-file-pill">
                {importBusy ? t('settings.importing') : t('settings.importFile')}
                <input
                  type="file"
                  accept="application/json,.json"
                  className="dp-set-sr-input"
                  disabled={importBusy}
                  onChange={onImportFile}
                />
              </label>
            ) : (
              <button type="button" className="dp-set-soft-pill-btn dp-set-soft-pill-btn--sm">
                {t('settings.importFile')}
              </button>
            )}
          </div>
          {exportFeedback ? (
            <span className="dp-set-export-caption" role="status">{exportFeedback}</span>
          ) : null}
        </div>

        <div className="dp-set-export-card">
          <strong className="dp-set-row-strong">{t('settings.reviewDeletion')}</strong>
          <span className="dp-set-row-italic">{t('settings.reviewDelCardSub')}</span>
          <div className="dp-set-export-actions">
            <button
              type="button"
              className="dp-set-soft-pill-btn dp-set-soft-pill-btn--sm"
              data-set-action="delete-local-copy"
              onClick={onDeleteLocalCopy}
            >
              {deviceCopyDeleted ? t('settings.deviceCopyDeleted') : t('settings.deleteLocalCopyShort')}
            </button>

            <button
              type="button"
              className="dp-set-clay-pill"
              data-set-action="review-deletion"
              disabled={deleteBusy}
              onClick={onReviewDeletion}
            >
              {deleteBusy ? t('common.loading') : t('settings.reviewDeletion')}
            </button>
          </div>
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 112-settings-storage-{move-b,moving-b,receipt-b}
 * Four verified steps + 2 confirmations + Move button / Moving progress / Verified receipt.
 */
export function SettingsStorageMoveSurface({
  screenId,
  phase = 'ready', // 'ready' | 'moving' | 'receipt'
  targetMode = 'device', // 'device' | 'server'
  check1 = false,
  check2 = false,
  currentStep = 2,
  receipt = null, // { time: '22:41', rows: '5 283' }
  onToggleCheck1,
  onToggleCheck2,
  onStartMove,
  onBackOverview,
  onSelectCategory,
  t,
  dir,
}) {
  const isMoving = phase === 'moving';
  const isReceipt = phase === 'receipt';
  const resolvedScreenId =
    screenId ||
    (isMoving
      ? '112-settings-storage-moving'
      : isReceipt
        ? '112-settings-storage-receipt'
        : '112-settings-storage-move');

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="privacy"
      subOverride={t('settings.privacyMoveSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('dashboard.catPrivacy')}</span>
          <p className="dp-set-pane-sub">{t('settings.privacyMoveStepsSub')}</p>
        </div>
        {onBackOverview ? (
          <button
            type="button"
            className="dp-set-sub-link"
            data-set-action="back-storage-overview"
            onClick={onBackOverview}
          >
            {t('settings.subTabOverview')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.theFourSteps')}</span>
        <div className="dp-set-hairline" />

        <ol className="dp-set-steps-list">
          {FOUR_STEPS.map((st) => (
            <li key={st.n} className="dp-set-step-row">
              <span className="dp-set-step-num" aria-hidden="true">{st.n}</span>
              <div className="dp-set-focus-copy">
                <strong className="dp-set-row-strong">{t(st.titleKey)}</strong>
                <span className="dp-set-row-italic">{t(st.descKey)}</span>
              </div>
            </li>
          ))}
        </ol>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.beforeItRuns')}</span>
        <div className="dp-set-hairline" />
        <p className="dp-set-store-body">{t('settings.beforeItRunsBody')}</p>

        <label className="dp-set-check-row">
          <input
            type="checkbox"
            className="dp-set-checkbox"
            data-set-check="move-1"
            checked={check1}
            disabled={isMoving || isReceipt}
            onChange={(e) => onToggleCheck1 && onToggleCheck1(e.target.checked)}
          />
          <span className="dp-set-check-text">{t('settings.moveCheck1')}</span>
        </label>

        <label className="dp-set-check-row">
          <input
            type="checkbox"
            className="dp-set-checkbox"
            data-set-check="move-2"
            checked={check2}
            disabled={isMoving || isReceipt}
            onChange={(e) => onToggleCheck2 && onToggleCheck2(e.target.checked)}
          />
          <span className="dp-set-check-text">{t('settings.moveCheck2')}</span>
        </label>
      </div>

      {isReceipt ? (
        <div className="dp-set-svc-banner" role="status">
          <strong className="dp-set-svc-banner-title">
            {t('settings.moveReceiptTitle', { time: isolateLtr(receipt?.time || '22:41') })}
          </strong>
          <span className="dp-set-svc-banner-body">
            {t('settings.moveReceiptSub', { rows: isolateLtr(receipt?.rows || '5 283') })}
          </span>
        </div>
      ) : isMoving ? (
        <div className="dp-set-move-action-row">
          <button type="button" className="dp-set-cta-pill dp-set-cta-pill--wide is-saving" disabled>
            {t('settings.copyingVerifying')}
          </button>
          <span className="dp-set-state-pill dp-set-state-pill--saving" role="status">
            {t('settings.stepXofY', { step: currentStep, total: 4 })}
          </span>
        </div>
      ) : (
        <div className="dp-set-move-action-col">
          <button
            type="button"
            className="dp-set-cta-pill dp-set-cta-pill--wide"
            data-set-action="start-storage-move"
            onClick={onStartMove}
          >
            {targetMode === 'server' ? t('settings.moveToServer') : t('settings.moveToDevice')}
          </button>
          <span className="dp-set-row-italic">{t('settings.moveSourceStaysNote')}</span>
        </div>
      )}
    </SettingsShell>
  );
}
