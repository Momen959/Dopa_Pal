import React from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './BeforeYouSkip.css';

/**
 * 95-before-you-skip-b (Flow 8 Phase 3, 1-first-run Batch 2 / Habits).
 *
 * Shows the person's own prior reflection words back without arguing, alongside an honest
 * weekly count pill, optional Vault rationale line, the primary "Do the two minutes" action,
 * and an equal-weight "Skip today" exit.
 */
export default function BeforeYouSkipView({
  quotedWords = '',
  attributionDate = '',
  doneThisWeek = 0,
  targetThisWeek = 5,
  vaultLine = '',
  busy = false,
  onDoTwoMinutes,
  onSkipToday,
}) {
  const { t, dir } = useLanguage();

  return (
    <div className="dp-skip-root" dir={dir} data-screen="95-before-you-skip">
      <header className="dp-skip-header">
        <div className="dp-skip-kicker">{t('nav.habits')}</div>
        <h1 className="dp-skip-title">{t('habits.skipTitle')}</h1>
        <p className="dp-skip-sub">{t('habits.skipSub')}</p>
      </header>

      <section className="dp-skip-card">
        <div className="dp-skip-words-label">{t('habits.skipWordsLabel')}</div>
        {quotedWords && (
          <blockquote className="dp-skip-quote" dir="auto">
            “{quotedWords}”
          </blockquote>
        )}
        {attributionDate && (
          <p className="dp-skip-attr">
            {t('habits.skipAttribution', { date: attributionDate })}
          </p>
        )}

        <div className="dp-skip-rule" aria-hidden="true" />

        <span className="dp-skip-count-pill">
          {t('habits.skipWeekCount', { done: doneThisWeek, total: targetThisWeek })}
        </span>

        {vaultLine && (
          <p className="dp-skip-vault-line" dir="auto">{vaultLine}</p>
        )}

        <div className="dp-skip-actions">
          <button
            type="button"
            className="dp-skip-primary-btn"
            disabled={busy}
            onClick={onDoTwoMinutes}
          >
            {t('habits.skipDoTwoMinutes')}
          </button>
          <button
            type="button"
            className="dp-skip-exit-btn"
            disabled={busy}
            onClick={onSkipToday}
          >
            {t('habits.skipToday')}
          </button>
        </div>
      </section>
    </div>
  );
}
