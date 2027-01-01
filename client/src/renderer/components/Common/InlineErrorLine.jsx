import React from 'react';
import './InlineErrorLine.css';

/**
 * Shared Inline Error Line (4-today/124-inline-error-b.svg).
 * One blush-clay line placed inside the surface that failed (above actions or under
 * the card) — never opens a modal dialog, and clears on the next successful action.
 */
export default function InlineErrorLine({
  message,
  placement = 'inline', // 'inline' | 'under'
  className = '',
}) {
  if (!message) return null;
  const classes = [
    'dp-inline-error',
    placement === 'under' ? 'dp-inline-error--under' : '',
    className,
  ].filter(Boolean).join(' ');

  return (
    <div className={classes} role="alert" aria-live="polite" dir="auto">
      {message}
    </div>
  );
}

/**
 * Three-surface pattern reference view for 124-inline-error-b (Check-up load error
 * above actions, Check-up saving error under the card, Proposal edit error above actions).
 * Built directly from the live <InlineErrorLine /> component.
 */
export function InlineErrorShowcaseSurface({
  t,
  dir,
  onAction,
}) {
  const noop = onAction || (() => {});
  return (
    <div className="dp-err-page" dir={dir} data-screen="124-inline-error">
      <header className="dp-err-header">
        <span className="dp-day-kicker">{t('error.inlineKicker')}</span>
        <h1 className="dp-day-serif">{t('error.inlineTitle')}</h1>
        <p className="dp-day-sub">{t('error.inlineSub')}</p>
      </header>

      <div className="dp-err-grid">
        {/* Card 1: Check-up load error (inline above actions) */}
        <div className="dp-err-col">
          <section className="dp-err-card" aria-label={t('error.surfaceCheckup')}>
            <span className="dp-err-card-kicker">{t('error.surfaceCheckup')}</span>
            <h2 className="dp-err-card-title">{t('day.checkupPageTitle')}</h2>
            <p className="dp-err-card-body">{t('error.surfaceCheckupBody')}</p>
            <InlineErrorLine message={t('day.checkupLoadError')} />
            <div className="dp-err-card-actions">
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('day.setToday')}
              </button>
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('day.backToToday')}
              </button>
            </div>
          </section>
        </div>

        {/* Card 2: Check-up saving error (under the card) */}
        <div className="dp-err-col">
          <section className="dp-err-card" aria-label={t('error.surfaceCheckupSaving')}>
            <span className="dp-err-card-kicker">{t('error.surfaceCheckupSaving')}</span>
            <h2 className="dp-err-card-title">{t('error.surfaceCheckupSavingTitle')}</h2>
            <p className="dp-err-card-body">{t('error.surfaceCheckupSavingBody')}</p>
            <div className="dp-err-card-actions">
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('day.setToday')}
              </button>
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('day.backToToday')}
              </button>
            </div>
          </section>
          <InlineErrorLine message={t('day.checkupSaveError')} placement="under" />
        </div>

        {/* Card 3: Proposal edit error (inline above Save / Cancel) */}
        <div className="dp-err-col">
          <section className="dp-err-card" aria-label={t('error.surfaceProposal')}>
            <span className="dp-err-card-kicker">{t('error.surfaceProposal')}</span>
            <h2 className="dp-err-card-title">{t('common.edit')}</h2>
            <p className="dp-err-card-body">{t('error.surfaceProposalBody')}</p>
            <InlineErrorLine message={t('error.proposalEditInvalid')} />
            <div className="dp-err-card-actions">
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('common.save')}
              </button>
              <button type="button" className="dp-err-pill-btn" onClick={noop}>
                {t('common.cancel')}
              </button>
            </div>
          </section>
        </div>
      </div>

      <footer className="dp-err-notes">
        <p className="dp-err-note">{t('error.inlinePlacementNote')}</p>
        <p className="dp-err-note">{t('error.inlineClearsNote')}</p>
      </footer>
    </div>
  );
}
