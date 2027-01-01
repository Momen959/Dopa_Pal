import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './SyncDeck.css';

/**
 * Pure presentational Sync Deck card view (6-sync/87-sync-deck-b).
 * One found item at a time over the capture scrim, brushed away or kept.
 */
export function SyncDeckSurface({
  t,
  dir,
  direction,
  item = null,
  index = 1,
  total = 5,
  busy = false,
  dragOffsetX = 0,
  onPointerDown,
  onPointerMove,
  onPointerUp,
  onKeep,
  onNotNow,
  onBack,
}) {
  const effectiveDir = dir || direction || 'ltr';
  const tiltDeg = Math.max(-10, Math.min(10, dragOffsetX * 0.04));

  return (
    <div className="dp-sdeck-page" dir={effectiveDir} data-screen="87-sync-deck">
      <header className="dp-sdeck-header">
        <div className="dp-sdeck-head-top">
          <span className="dp-sdeck-kicker">{t('sync.kickerShort')}</span>
          {onBack && (
            <button type="button" className="dp-sdeck-back-btn" onClick={onBack}>
              {t('syncDeck.backToQueue')}
            </button>
          )}
        </div>
        <h1 className="dp-sdeck-title">{t('syncDeck.title')}</h1>
        <p className="dp-sdeck-sub">{t('syncDeck.sub')}</p>
      </header>

      <div className="dp-sdeck-stage">
        {item ? (
          <article
            className="dp-sdeck-card"
            style={
              dragOffsetX
                ? { transform: `translateX(${dragOffsetX}px) rotate(${tiltDeg}deg)` }
                : undefined
            }
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
          >
            {item.source_chip && (
              <span className="dp-sdeck-source-pill">{item.source_chip}</span>
            )}
            <h2 className="dp-sdeck-card-title dp-bidi-auto" dir="auto">
              {item.title}
            </h2>
            {item.detail && (
              <p className="dp-sdeck-card-detail" dir="auto">
                {item.detail}
              </p>
            )}

            <div className="dp-sdeck-counter-block">
              <span className="dp-sdeck-counter-kicker">{t('syncDeck.leftToday')}</span>
              <span className="dp-sdeck-counter-num">
                {t('syncDeck.ofCount', { index, total })}
              </span>
            </div>

            <p className="dp-sdeck-card-hint" dir="auto">
              {t('syncDeck.hint')}
            </p>

            <div className="dp-sdeck-actions">
              <button
                type="button"
                className="dp-sdeck-primary-btn"
                disabled={busy}
                onClick={() => onKeep?.(item)}
              >
                {t('syncDeck.keepIt')}
              </button>
              <button
                type="button"
                className="dp-sdeck-soft-btn"
                disabled={busy}
                onClick={() => onNotNow?.(item)}
              >
                {t('syncDeck.notNow')}
              </button>
            </div>
          </article>
        ) : null}
      </div>
    </div>
  );
}

/**
 * Three-stage swipe choreography surface (6-sync/88-sync-deck-swipe-b):
 * Leaving -> Squaring up -> Arriving.
 */
export function SyncDeckSwipeSurface({
  t,
  dir,
  direction,
  item = null,
  index = 1,
  total = 5,
}) {
  const effectiveDir = dir || direction || 'ltr';
  const countLabel = t('syncDeck.ofCount', { index, total });

  const phases = [
    {
      id: 'leaving',
      cardClass: 'dp-sdeck-mini-card dp-sdeck-mini-card--leaving',
      hint: t('syncDeck.hintLeaving'),
      caption: t('syncDeck.phaseLeaving'),
      accent: false,
    },
    {
      id: 'squaring',
      cardClass: 'dp-sdeck-mini-card dp-sdeck-mini-card--squaring',
      hint: t('syncDeck.hintSquaring'),
      caption: t('syncDeck.phaseSquaring'),
      accent: true,
    },
    {
      id: 'arriving',
      cardClass: 'dp-sdeck-mini-card dp-sdeck-mini-card--arriving',
      hint: t('syncDeck.hintArriving'),
      caption: t('syncDeck.phaseArriving'),
      accent: false,
    },
  ];

  return (
    <div className="dp-sdeck-page" dir={effectiveDir} data-screen="88-sync-deck-swipe">
      <header className="dp-sdeck-header">
        <span className="dp-sdeck-kicker">{t('sync.kickerShort')}</span>
        <h1 className="dp-sdeck-title">{t('syncDeck.title')}</h1>
        <p className="dp-sdeck-sub">{t('syncDeck.swipeSub')}</p>
      </header>

      <div className="dp-sdeck-swipe-stage">
        <div className="dp-sdeck-swipe-fan">
          {phases.map(ph => (
            <div key={ph.id} className={`dp-sdeck-swipe-slot dp-sdeck-swipe-slot--${ph.id}`}>
              <article className={ph.cardClass}>
                {item?.source_chip && (
                  <span className="dp-sdeck-source-pill">{item.source_chip}</span>
                )}
                <h2 className="dp-sdeck-mini-title dp-bidi-auto" dir="auto">
                  {item?.title || ''}
                </h2>
                <div className="dp-sdeck-mini-counter">
                  <span className="dp-sdeck-counter-kicker">{t('syncDeck.leftToday')}</span>
                  <span className="dp-sdeck-mini-num">{countLabel}</span>
                </div>
                <p className="dp-sdeck-mini-hint" dir="auto">{ph.hint}</p>
              </article>
              <span className={`dp-sdeck-phase-label${ph.accent ? ' is-accent' : ''}`}>
                {ph.caption}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * Interactive Sync Deck controller wired into SyncQueueView (FR-SYN-01..13).
 */
export default function SyncDeckView({
  items = [],
  busy = false,
  onKeepItem,
  onDismissItem,
  onBack,
}) {
  const { t, dir, direction } = useLanguage();
  const [cursor, setCursor] = useState(0);
  const [dragStartX, setDragStartX] = useState(null);
  const [dragOffsetX, setDragOffsetX] = useState(0);

  const safeItems = Array.isArray(items) ? items : [];
  const current = safeItems[cursor] || safeItems[0] || null;
  const displayIndex = safeItems.length > 0 ? Math.min(cursor + 1, safeItems.length) : 0;

  const advance = () => {
    setDragOffsetX(0);
    setDragStartX(null);
    if (cursor + 1 < safeItems.length) {
      setCursor(c => c + 1);
    } else {
      onBack?.();
    }
  };

  const handleKeep = async (it) => {
    await onKeepItem?.(it.item_id);
    advance();
  };

  const handleNotNow = async (it) => {
    if (onDismissItem) {
      await onDismissItem(it.item_id);
    }
    advance();
  };

  const handlePointerDown = (e) => {
    if (e.target.closest('button')) return;
    setDragStartX(e.clientX);
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };

  const handlePointerMove = (e) => {
    if (dragStartX === null) return;
    setDragOffsetX(e.clientX - dragStartX);
  };

  const handlePointerUp = () => {
    if (dragStartX === null) return;
    if (Math.abs(dragOffsetX) > 96 && current) {
      handleNotNow(current);
    } else {
      setDragOffsetX(0);
      setDragStartX(null);
    }
  };

  return (
    <SyncDeckSurface
      t={t}
      dir={dir}
      direction={direction}
      item={current}
      index={displayIndex}
      total={safeItems.length}
      busy={busy}
      dragOffsetX={dragOffsetX}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onKeep={handleKeep}
      onNotNow={handleNotNow}
      onBack={onBack}
    />
  );
}
