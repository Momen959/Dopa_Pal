import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  BUBBLE_BODY_WIDTH,
  BUBBLE_CENTER,
  BUBBLE_MOTION_CONFIG,
  BUBBLE_STATE_SILHOUETTES,
  computeSilhouetteVertices,
  easeOutQuinticSoft,
  interpolateVertices,
  normalizeBubbleState,
  sampleAmbientFrame,
  verticesToPath,
} from './bubbleMotionConfig';
import './DopaPalBubble.css';

const TIMER_CIRCUMFERENCE = 2 * Math.PI * 53;

/**
 * Live reduced-motion hook bound to BOTH:
 *   1. Real OS/browser media query `(prefers-reduced-motion: reduce)`
 *   2. App setting attribute `html[data-reduced-motion="1"]`
 *   3. Optional explicit `propReducedMotion` prop
 */
export function useReducedMotion(propReducedMotion = false) {
  const [mediaReduced, setMediaReduced] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  const [attrReduced, setAttrReduced] = useState(() => {
    if (typeof document === 'undefined') return false;
    return document.documentElement.getAttribute('data-reduced-motion') === '1';
  });

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (e) => setMediaReduced(Boolean(e.matches));
    setMediaReduced(mq.matches);
    if (mq.addEventListener) {
      mq.addEventListener('change', onChange);
      return () => mq.removeEventListener('change', onChange);
    }
    mq.addListener(onChange);
    return () => mq.removeListener(onChange);
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return undefined;
    const root = document.documentElement;
    const sync = () => setAttrReduced(root.getAttribute('data-reduced-motion') === '1');
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(root, { attributes: true, attributeFilter: ['data-reduced-motion'] });
    return () => obs.disconnect();
  }, []);

  return Boolean(propReducedMotion || mediaReduced || attrReduced);
}

function getPaletteTokens(paletteId) {
  if (paletteId === 'amber' || paletteId === 'sage' || paletteId === 'rose') {
    return {
      top: `var(--orb-pal-${paletteId}-light)`,
      mid: `var(--orb-pal-${paletteId}-base)`,
      bot: `var(--orb-pal-${paletteId}-deep)`,
      glow: `var(--orb-pal-${paletteId}-specular)`,
      rimLight: `var(--orb-pal-${paletteId}-light)`,
      innerShadow: `var(--orb-pal-${paletteId}-deep)`,
      shadow: `var(--orb-pal-${paletteId}-deep)`,
    };
  }
  return {
    top: 'var(--color-bubble-top)',
    mid: 'var(--color-bubble-mid)',
    bot: 'var(--color-bubble-bot)',
    glow: 'var(--color-bubble-glow)',
    rimLight: 'var(--color-bubble-rim)',
    innerShadow: 'var(--color-bubble-inner-shadow)',
    shadow: 'var(--color-bubble-shadow)',
  };
}

