import React from 'react';

const TOTAL_DOTS = 60;

/**
 * Shared Focus Orb round LED-ring dial (8-orb screens 73, 73-states, 75, 76, 77-play).
 * Uses ONLY CSS custom properties from tokens.css (zero raw hex literals).
 *
 * - Draws a soft offset desk halo (optional), dark plum-obsidian chassis,
 *   60 dotted LED beads lit clockwise from 12 o'clock for the active share,
 *   and optional centered tag, Fraunces timer, step title, and meta caption.
 */
export default function OrbLedRingDial({
  size = 216,
  progress = 0.68, // 0..1 lit share of the 60 LED beads
  ringTone = 'plum', // 'plum' | 'muted' | 'overtime' | 'dim' | 'preview'
  tag = '',
  tagTone = 'sage', // 'sage' | 'sand' | 'clay'
  timer = '',
  stepTitle = '',
  meta = '',
  compact = false,
  showHalo = true,
  dimmed = false,
  onClick,
  ariaLabel,
}) {
  const vb = 220;
  const cx = 110;
  const cy = 104;
  const outerR = 92;
  const ringR = 85;
  const innerR = 76;

  const litCount = Math.max(0, Math.min(TOTAL_DOTS, Math.round(progress * TOTAL_DOTS)));

  const litColor =
    ringTone === 'overtime'
      ? 'var(--color-error-fg)'
      : ringTone === 'muted' || ringTone === 'dim'
        ? 'var(--color-rail)'
        : 'var(--color-bubble-rim)';

  const litOpacity =
    ringTone === 'dim' ? 0.42 : ringTone === 'muted' ? 0.56 : 0.96;

  const dots = [];
  for (let i = 0; i < TOTAL_DOTS; i++) {
    const angle = (-Math.PI / 2) + (i / TOTAL_DOTS) * Math.PI * 2;
    const x = cx + Math.cos(angle) * ringR;
    const y = cy + Math.sin(angle) * ringR;
    const isLit = i < litCount;
    dots.push({ x, y, isLit, i });
  }

  const content = (
    <div
      className={`dp-orb-dial${compact ? ' is-compact' : ''}${dimmed ? ' is-dimmed' : ''}`}
      style={{ width: size, height: size }}
    >
      <svg
        viewBox={`0 0 ${vb} ${vb}`}
        width={size}
        height={size}
        className="dp-orb-dial-svg"
        aria-hidden="true"
      >
        {showHalo && (
          <circle
            cx={cx}
            cy={cy + 8}
            r={outerR + 8}
            fill="var(--color-soft-bg)"
          />
        )}
        {/* Outer dark plum bezel */}
        <circle
          cx={cx}
          cy={cy}
          r={outerR}
          fill="var(--color-balance-well)"
          stroke="var(--color-ink)"
          strokeWidth="1.5"
        />
        {/* Subtle unlit LED track */}
        <circle
          cx={cx}
          cy={cy}
          r={ringR}
          fill="none"
          stroke="var(--color-ink)"
          strokeOpacity="0.48"
          strokeWidth="6.5"
        />
        {/* Inner OLED glass face */}
        <circle
          cx={cx}
          cy={cy}
          r={innerR}
          fill="var(--hw-screen-top)"
          stroke="var(--color-ink)"
          strokeOpacity="0.55"
          strokeWidth="1.5"
        />
        {/* 60-dot LED ring (or smooth arc for brightness preview) */}
        {ringTone === 'preview' ? (
          <circle
            cx={cx}
            cy={cy}
            r={ringR}
            fill="none"
            stroke="var(--color-bubble-rim)"
            strokeWidth="7"
            strokeLinecap="round"
            strokeDasharray={`${(2 * Math.PI * ringR * Math.max(0.05, progress)).toFixed(1)} ${(2 * Math.PI * ringR).toFixed(1)}`}
            transform={`rotate(-90 ${cx} ${cy})`}
          />
        ) : (
          dots.map((d) =>
            d.isLit ? (
              <circle
                key={d.i}
                cx={d.x.toFixed(2)}
                cy={d.y.toFixed(2)}
                r={compact ? '4.4' : '4.3'}
                fill={litColor}
                opacity={litOpacity}
              />
            ) : null
          )
        )}
      </svg>

      {/* Crisp HTML text overlay inside the round glass */}
      {(tag || timer || stepTitle || meta) && (
        <div className="dp-orb-dial-overlay">
          {tag && (
            <span className={`dp-orb-dial-tag dp-orb-dial-tag--${tagTone}`}>
              {tag}
            </span>
          )}
          {timer && <span className="dp-orb-dial-timer">{timer}</span>}
          {stepTitle && (
            <span className="dp-orb-dial-step" dir="auto">
              {stepTitle}
            </span>
          )}
          {meta && (
            <span className="dp-orb-dial-meta" dir="auto">
              {meta}
            </span>
          )}
        </div>
      )}
    </div>
  );

  if (onClick) {
    return (
      <button
        type="button"
        className="dp-orb-dial-btn"
        onClick={onClick}
        aria-label={ariaLabel || stepTitle || tag}
      >
        {content}
      </button>
    );
  }

  return content;
}
