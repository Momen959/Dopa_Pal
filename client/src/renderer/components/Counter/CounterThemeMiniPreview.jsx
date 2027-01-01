import React from 'react';

/**
 * Miniature Today-surface preview drawn inside 9-counter theme cards
 * (79, 81, 81-states, 82, 83, 84).
 *
 * Uses strictly tokens.css custom properties (ZERO raw hex literals).
 */
export default function CounterThemeMiniPreview({
  variant = 'toy', // 'toy' | 'poster' | 'ocean' | 'sunset' | 'warm-paper' | 'cyber' | 'diorama' | 'handmade' | 'midnight-gold'
  dayLabel = 'Tuesday',
  taskLabel = 'Submit the ERD',
  compact = false,
}) {
  return (
    <div
      className={`dp-cnt-mini dp-cnt-mini--${variant}${compact ? ' is-compact' : ''}`}
      aria-hidden="true"
    >
      <div className="dp-cnt-mini-rail">
        <span className="dp-cnt-mini-dash" />
        <span className="dp-cnt-mini-dash" />
        <span className="dp-cnt-mini-dash" />
        <span className="dp-cnt-mini-dash" />
      </div>
      <div className="dp-cnt-mini-canvas">
        <div className="dp-cnt-mini-day">{dayLabel}</div>
        <div className="dp-cnt-mini-bar dp-cnt-mini-bar--primary">
          <span>{taskLabel}</span>
        </div>
        <div className="dp-cnt-mini-bar dp-cnt-mini-bar--ghost" />
        <div className="dp-cnt-mini-bar dp-cnt-mini-bar--ghost" />
      </div>
    </div>
  );
}
