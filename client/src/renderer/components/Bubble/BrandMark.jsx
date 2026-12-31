import React from 'react';

/**
 * Reusable DopaPal rail/brand mark (Flow 8 Phase 2, §1, §2A #3 & Defect #2, §3).
 *
 * Source of truth: 4-today/37-today-b.svg lines 5-10.
 * - 20-unit body geometry centered at (40, 36) in viewBox "29.5 25.2 21 21".
 * - Body: var(--color-mark-body) (#7B3FE4)
 * - Contact shadow: var(--color-mark-shadow) (#2E144B) at 0.30 opacity
 * - Specular: var(--color-mark-specular) (#FFFFFF) at 0.45 opacity
 * - Face: var(--color-mark-face) (#2E2140), eye strokes 1.00, mouth 0.95 (scaled body units)
 * - Renders cleanly at 14, 20, and 32 without the face collapsing.
 */
const MARK_BODY_PATH =
  'M50.24 36.00 L50.14 37.33 L49.80 38.62 L49.26 39.84 L48.61 40.97 L47.86 42.03 ' +
  'L47.03 43.03 L46.09 43.93 L45.00 44.67 L43.81 45.19 L42.55 45.52 L41.28 45.69 ' +
  'L40.00 45.77 L38.71 45.78 L37.41 45.67 L36.11 45.39 L34.88 44.88 L33.75 44.14 ' +
  'L32.77 43.23 L31.94 42.18 L31.27 41.04 L30.77 39.82 L30.44 38.56 L30.27 37.28 ' +
  'L30.24 36.00 L30.31 34.72 L30.48 33.45 L30.79 32.18 L31.29 30.97 L32.00 29.86 ' +
  'L32.89 28.89 L33.91 28.07 L35.00 27.35 L36.15 26.72 L37.37 26.20 L38.66 25.86 ' +
  'L40.00 25.77 L41.32 25.95 L42.58 26.35 L43.77 26.91 L44.88 27.56 L45.93 28.28 ' +
  'L46.91 29.09 L47.81 30.01 L48.59 31.04 L49.25 32.17 L49.76 33.39 L50.10 34.67 ' +
  'L50.24 36.00 Z';

export default function BrandMark({
  size = 14,
  className = '',
  label = undefined,
}) {
  const px = Number(size) || 14;
  return (
    <svg
      className={className ? `dp-brand-mark ${className}` : 'dp-brand-mark'}
      width={px}
      height={px}
      viewBox="29.5 25.2 21 21"
      style={{ width: `${px}px`, height: `${px}px`, overflow: 'visible', flexShrink: 0, display: 'block' }}
      shapeRendering="geometricPrecision"
      role={label ? 'img' : undefined}
      aria-label={label || undefined}
      aria-hidden={label ? undefined : 'true'}
      focusable="false"
      data-mark-size={px}
    >
      <circle
        cx="40.00"
        cy="45.60"
        r="7.20"
        fill="var(--color-mark-shadow)"
        opacity="0.30"
      />
      <path d={MARK_BODY_PATH} fill="var(--color-mark-body)" />
      <ellipse
        cx="36.60"
        cy="31.80"
        rx="2.80"
        ry="1.70"
        fill="var(--color-mark-specular)"
        opacity="0.45"
        transform="rotate(-24 36.60 31.80)"
      />
      <g>
        <path
          d="M35.40 36.30 Q36.70 34.85 38.00 36.30"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="1.00"
          strokeLinecap="round"
        />
        <path
          d="M42.00 36.30 Q43.30 34.85 44.60 36.30"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="1.00"
          strokeLinecap="round"
        />
        <path
          d="M37.55 38.60 Q40.00 40.65 42.45 38.60"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="0.95"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}
