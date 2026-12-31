import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';

/**
 * 58-deadline-deck-{resting,next,brushed,last}-b (Flow 8 Phase 3, 5-tasks).
 *
 * One component carrying all four states of the deadline deck:
 * - resting (58-deadline-deck-resting-b)
 * - next    (58-deadline-deck-next-b)
 * - brushed (58-deadline-deck-brushed-b — card shifted +40px & muted, Undo pill floating above)
 * - last    (58-deadline-deck-last-b — 1 of N left, last-card footer)
 */
export default function DeadlineDeckView({
  cards = [],
  whyLine = '',
  totalCount = null,
  initialIndex = 0,
  initialBrushed = false,
  onKeepCard,
  onBrushCard,
  onUndoBrush,
  onClose,
}) {
  const { t, dir } = useLanguage();
  const [index, setIndex] = useState(initialIndex);
  const [brushed, setBrushed] = useState(initialBrushed);
  const [busy, setBusy] = useState(false);

  const safeCards = Array.isArray(cards) ? cards : [];
  const total = totalCount ?? safeCards.length;
  const current = safeCards[index] || safeCards[0] || null;
  const remaining = Math.max(0, safeCards.length - index - (brushed ? 1 : 0));
  const displayLeft = brushed ? Math.max(1, remaining) : Math.max(1, safeCards.length - index);
  const isLast = !brushed && index >= safeCards.length - 1;

  if (!current) {
    return (
      <div className="dp-tsk-root" dir={dir} data-screen="58-deadline-deck">
        <div className="dp-tsk-kicker">{t('tasks.deckKicker')}</div>
        <h1 className="dp-tsk-title">{t('tasks.deckTitle')}</h1>
        <p className="dp-tsk-subtitle">{t('tasks.deckSub')}</p>
        {onClose && (
          <button type="button" className="dp-tsk-back-link" onClick={onClose}>
            ‹ {t('tasks.backToTasks')}
          </button>
        )}
      </div>
    );
  }

  const handleKeep = async () => {
    setBusy(true);
    try {
      await onKeepCard?.(current);
      if (index + 1 < safeCards.length) {
        setIndex((i) => i + 1);
        setBrushed(false);
      } else {
        onClose?.();
      }
    } finally {
      setBusy(false);
    }
  };

  const handleNotNow = async () => {
    setBusy(true);
    try {
      await onBrushCard?.(current);
      setBrushed(true);
    } finally {
      setBusy(false);
    }
  };

  const handleUndo = async () => {
    setBusy(true);
    try {
      await onUndoBrush?.(current);
      setBrushed(false);
    } finally {
      setBusy(false);
    }
  };

  const deckState = brushed ? 'brushed' : isLast ? 'last' : index > 0 ? 'next' : 'resting';

  return (
    <div
      className="dp-tsk-root dp-deck-root"
      dir={dir}
      data-screen={`58-deadline-deck-${deckState}`}
    >
      <div className="dp-tsk-header-block">
        <div className="dp-tsk-kicker">{t('tasks.deckKicker')}</div>
        <h1 className="dp-tsk-title">{t('tasks.deckTitle')}</h1>
        <p className="dp-tsk-subtitle">{t('tasks.deckSub')}</p>
      </div>

      {onClose && (
        <button type="button" className="dp-tsk-back-link dp-deck-back" onClick={onClose}>
          ‹ {t('tasks.backToTasks')}
        </button>
      )}

      {/* Dimmed backdrop day surface (784x470 at 1100w, rx 16) */}
      <div className="dp-deck-backdrop">
        <div className="dp-deck-top-bar">
          <span className="dp-deck-why" dir="auto">
            {whyLine || current.whyLine || current.description}
          </span>

          {brushed && (
            <button
              type="button"
              className="dp-deck-brushed-pill"
              disabled={busy}
              onClick={handleUndo}
            >
              {t('tasks.deckBrushedUndo')}
            </button>
          )}

          <span className="dp-deck-left-pill">
            {t('tasks.deckLeftCount', { left: displayLeft, total: Math.max(total, displayLeft) })}
          </span>
        </div>

        {/* Elevated cream deck card (440x334, rx 28, lift shadow) */}
        <article className={`dp-deck-card${brushed ? ' is-brushed' : ''}`}>
          <div className="dp-deck-eyebrow">{t('tasks.deckEyebrow')}</div>

          {current.source && (
            <span className="dp-deck-source-pill">
              {t('tasks.deckFromSource', { source: current.source })}
            </span>
          )}

          <h2 className="dp-deck-card-title" dir="auto">
            {current.title}
          </h2>
          <p className="dp-deck-card-desc" dir="auto">
            {current.description}
          </p>

          <div className="dp-deck-facts">
            <div className="dp-deck-fact">
              <span className="dp-deck-fact-label">{t('tasks.deckDueLabel')}</span>
              <span className="dp-deck-fact-value" dir="auto">{current.dueLabel}</span>
            </div>
            <div className="dp-deck-fact">
              <span className="dp-deck-fact-label">{t('tasks.deckLengthLabel')}</span>
              <span className="dp-deck-fact-value">{current.lengthLabel}</span>
            </div>
            <div className="dp-deck-fact">
              <span className="dp-deck-fact-label">{t('tasks.deckStepsLabel')}</span>
              <span className="dp-deck-fact-value">{(current.steps || []).length}</span>
            </div>
          </div>

          <div className="dp-deck-steps">
            <div className="dp-deck-steps-label">{t('tasks.deckStepsLabel')}</div>
            <div className="dp-deck-steps-list">
              {(current.steps || []).map((st, idx) => (
                <div key={st.id || idx} className="dp-deck-step-row">
                  <span className="dp-deck-step-title" dir="auto">{st.title}</span>
                  <span className="dp-deck-step-len">{st.durationLabel}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="dp-deck-card-footer">
            {isLast ? t('tasks.deckLastFooter') : t('tasks.deckCardFooter')}
          </div>
        </article>

        {/* Pill actions (shown on resting / next / last; hidden while brushed) */}
        {!brushed && (
          <div className="dp-deck-actions">
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--ghost"
              disabled={busy}
              onClick={handleNotNow}
            >
              {t('tasks.deckNotNow')}
            </button>
            <button
              type="button"
              className="dp-tsk-pill-btn dp-tsk-pill-btn--primary"
              disabled={busy}
              onClick={handleKeep}
            >
              {t('tasks.deckKeepIt')}
            </button>
          </div>
        )}
      </div>

      <p className="dp-deck-bottom-note">{t('tasks.deckBottomNote')}</p>
    </div>
  );
}