function BubbleFaceLayer({
  state,
  ambient,
  opacity,
  carryDy = 0,
  carryScale = 1,
  timerMinutes = 24,
  timerProgress = 0.75,
  timerLabel = null,
}) {
  if (opacity <= 0.004) return null;
  const { x: cx, y: cy } = BUBBLE_CENTER;
  const faceTransform =
    carryDy !== 0 || carryScale !== 1
      ? `translate(${cx} ${cy}) translate(0 ${carryDy.toFixed(2)}) scale(${carryScale.toFixed(4)}) translate(${-cx} ${-cy})`
      : undefined;

  const progress = Math.max(0, Math.min(1, Number(timerProgress ?? 0.75)));
  const dashFilled = progress * TIMER_CIRCUMFERENCE;
  const dashGap = Math.max(0, TIMER_CIRCUMFERENCE - dashFilled);
  const formattedTimer =
    timerLabel != null
      ? timerLabel
      : `${Math.max(0, Math.round(Number(timerMinutes ?? 24)))} min`;

  return (
    <g
      data-face-state={state}
      opacity={opacity.toFixed(3)}
      transform={faceTransform}
    >
      {state === 'idle' && (
        <>
          <path d="M981.5 467.8 Q986.8 462.1 992.1 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M1007.9 467.8 Q1013.2 462.1 1018.5 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M988.00 480.60 Q1000.00 492.60 1012.00 480.60" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.30" strokeLinecap="round" data-name="mouth" />
        </>
      )}

      {state === 'listening' && (
        <>
          <circle cx="986.5" cy="466.00" r="5.40" fill="var(--color-bubble-face)" data-name="eye open" />
          <circle cx="986.5" cy="466.00" r="2.10" fill="var(--color-bubble-pupil)" data-name="pupil" />
          <circle cx="1013.5" cy="466.00" r="5.40" fill="var(--color-bubble-face)" data-name="eye open" />
          <circle cx="1013.5" cy="466.00" r="2.10" fill="var(--color-bubble-pupil)" data-name="pupil" />
          <ellipse cx="1000.00" cy="481.00" rx="4.20" ry="3.20" fill="var(--color-bubble-face)" data-name="mouth small" />
          <circle
            cx="1000.00"
            cy="470.00"
            r={(52.0 + ambient.haloRadiusDelta).toFixed(2)}
            fill="none"
            stroke="var(--color-bubble-face)"
            strokeWidth="1.60"
            opacity={ambient.haloOpacity.toFixed(3)}
            data-name="listening halo"
          />
        </>
      )}

      {state === 'thinking' && (
        <>
          <path d="M981.5 459.8 Q986.8 454.1 992.1 459.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M1007.9 459.8 Q1013.2 454.1 1018.5 459.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <circle cx="987" cy={(441.0 + ambient.dotLifts[0]).toFixed(2)} r="2.60" fill="var(--color-bubble-face)" opacity={ambient.dotOpacities[0].toFixed(3)} data-name="think dot 0" />
          <circle cx="1000" cy={(437.0 + ambient.dotLifts[1]).toFixed(2)} r="2.60" fill="var(--color-bubble-face)" opacity={ambient.dotOpacities[1].toFixed(3)} data-name="think dot 1" />
          <circle cx="1013" cy={(441.0 + ambient.dotLifts[2]).toFixed(2)} r="2.60" fill="var(--color-bubble-face)" opacity={ambient.dotOpacities[2].toFixed(3)} data-name="think dot 2" />
        </>
      )}

      {state === 'speaking' && (
        <>
          {[985.0, 992.5, 1000.0, 1007.5, 1015.0].map((bx, i) => {
            const h = ambient.voiceBarHeights[i];
            const y = 482.0 - h / 2;
            return (
              <rect
                key={bx}
                x={bx.toFixed(2)}
                y={y.toFixed(2)}
                width="4.00"
                height={h.toFixed(2)}
                rx="2"
                fill="var(--color-bubble-face)"
                data-name={`voice bar ${i}`}
              />
            );
          })}
        </>
      )}

      {state === 'working' && (
        <>
          <line x1="980.50" y1="462.00" x2="992.50" y2="462.00" stroke="var(--color-bubble-face)" strokeWidth="2.40" strokeLinecap="round" data-name="lid" />
          <path d="M981.00 464.40 Q986.50 469.60 992.00 464.40" fill="none" stroke="var(--color-bubble-face)" strokeWidth="2.20" strokeLinecap="round" data-name="eye half" />
          <line x1="1007.50" y1="462.00" x2="1019.50" y2="462.00" stroke="var(--color-bubble-face)" strokeWidth="2.40" strokeLinecap="round" data-name="lid" />
          <path d="M1008.00 464.40 Q1013.50 469.60 1019.00 464.40" fill="none" stroke="var(--color-bubble-face)" strokeWidth="2.20" strokeLinecap="round" data-name="eye half" />
          <rect
            x={(1000 - ambient.workBarWidths[0] / 2).toFixed(2)}
            y="478.00"
            width={ambient.workBarWidths[0].toFixed(2)}
            height="3.20"
            rx="1.6"
            fill="var(--color-bubble-working)"
            opacity={ambient.workBarOpacities[0].toFixed(3)}
            data-name="work bar 0"
          />
          <rect
            x={(1000 - ambient.workBarWidths[1] / 2).toFixed(2)}
            y="486.00"
            width={ambient.workBarWidths[1].toFixed(2)}
            height="3.20"
            rx="1.6"
            fill="var(--color-bubble-working)"
            opacity={ambient.workBarOpacities[1].toFixed(3)}
            data-name="work bar 1"
          />
        </>
      )}

      {state === 'done' && (
        <>
          <path d="M981.5 467.8 Q986.8 460.1 992.1 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M1007.9 467.8 Q1013.2 460.1 1018.5 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M990.3 475.0 Q1000.0 489.5 1009.7 475.0" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.30" strokeLinecap="round" data-name="mouth" />
          <g
            transform={
              ambient.sparkScale !== 1
                ? `translate(${cx} ${cy}) scale(${ambient.sparkScale.toFixed(4)}) translate(${-cx} ${-cy})`
                : undefined
            }
          >
            <g transform="translate(952.51 442.44) rotate(-58)">
              <rect x="-2.20" y="-7.00" width="4.40" height="14.00" rx="2.20" fill="var(--color-bubble-spark)" data-name="spark 0" />
            </g>
            <g transform="translate(977.22 422.50) rotate(-24)">
              <rect x="-2.20" y="-7.00" width="4.40" height="14.00" rx="2.20" fill="var(--color-bubble-spark)" data-name="spark 1" />
            </g>
            <g transform="translate(1022.78 422.50) rotate(24)">
              <rect x="-2.20" y="-7.00" width="4.40" height="14.00" rx="2.20" fill="var(--color-bubble-spark)" data-name="spark 2" />
            </g>
            <g transform="translate(1047.49 442.44) rotate(58)">
              <rect x="-2.20" y="-7.00" width="4.40" height="14.00" rx="2.20" fill="var(--color-bubble-spark)" data-name="spark 3" />
            </g>
          </g>
        </>
      )}

      {state === 'low-energy' && (
        <>
          <line x1="979.50" y1="455.0" x2="992.50" y2="459.5" stroke="var(--color-bubble-face)" strokeWidth="2.30" strokeLinecap="round" data-name="brow" />
          <path d="M981.00 470.60 Q986.50 474.60 992.00 470.60" fill="none" stroke="var(--color-bubble-face)" strokeWidth="2.20" strokeLinecap="round" data-name="eye low" />
          <line x1="1006.50" y1="455.0" x2="1019.50" y2="459.5" stroke="var(--color-bubble-face)" strokeWidth="2.30" strokeLinecap="round" data-name="brow" />
          <path d="M1008.00 470.60 Q1013.50 474.60 1019.00 470.60" fill="none" stroke="var(--color-bubble-face)" strokeWidth="2.20" strokeLinecap="round" data-name="eye low" />
          <line x1="994.00" y1="483.00" x2="1006.00" y2="483.00" stroke="var(--color-bubble-face)" strokeWidth="2.40" strokeLinecap="round" data-name="flat mouth" />
        </>
      )}

      {state === 'error' && (
        <>
          <line x1="993.00" y1="458.60" x2="981.00" y2="463.40" stroke="var(--color-bubble-error)" strokeWidth="2.30" strokeLinecap="round" data-name="brow" />
          <circle cx="986.5" cy="468.60" r="4.40" fill="var(--color-bubble-error)" data-name="clay eye" />
          <line x1="1007.00" y1="458.60" x2="1019.00" y2="463.40" stroke="var(--color-bubble-error)" strokeWidth="2.30" strokeLinecap="round" data-name="brow" />
          <circle cx="1013.5" cy="468.60" r="4.40" fill="var(--color-bubble-error)" data-name="clay eye" />
          <path d="M990.3 486.0 Q1000.0 475.0 1009.7 486.0" fill="none" stroke="var(--color-bubble-error)" strokeWidth="2.80" strokeLinecap="round" data-name="frown" />
        </>
      )}

      {state === 'timer' && (
        <>
          <path d="M981.5 467.8 Q986.8 462.1 992.1 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M1007.9 467.8 Q1013.2 462.1 1018.5 467.8" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.60" strokeLinecap="round" data-name="eye arc" />
          <path d="M988.00 480.60 Q1000.00 492.60 1012.00 480.60" fill="none" stroke="var(--color-bubble-face)" strokeWidth="4.30" strokeLinecap="round" data-name="mouth" />
          <circle
            cx="1000.00"
            cy="470.00"
            r="53.00"
            fill="none"
            stroke="var(--color-bubble-spark)"
            strokeWidth="4.00"
            strokeDasharray={`${dashFilled.toFixed(1)} ${dashGap.toFixed(1)}`}
            opacity={ambient.ringOpacity.toFixed(3)}
            data-name="timer ring"
          />
          <text
            x="1000.00"
            y="496.00"
            fontFamily="var(--font-sans)"
            fontSize="14"
            fontWeight="600"
            fill="var(--color-bubble-face)"
            textAnchor="middle"
            data-name="timer minutes"
          >
            {formattedTimer}
          </text>
        </>
      )}
    </g>
  );
}

