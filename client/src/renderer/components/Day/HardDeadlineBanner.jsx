import React from 'react';
import { useLanguage } from '../../contexts/LanguageContext';

/**
 * 40-hard-deadline-banner-b (Flow 8 Phase 3, 1-first-run Batch 2; SRS FR-INT-03/04/07).
 *
 * Sits above the two Today columns (never over them) when a hard-deadline interrupt is
 * delivered and Focus Mode is off. Matches 40-hard-deadline-banner-b.svg:
 * - Cream lift banner (rx 16, card-bg, 1px card-edge, 10/6/2 lift)
 * - Left: clay dot + HARD DEADLINE eyebrow, Fraunces 15 italic title, semibold 10px message
 * - Right: solid plum "Start it now" pill + soft lavender "Move" pill
 */
export default function HardDeadlineBanner({
  title,
  message,
  busy = false,
  onStartNow,
  onMove,
}) {
  const { t } = useLanguage();

  return (
    <section
      className="dp-hd-banner"
      role="alert"
      data-component="40-hard-deadline-banner"
    >
      <div className="dp-hd-banner-copy">
        <div className="dp-hd-banner-eyebrow">
          <span className="dp-hd-banner-dot" aria-hidden="true" />
          <span>{t('day.hardDeadlineBadge')}</span>
        </div>
        <h2 className="dp-hd-banner-title" dir="auto">
          {t('day.hardDeadlineTitle', { title })}
        </h2>
        {message && (
          <p className="dp-hd-banner-msg" dir="auto">{message}</p>
        )}
      </div>

      <div className="dp-hd-banner-actions">
        <button
          type="button"
          className="dp-hd-btn dp-hd-btn--primary"
          disabled={busy}
          onClick={onStartNow}
        >
          {t('day.startItNow')}
        </button>
        <button
          type="button"
          className="dp-hd-btn dp-hd-btn--soft"
          disabled={busy}
          onClick={onMove}
        >
          {t('day.moveShort')}
        </button>
      </div>
    </section>
  );
}
