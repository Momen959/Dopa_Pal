import React, { useMemo, useRef, useState } from 'react';
import { ORB_PALETTES } from '../../themes';
import './DopaPalOrb.css';

/**
 * Shared DopaPal Orb implementing UI/UX Design v1.2 §3:
 * - Single 120-point path displaced by three low harmonics (identical across all 3 materials).
 * - Two independent axes: material (gummy | jelly | putty) x palette (amber | plum | sage | rose).
 * - Nine states: idle | listening | thinking | speaking | working | done | low-energy | error | timer.
 * - Pointer eye-tracking only within the orb itself (up to 0.4 x eye radius).
 */
function buildHarmonicBlobPath(cx, cy, r) {
  const points = 120;
  const cmds = [];
  for (let i = 0; i < points; i += 1) {
    const theta = (i / points) * Math.PI * 2;
    const wobble =
      1 +
      0.018 * Math.sin(3 * theta + 0.4) +
      0.012 * Math.cos(5 * theta - 0.8) +
      0.008 * Math.sin(7 * theta + 1.1);
    const px = cx + Math.cos(theta) * r * wobble;
    const py = cy + Math.sin(theta) * r * wobble;
    cmds.push(`${i === 0 ? 'M' : 'L'} ${px.toFixed(2)} ${py.toFixed(2)}`);
  }
  return `${cmds.join(' ')} Z`;
}

const PLUM = 'var(--color-action)';
const CLAY = 'var(--color-due)';
const SAGE = 'var(--color-bubble-working)';
const BUTTER = 'var(--color-balance-bar)';