/**
 * Unified 9-state DopaPal Bubble component (Flow 8 Phase 2, §2A #2/#4 & §3).
 *
 * Built directly from 2-bubble/12-bubble-states-b.svg:
 * - Single component taking `state`: idle | listening | thinking | speaking |
 *   working | done | low-energy | error | timer.
 * - Continuously morphs the 64-vertex organic body path, inner shadow, inner glow,
 *   specular highlights, rim light, contact shadow, and face between states (never cuts).
 * - Animates smoothly while idle and in active states using centralized Option B timings.
 * - Holds completely still when reduced motion is active via OS media query OR
 *   app setting (`html[data-reduced-motion="1"]`) OR `reducedMotion` prop.
 */
export default function DopaPalBubble({
  state: rawState = 'idle',
  size = 107,
  reducedMotion: propReducedMotion = false,
  material = 'jelly',
  paletteId = 'plum',
  timerMinutes = 24,
  timerProgress = 0.75,
  timerLabel = null,
  className = '',
  ariaLabel = undefined,
  onClick = undefined,
}) {
  const targetState = normalizeBubbleState(rawState);
  const isReduced = useReducedMotion(propReducedMotion);
  const uid = useId().replace(/:/g, '');
  const palette = useMemo(() => getPaletteTokens(paletteId), [paletteId]);

  // Mutable animation state persisted across state changes so morphs ALWAYS start
  // from the live in-flight silhouette & layer coordinates (zero discontinuity).
  const initialSil = BUBBLE_STATE_SILHOUETTES[targetState];
  const animRef = useRef({
    currentState: targetState,
    prevState: null,
    morphStartTs: 0,
    stateEnteredTs: 0,
    morphing: false,
    fromSil: { ...initialSil, offsetX: 0 },
    fromVerts: computeSilhouetteVertices(initialSil.scaleX, initialSil.scaleY, 0, initialSil.offsetY),
    liveVerts: computeSilhouetteVertices(initialSil.scaleX, initialSil.scaleY, 0, initialSil.offsetY),
    liveSil: { ...initialSil, offsetX: 0 },
  });

  const [frame, setFrame] = useState(() => ({
    bodyPath: verticesToPath(animRef.current.liveVerts),
    scaleX: initialSil.scaleX,
    scaleY: initialSil.scaleY,
    offsetX: 0,
    offsetY: initialSil.offsetY,
    tiltDeg: 0,
    shadowScaleX: initialSil.shadowScaleX,
    shadowOpacity: initialSil.shadowOpacity,
    prevState: null,
    prevOpacity: 0,
    prevCarryDy: 0,
    prevCarryScale: 1,
    nextState: targetState,
    nextOpacity: 1,
    nextCarryDy: 0,
    nextCarryScale: 1,
    ambient: sampleAmbientFrame(targetState, 0, true),
    morphProgress: 1,
  }));

  // Trigger continuous morph whenever targetState changes
  useEffect(() => {
    const a = animRef.current;
    if (a.currentState === targetState) return;
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (isReduced) {
      const sil = BUBBLE_STATE_SILHOUETTES[targetState];
      const verts = computeSilhouetteVertices(sil.scaleX, sil.scaleY, 0, sil.offsetY);
      a.currentState = targetState;
      a.prevState = null;
      a.morphing = false;
      a.fromSil = { ...sil, offsetX: 0 };
      a.liveSil = { ...sil, offsetX: 0 };
      a.fromVerts = verts;
      a.liveVerts = verts;
      a.stateEnteredTs = now;
      setFrame({
        bodyPath: verticesToPath(verts),
        scaleX: sil.scaleX,
        scaleY: sil.scaleY,
        offsetX: 0,
        offsetY: sil.offsetY,
        tiltDeg: 0,
        shadowScaleX: sil.shadowScaleX,
        shadowOpacity: sil.shadowOpacity,
        prevState: null,
        prevOpacity: 0,
        prevCarryDy: 0,
        prevCarryScale: 1,
        nextState: targetState,
        nextOpacity: 1,
        nextCarryDy: 0,
        nextCarryScale: 1,
        ambient: sampleAmbientFrame(targetState, 0, true),
        morphProgress: 1,
      });
      return;
    }

    a.prevState = a.currentState;
    a.currentState = targetState;
    a.fromSil = { ...a.liveSil };
    a.fromVerts = a.liveVerts;
    a.morphStartTs = now;
    a.stateEnteredTs = now;
    a.morphing = true;
  }, [targetState, isReduced]);

  // Master rAF loop: drives continuous state morph + Option B ambient motion; completely stopped under reduced motion
  useEffect(() => {
    const a = animRef.current;
    if (isReduced) {
      const sil = BUBBLE_STATE_SILHOUETTES[targetState];
      const verts = computeSilhouetteVertices(sil.scaleX, sil.scaleY, 0, sil.offsetY);
      a.prevState = null;
      a.morphing = false;
      a.liveSil = { ...sil, offsetX: 0 };
      a.liveVerts = verts;
      setFrame({
        bodyPath: verticesToPath(verts),
        scaleX: sil.scaleX,
        scaleY: sil.scaleY,
        offsetX: 0,
        offsetY: sil.offsetY,
        tiltDeg: 0,
        shadowScaleX: sil.shadowScaleX,
        shadowOpacity: sil.shadowOpacity,
        prevState: null,
        prevOpacity: 0,
        prevCarryDy: 0,
        prevCarryScale: 1,
        nextState: targetState,
        nextOpacity: 1,
        nextCarryDy: 0,
        nextCarryScale: 1,
        ambient: sampleAmbientFrame(targetState, 0, true),
        morphProgress: 1,
      });
      return undefined;
    }

    let rafId = 0;
    const startTs = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (!a.stateEnteredTs) a.stateEnteredTs = startTs;

    const tick = (now) => {
      const tr = BUBBLE_MOTION_CONFIG.transition;
      const toBase = BUBBLE_STATE_SILHOUETTES[a.currentState];
      const elapsedInState = Math.max(0, now - a.stateEnteredTs);
      const ambient = sampleAmbientFrame(a.currentState, elapsedInState, false);

      const targetScaleX = toBase.scaleX + ambient.dScaleX;
      const targetScaleY = toBase.scaleY + ambient.dScaleY;
      const targetOffsetX = ambient.dOffsetX;
      const targetOffsetY = toBase.offsetY + ambient.dOffsetY;
      const targetShadowScaleX = toBase.shadowScaleX + ambient.shadowRxDelta / 21.0;
      const targetShadowOpacity = toBase.shadowOpacity;

      let scaleX = targetScaleX;
      let scaleY = targetScaleY;
      let offsetX = targetOffsetX;
      let offsetY = targetOffsetY;
      let shadowScaleX = targetShadowScaleX;
      let shadowOpacity = targetShadowOpacity;
      let verts = computeSilhouetteVertices(targetScaleX, targetScaleY, targetOffsetX, targetOffsetY);
      let prevOpacity = 0;
      let prevCarryDy = 0;
      let prevCarryScale = 1;
      let nextOpacity = 1;
      let nextCarryDy = 0;
      let nextCarryScale = 1;
      let morphProgress = 1;

      if (a.morphing && a.prevState) {
        const rawP = Math.min(1, Math.max(0, (now - a.morphStartTs) / tr.morphDurationMs));
        morphProgress = rawP;
        const eased = easeOutQuinticSoft(rawP);
        // Subtle elastic jelly settle across the morph curve
        const jelly = Math.sin(rawP * Math.PI) * tr.jellyBounceAmp * (1 - rawP * 0.5);

        scaleX = a.fromSil.scaleX + (targetScaleX - a.fromSil.scaleX) * eased - jelly * 0.6;
        scaleY = a.fromSil.scaleY + (targetScaleY - a.fromSil.scaleY) * eased + jelly;
        offsetX = a.fromSil.offsetX + (targetOffsetX - a.fromSil.offsetX) * eased;
        offsetY = a.fromSil.offsetY + (targetOffsetY - a.fromSil.offsetY) * eased;
        shadowScaleX = a.fromSil.shadowScaleX + (targetShadowScaleX - a.fromSil.shadowScaleX) * eased;
        shadowOpacity = a.fromSil.shadowOpacity + (targetShadowOpacity - a.fromSil.shadowOpacity) * eased;

        const targetVerts = computeSilhouetteVertices(targetScaleX - jelly * 0.6, targetScaleY + jelly, targetOffsetX, targetOffsetY);
        verts = interpolateVertices(a.fromVerts, targetVerts, eased);

        const outP = Math.min(1, rawP / tr.faceOutEnd);
        const inP = Math.min(1, Math.max(0, (rawP - tr.faceInStart) / (1 - tr.faceInStart)));
        prevOpacity = 1 - easeOutQuinticSoft(outP);
        prevCarryDy = -easeOutQuinticSoft(outP) * tr.faceCarryDy;
        prevCarryScale = 1 - easeOutQuinticSoft(outP) * tr.faceScaleDip;
        nextOpacity = easeOutQuinticSoft(inP);
        nextCarryDy = (1 - easeOutQuinticSoft(inP)) * tr.faceCarryDy;
        nextCarryScale = 1 - (1 - easeOutQuinticSoft(inP)) * tr.faceScaleDip;

        if (rawP >= 1) {
          a.morphing = false;
          a.prevState = null;
        }
      }

      a.liveVerts = verts;
      a.liveSil = { scaleX, scaleY, offsetX, offsetY, shadowScaleX, shadowOpacity };

      setFrame({
        bodyPath: verticesToPath(verts),
        scaleX,
        scaleY,
        offsetX,
        offsetY,
        tiltDeg: ambient.tiltDeg,
        shadowScaleX,
        shadowOpacity,
        prevState: a.morphing ? a.prevState : null,
        prevOpacity,
        prevCarryDy,
        prevCarryScale,
        nextState: a.currentState,
        nextOpacity,
        nextCarryDy,
        nextCarryScale,
        ambient,
        morphProgress,
      });

      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [isReduced, targetState]);

  const px = Number(size) || 107;
  const { x: cx, y: cy } = BUBBLE_CENTER;
  const layerTransform = `translate(${cx} ${cy}) translate(${frame.offsetX.toFixed(2)} ${frame.offsetY.toFixed(2)}) rotate(${frame.tiltDeg.toFixed(2)}) scale(${frame.scaleX.toFixed(4)} ${frame.scaleY.toFixed(4)}) translate(${-cx} ${-cy})`;
  const isPutty = material === 'putty';
  const isGummy = material === 'gummy';
  const specularOpacity = isPutty ? 0.22 : isGummy ? 0.62 : 0.55;
  const glowOpacity = isPutty ? 0.18 : 1;

  // Tight viewBox around the 90.64-unit organic body so `size={107}` renders at 107px body width
  // and `size={14}` scales every body-unit stroke proportionally without clipping halo/sparks/timer ring.
  const vbLeft = cx - BUBBLE_BODY_WIDTH / 2;
  const vbTop = cy - BUBBLE_BODY_WIDTH / 2;

  return (
    <span
      className={`dp-bubble-wrap${isReduced ? ' is-reduced-motion' : ''}${className ? ` ${className}` : ''}`}
      style={{ width: `${px}px`, height: `${px}px` }}
      onClick={onClick}
      data-bubble-state={targetState}
      data-bubble-size={px}
      data-reduced-motion={isReduced ? '1' : '0'}
      data-morph-progress={frame.morphProgress.toFixed(3)}
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel || undefined}
    >
      <svg
        className="dp-bubble-svg"
        width={px}
        height={px}
        viewBox={`${vbLeft.toFixed(2)} ${vbTop.toFixed(2)} ${BUBBLE_BODY_WIDTH.toFixed(2)} ${BUBBLE_BODY_WIDTH.toFixed(2)}`}
        shapeRendering="geometricPrecision"
        aria-hidden={ariaLabel ? undefined : 'true'}
        focusable="false"
      >
        <defs>
          <linearGradient
            id={`${uid}-gb`}
            x1="0"
            y1={(cy + (420 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
            x2="0"
            y2={(cy + (518 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor={palette.top} />
            <stop offset="0.42" stopColor={palette.mid} />
            <stop offset="1" stopColor={palette.bot} />
          </linearGradient>
          <radialGradient id={`${uid}-gs`} cx="0.5" cy="0.5" r="0.5">
            <stop offset="0" stopColor="var(--color-bubble-specular)" stopOpacity="0.90" />
            <stop offset="0.5" stopColor="var(--color-bubble-specular)" stopOpacity="0.38" />
            <stop offset="1" stopColor="var(--color-bubble-specular)" stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${uid}-gg`} cx="0.5" cy="0.5" r="0.5">
            <stop offset="0" stopColor={palette.glow} stopOpacity="0.34" />
            <stop offset="1" stopColor={palette.glow} stopOpacity="0" />
          </radialGradient>
          <linearGradient
            id={`${uid}-gi`}
            x1="0"
            y1={(cy + (466 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
            x2="0"
            y2={(cy + (514 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor={palette.innerShadow} stopOpacity="0" />
            <stop offset="1" stopColor={palette.innerShadow} stopOpacity="0.55" />
          </linearGradient>
        </defs>

        {/* 1. Grounded contact shadows anchored cleanly to the morphed silhouette (2-bubble/12-bubble-states-b.svg) */}
        <ellipse
          cx={(cx + frame.offsetX).toFixed(2)}
          cy={(cy + (511.0 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
          rx={(21.0 * frame.shadowScaleX).toFixed(2)}
          ry={(4.60 * frame.scaleY).toFixed(2)}
          fill={palette.shadow}
          opacity={(0.26 * frame.shadowOpacity).toFixed(3)}
          data-name="contact shadow"
        />
        <ellipse
          cx={(cx + frame.offsetX).toFixed(2)}
          cy={(cy + (509.5 - cy) * frame.scaleY + frame.offsetY).toFixed(2)}
          rx={(13.0 * frame.shadowScaleX).toFixed(2)}
          ry={(3.10 * frame.scaleY).toFixed(2)}
          fill={palette.shadow}
          opacity={(0.34 * frame.shadowOpacity).toFixed(3)}
          data-name="contact shadow core"
        />

        {/* 2. Continuously morphed 64-vertex jelly body -> inner glow -> inner shadow band */}
        <g
          transform={
            frame.tiltDeg !== 0
              ? `translate(${cx} ${cy}) rotate(${frame.tiltDeg.toFixed(2)}) translate(${-cx} ${-cy})`
              : undefined
          }
        >
          <path d={frame.bodyPath} fill={`url(#${uid}-gb)`} data-name="jelly body" />
        </g>

        <g transform={layerTransform}>
          <ellipse
            cx="1000.00"
            cy="487.00"
            rx="24.00"
            ry="16.00"
            fill={`url(#${uid}-gg)`}
            opacity={glowOpacity}
            data-name="inner glow"
          />
        </g>

        <g
          transform={
            frame.tiltDeg !== 0
              ? `translate(${cx} ${cy}) rotate(${frame.tiltDeg.toFixed(2)}) translate(${-cx} ${-cy})`
              : undefined
          }
        >
          <path d={frame.bodyPath} fill={`url(#${uid}-gi)`} data-name="inner shadow" />
        </g>

        {/* 3. Specular, rim light, depth overlays, rim, and cross-morphed face carried on the body */}
        <g transform={layerTransform}>
          <ellipse
            cx="984.00"
            cy="452.00"
            rx="17.00"
            ry="9.50"
            fill={`url(#${uid}-gs)`}
            opacity={isPutty ? 0.35 : 1}
            transform="rotate(-24.0 984.0 452.0)"
            data-name="specular"
          />
          <ellipse
            cx="1013.00"
            cy="463.00"
            rx="4.20"
            ry="2.50"
            fill={`url(#${uid}-gs)`}
            opacity={isPutty ? 0.3 : 1}
            data-name="sparkle"
          />
          <path
            d="M962.50 449.50 A44 44 0 0 1 1028.00 452.50"
            fill="none"
            stroke={palette.rimLight}
            strokeWidth="1.70"
            opacity="0.55"
            strokeLinecap="round"
            data-name="rim light"
          />
          <ellipse
            cx="995.60"
            cy="477.04"
            rx="29.00"
            ry="19.23"
            fill={palette.rimLight}
            opacity={(0.50 * glowOpacity).toFixed(2)}
            data-name="inner glow"
          />
          <ellipse
            cx="992.96"
            cy="468.24"
            rx="15.41"
            ry="10.03"
            fill={palette.rimLight}
            opacity={(0.45 * glowOpacity).toFixed(2)}
            data-name="inner glow core"
          />
          <ellipse
            cx="1004.40"
            cy="492.88"
            rx="31.72"
            ry="14.21"
            fill={palette.innerShadow}
            opacity="0.30"
            data-name="weight"
          />
          <ellipse
            cx="985.04"
            cy="451.52"
            rx="11.78"
            ry="6.27"
            fill="var(--color-bubble-specular)"
            opacity={specularOpacity}
            transform="rotate(-24.0 985.0 451.5)"
            data-name="specular"
          />
          <ellipse
            cx="1013.20"
            cy="462.96"
            rx="3.17"
            ry="1.67"
            fill="var(--color-bubble-specular)"
            opacity={isPutty ? 0.2 : 0.45}
            data-name="sparkle"
          />
          <circle
            cx="1000.00"
            cy="470.00"
            r="44.00"
            fill="none"
            stroke={palette.innerShadow}
            strokeWidth="1.80"
            data-name="rim"
          />

          {/* Outgoing face during continuous morph */}
          {frame.prevState && (
            <BubbleFaceLayer
              state={frame.prevState}
              ambient={sampleAmbientFrame(frame.prevState, 0, true)}
              opacity={frame.prevOpacity}
              carryDy={frame.prevCarryDy}
              carryScale={frame.prevCarryScale}
              timerMinutes={timerMinutes}
              timerProgress={timerProgress}
              timerLabel={timerLabel}
            />
          )}

          {/* Active / incoming face */}
          <BubbleFaceLayer
            state={frame.nextState}
            ambient={frame.ambient}
            opacity={frame.nextOpacity}
            carryDy={frame.nextCarryDy}
            carryScale={frame.nextCarryScale}
            timerMinutes={timerMinutes}
            timerProgress={timerProgress}
            timerLabel={timerLabel}
          />
        </g>
      </svg>
    </span>
  );
}