export default function DopaPalOrb({
  state = 'idle',
  material = 'gummy',
  paletteId = 'amber',
  size = 150,
  reducedMotion = false,
  timerMinutes = null,
  timerProgress = 0.65,
  className = '',
}) {
  const uid = useRef(`dorb-${Math.random().toString(36).slice(2, 8)}`).current;
  const [eyeOffset, setEyeOffset] = useState({ x: 0, y: 0 });
  const [blink, setBlink] = useState(false);

  const palette = useMemo(
    () => ORB_PALETTES.find(p => p.id === paletteId) || ORB_PALETTES[0],
    [paletteId]
  );

  const viewBox = 200;
  const cx = 100;
  const cy = 100;
  const r = 68;
  const blobPath = useMemo(() => buildHarmonicBlobPath(cx, cy, r), []);

  const eyeRadius = r * 0.085;
  const eyeMaxShift = eyeRadius * 0.4;
  const isTimer = state === 'timer';
  const isLow = state === 'low-energy';
  const isError = state === 'error';
  const isListening = state === 'listening';
  const isThinking = state === 'thinking';
  const isSpeaking = state === 'speaking';
  const isWorking = state === 'working';
  const isDone = state === 'done';

  const outlineColor = isListening ? PLUM : isError ? CLAY : palette.deep;
  // Derived feature ink from palette.deep (FR-THM-09: no fixed dark rim / no fixed white highlight!)
  const featureInk = palette.deep;
  const eyeY = isTimer ? cy - r * 0.46 : isThinking ? cy - 12 : cy - 8;
  const baseEyeShiftX = isThinking ? eyeMaxShift * 1.4 : eyeOffset.x;
  const baseEyeShiftY = isThinking ? -eyeMaxShift * 1.2 : eyeOffset.y;
  const mouthY = isTimer ? cy - r * 0.14 : cy + 18;

  const ringCircumference = 2 * Math.PI * (r + 4);
  const dashOffset = ringCircumference * (1 - Math.max(0, Math.min(1, timerProgress)));

  const handleMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const ny = ((e.clientY - rect.top) / rect.height) * 2 - 1;
    setEyeOffset({
      x: Math.max(-eyeMaxShift, Math.min(eyeMaxShift, nx * eyeMaxShift)),
      y: Math.max(-eyeMaxShift, Math.min(eyeMaxShift, ny * eyeMaxShift)),
    });
  };

  const handleLeave = () => setEyeOffset({ x: 0, y: 0 });
  const handleClick = () => {
    setBlink(true);
    setTimeout(() => setBlink(false), 180);
  };

  return (
    <div
      className={`dorb-wrap dorb-state--${state} dorb-mat--${material} ${reducedMotion ? 'dorb-reduced' : ''} ${className}`}
      style={{ width: size, height: size }}
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
      onClick={handleClick}
      role="img"
      aria-label={`DopaPal orb (${material}, ${palette.name}, ${state})`}
    >
      <svg viewBox={`0 0 ${viewBox} ${viewBox}`} className="dorb-svg">
        <defs>
          {/* Gummy gradient */}
          <linearGradient id={`${uid}-gummy`} x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor={palette.light} />
            <stop offset="48%" stopColor={palette.base} />
            <stop offset="100%" stopColor={palette.deep} />
          </linearGradient>

          {/* Jelly soft inner core */}
          <radialGradient id={`${uid}-jelly`} cx="45%" cy="38%" r="65%">
            <stop offset="0%" stopColor={palette.specular} stopOpacity="0.96" />
            <stop offset="40%" stopColor={palette.light} stopOpacity="0.94" />
            <stop offset="78%" stopColor={palette.base} stopOpacity="0.90" />
            <stop offset="100%" stopColor={palette.deep} stopOpacity="0.95" />
          </radialGradient>

          {/* Putty subtle matte grain */}
          <filter id={`${uid}-grain`} x="-10%" y="-10%" width="120%" height="120%">
            <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" result="noise" />
            <feColorMatrix type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.08 0" in="noise" result="grain" />
            <feBlend mode="multiply" in="SourceGraphic" in2="grain" />
          </filter>

          <filter id={`${uid}-shadow`} x="-25%" y="-25%" width="150%" height="150%">
            <feDropShadow dx="-2" dy="7" stdDeviation="6" floodColor={palette.deep} floodOpacity="0.22" />
          </filter>
        </defs>

        {/* Listening concentric dashed ripples */}
        {isListening && (
          <g className="dorb-ripples">
            <circle cx={cx} cy={cy} r={r + 12} fill="none" stroke={PLUM} strokeWidth="2" strokeDasharray="3 6" className="dorb-ripple-1" />
            <circle cx={cx} cy={cy} r={r + 22} fill="none" stroke={PLUM} strokeWidth="1.6" strokeDasharray="3 7" className="dorb-ripple-2" />
          </g>
        )}

        {/* Thinking dots above body (opacity only, zero travel) */}
        {isThinking && (
          <g className="dorb-thinking">
            <circle cx={cx - 18} cy={cy - r - 14} r="4" fill={palette.deep} className="dorb-dot-1" />
            <circle cx={cx} cy={cy - r - 14} r="4" fill={palette.deep} className="dorb-dot-2" />
            <circle cx={cx + 18} cy={cy - r - 14} r="4" fill={palette.deep} className="dorb-dot-3" />
          </g>
        )}

        {/* Working quiet sage bars beside body */}
        {isWorking && (
          <g className="dorb-working-bars">
            <rect x={cx + r + 8} y={cy - 14} width="4" height="28" rx="2" fill={SAGE} opacity="0.85" />
            <rect x={cx + r + 16} y={cy - 8} width="4" height="22" rx="2" fill={SAGE} opacity="0.6" />
            <rect x={cx + r + 24} y={cy - 2} width="4" height="16" rx="2" fill={SAGE} opacity="0.4" />
          </g>
        )}

        {/* Done sparks (4 butter sparks, played once — hidden when reducedMotion) */}
        {isDone && !reducedMotion && (
          <g className="dorb-sparks" stroke={BUTTER} strokeWidth="3.2" strokeLinecap="round">
            <line x1={cx - 56} y1={cy - 54} x2={cx - 68} y2={cy - 66} />
            <line x1={cx + 56} y1={cy - 54} x2={cx + 68} y2={cy - 66} />
            <line x1={cx - 72} y1={cy + 2} x2={cx - 84} y2={cy + 2} />
            <line x1={cx + 72} y1={cy + 2} x2={cx + 84} y2={cy + 2} />
          </g>
        )}

        {/* Body OR Timer Ring */}
        <g className={`dorb-body ${isLow ? 'dorb-body--low' : ''}`} filter={isTimer ? undefined : `url(#${uid}-shadow)`}>
          {isTimer ? (
            <>
              <circle cx={cx} cy={cy} r={r + 4} fill={palette.specular} stroke={palette.light} strokeWidth={r * 0.22} />
              <circle
                cx={cx}
                cy={cy}
                r={r + 4}
                fill="none"
                stroke={PLUM}
                strokeWidth={r * 0.22}
                strokeLinecap="round"
                strokeDasharray={ringCircumference}
                strokeDashoffset={dashOffset}
                transform={`rotate(-90 ${cx} ${cy})`}
              />
            </>
          ) : (
            <>
              <path
                d={blobPath}
                fill={
                  material === 'jelly'
                    ? `url(#${uid}-jelly)`
                    : material === 'putty'
                      ? palette.base
                      : `url(#${uid}-gummy)`
                }
                stroke={outlineColor}
                strokeWidth={material === 'putty' ? '1.8' : '2.2'}
                filter={material === 'putty' ? `url(#${uid}-grain)` : undefined}
                opacity={isWorking ? 0.9 : 1}
              />
              {/* Tinted specular highlight (never pure white!) */}
              {material === 'gummy' && (
                <ellipse
                  cx={cx - 22}
                  cy={cy - 28}
                  rx="18"
                  ry="9"
                  transform={`rotate(-28 ${cx - 22} ${cy - 28})`}
                  fill={palette.specular}
                  opacity="0.62"
                />
              )}
              {material === 'jelly' && (
                <>
                  <path
                    d={`M ${cx - 34} ${cy - 24} Q ${cx - 10} ${cy - 54} ${cx + 22} ${cy - 32}`}
                    fill="none"
                    stroke={palette.specular}
                    strokeWidth="7"
                    strokeLinecap="round"
                    opacity="0.78"
                  />
                  <circle cx={cx + 24} cy={cy - 22} r="4.5" fill={palette.specular} opacity="0.65" />
                </>
              )}
              {material === 'putty' && (
                <ellipse
                  cx={cx - 14}
                  cy={cy - 22}
                  rx="24"
                  ry="12"
                  fill={palette.light}
                  opacity="0.34"
                />
              )}
            </>
          )}

          {/* Face (carried across every state incl. timer!) */}
          <g className="dorb-face">
            {isDone ? (
              <>
                <path d={`M ${cx - 26} ${eyeY} Q ${cx - 18} ${eyeY - 9} ${cx - 10} ${eyeY}`} fill="none" stroke={featureInk} strokeWidth="2.8" strokeLinecap="round" />
                <path d={`M ${cx + 10} ${eyeY} Q ${cx + 18} ${eyeY - 9} ${cx + 26} ${eyeY}`} fill="none" stroke={featureInk} strokeWidth="2.8" strokeLinecap="round" />
              </>
            ) : isWorking ? (
              <>
                <path d={`M ${cx - 25} ${eyeY} Q ${cx - 18} ${eyeY + 4} ${cx - 11} ${eyeY}`} fill="none" stroke={featureInk} strokeWidth="2.6" strokeLinecap="round" />
                <path d={`M ${cx + 11} ${eyeY} Q ${cx + 18} ${eyeY + 4} ${cx + 25} ${eyeY}`} fill="none" stroke={featureInk} strokeWidth="2.6" strokeLinecap="round" />
              </>
            ) : isError ? (
              <>
                <line x1={cx - 25} y1={eyeY - 9} x2={cx - 11} y2={eyeY - 4} stroke={CLAY} strokeWidth="2.5" strokeLinecap="round" />
                <line x1={cx + 11} y1={eyeY - 4} x2={cx + 25} y2={eyeY - 9} stroke={CLAY} strokeWidth="2.5" strokeLinecap="round" />
                <line x1={cx - 23} y1={eyeY} x2={cx - 13} y2={eyeY} stroke={CLAY} strokeWidth="2.8" strokeLinecap="round" />
                <line x1={cx + 13} y1={eyeY} x2={cx + 23} y2={eyeY} stroke={CLAY} strokeWidth="2.8" strokeLinecap="round" />
              </>
            ) : (
              <>
                {isLow && (
                  <>
                    <line x1={cx - 26} y1={eyeY - 12} x2={cx - 12} y2={eyeY - 8} stroke={featureInk} strokeWidth="2.2" strokeLinecap="round" />
                    <line x1={cx + 12} y1={eyeY - 8} x2={cx + 26} y2={eyeY - 12} stroke={featureInk} strokeWidth="2.2" strokeLinecap="round" />
                  </>
                )}
                {blink ? (
                  <>
                    <line x1={cx - 24} y1={eyeY} x2={cx - 12} y2={eyeY} stroke={featureInk} strokeWidth="2.6" strokeLinecap="round" />
                    <line x1={cx + 12} y1={eyeY} x2={cx + 24} y2={eyeY} stroke={featureInk} strokeWidth="2.6" strokeLinecap="round" />
                  </>
                ) : (
                  <>
                    <g transform={`translate(${baseEyeShiftX} ${baseEyeShiftY})`}>
                      <ellipse cx={cx - 18} cy={eyeY} rx={isListening ? eyeRadius * 1.18 : eyeRadius} ry={isListening ? eyeRadius * 1.25 : eyeRadius * 1.12} fill={featureInk} />
                      <ellipse cx={cx + 18} cy={eyeY} rx={isListening ? eyeRadius * 1.18 : eyeRadius} ry={isListening ? eyeRadius * 1.25 : eyeRadius * 1.12} fill={featureInk} />
                    </g>
                    <circle cx={cx - 18 - eyeRadius * 0.28} cy={eyeY - eyeRadius * 0.32} r={eyeRadius * 0.26} fill={palette.specular} />
                    <circle cx={cx + 18 - eyeRadius * 0.28} cy={eyeY - eyeRadius * 0.32} r={eyeRadius * 0.26} fill={palette.specular} />
                  </>
                )}
              </>
            )}

            {/* Mouth */}
            {isListening ? (
              <ellipse cx={cx} cy={mouthY} rx="6" ry="7" fill="none" stroke={featureInk} strokeWidth="2.4" />
            ) : isSpeaking ? (
              <>
                <ellipse cx={cx} cy={mouthY} rx="8" ry="6" fill={featureInk} className="dorb-speak-mouth" />
                <path d={`M ${cx + 24} ${mouthY - 6} Q ${cx + 30} ${mouthY} ${cx + 24} ${mouthY + 6}`} fill="none" stroke={featureInk} strokeWidth="2" strokeLinecap="round" />
              </>
            ) : isDone ? (
              <path d={`M ${cx - 22} ${mouthY - 4} Q ${cx} ${mouthY + 20} ${cx + 22} ${mouthY - 4}`} fill="none" stroke={featureInk} strokeWidth="2.8" strokeLinecap="round" />
            ) : isError ? (
              <path d={`M ${cx - 12} ${mouthY + 6} Q ${cx} ${mouthY - 3} ${cx + 12} ${mouthY + 6}`} fill="none" stroke={CLAY} strokeWidth="2.4" strokeLinecap="round" />
            ) : isThinking || isLow ? (
              <line x1={cx - 10} y1={mouthY} x2={cx + 10} y2={mouthY} stroke={featureInk} strokeWidth="2.4" strokeLinecap="round" />
            ) : (
              <path d={`M ${cx - 12} ${mouthY - 2} Q ${cx} ${mouthY + 8} ${cx + 12} ${mouthY - 2}`} fill="none" stroke={featureInk} strokeWidth="2.4" strokeLinecap="round" />
            )}
          </g>

          {/* Timer minutes ONLY (no seconds per Table 8) */}
          {isTimer && timerMinutes !== null && (
            <text
              x={cx}
              y={cy + 36}
              textAnchor="middle"
              fill={PLUM}
              style={{ fontFamily: '"C059", "Century Schoolbook", Georgia, serif', fontSize: '30px', fontWeight: 700 }}
            >
              {Math.max(0, Math.round(timerMinutes))}m
            </text>
          )}
        </g>
      </svg>
    </div>
  );
}
