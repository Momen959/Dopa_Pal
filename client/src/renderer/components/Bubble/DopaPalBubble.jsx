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
import {
  buildFaceTargetPose,
  contourToPath,
  DONE_SPARK_SPECS,
  interpolateFacePose,
  resolveFaceTokenRgb,
} from './bubbleFaceMorph';
import './DopaPalBubble.css';

const TIMER_CIRCUMFERENCE_BASE = 2 * Math.PI;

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

/**
 * Single continuously-morphed face layer (Flow 8 §2C #1 — true geometric morph, zero cross-fade).
 * Every persistent feature (leftEye, rightEye, mouth, leftBrow, rightBrow, centerDot, workBarLower)
 * renders from its live 32-point interpolated contour and RGB color.
 */
function MorphedBubbleFace({
  pose,
  timerMinutes = 24,
  timerProgress = 0.75,
  timerLabel = null,
}) {
  const { x: cx, y: cy } = BUBBLE_CENTER;
  const progress = Math.max(0, Math.min(1, Number(timerProgress ?? 0.75)));
  const ringCirc = TIMER_CIRCUMFERENCE_BASE * pose.timerRingRadius;
  const ringReveal = Math.max(0, Math.min(1, pose.timerRingStroke / 4.0));
  const dashFilled = progress * ringCirc * ringReveal;
  const dashGap = Math.max(0, ringCirc - dashFilled);
  const formattedTimer =
    timerLabel != null
      ? timerLabel
      : `${Math.max(0, Math.round(Number(timerMinutes ?? 24)))} min`;

  return (
    <g data-name="face" data-face-morph="true">
      {/* Listening halo (expands geometrically from the bubble rim r=44 -> r=52) */}
      {pose.haloStrokeWidth > 0.04 && pose.haloOpacity > 0.005 && (
        <circle
          cx={cx.toFixed(2)}
          cy={cy.toFixed(2)}
          r={pose.haloRadius.toFixed(2)}
          fill="none"
          stroke="var(--color-bubble-face)"
          strokeWidth={pose.haloStrokeWidth.toFixed(2)}
          opacity={pose.haloOpacity.toFixed(3)}
          data-name="listening halo"
        />
      )}

      {/* Celebratory done sparks (extend radially outward from body perimeter) */}
      {pose.sparkReach > 0.02 && (
        <g
          transform={
            pose.sparkScale !== 1
              ? `translate(${cx} ${cy}) scale(${pose.sparkScale.toFixed(4)}) translate(${-cx} ${-cy})`
              : undefined
          }
          data-name="done sparks"
        >
          {DONE_SPARK_SPECS.map((sp, i) => {
            const reach = 0.72 + 0.28 * pose.sparkReach;
            const px = cx + (sp.tx - cx) * reach;
            const py = cy + (sp.ty - cy) * reach;
            const w = 4.4 * pose.sparkReach;
            const h = 14.0 * pose.sparkReach;
            return (
              <g key={sp.deg} transform={`translate(${px.toFixed(2)} ${py.toFixed(2)}) rotate(${sp.deg})`}>
                <rect
                  x={(-w * 0.5).toFixed(2)}
                  y={(-h * 0.5).toFixed(2)}
                  width={w.toFixed(2)}
                  height={h.toFixed(2)}
                  rx={(w * 0.5).toFixed(2)}
                  fill="var(--color-bubble-spark)"
                  data-name={`spark ${i}`}
                />
              </g>
            );
          })}
        </g>
      )}

      {/* Timer ring (expands from rim r=44 -> r=53 while sweeping progress arc) */}
      {pose.timerRingStroke > 0.04 && pose.timerRingOpacity > 0.005 && (
        <circle
          cx={cx.toFixed(2)}
          cy={cy.toFixed(2)}
          r={pose.timerRingRadius.toFixed(2)}
          fill="none"
          stroke="var(--color-bubble-spark)"
          strokeWidth={pose.timerRingStroke.toFixed(2)}
          strokeDasharray={`${dashFilled.toFixed(1)} ${dashGap.toFixed(1)}`}
          opacity={pose.timerRingOpacity.toFixed(3)}
          data-name="timer ring"
        />
      )}

      {/* Persistent morphed brow / lid / outer-bar / think-dot contours */}
      {pose.leftBrow.visible && (
        <path
          d={contourToPath(pose.leftBrow.verts)}
          fill={pose.leftBrow.fill}
          opacity={pose.leftBrow.opacity < 0.999 ? pose.leftBrow.opacity.toFixed(3) : undefined}
          data-name="left brow morph"
        />
      )}
      {pose.rightBrow.visible && (
        <path
          d={contourToPath(pose.rightBrow.verts)}
          fill={pose.rightBrow.fill}
          opacity={pose.rightBrow.opacity < 0.999 ? pose.rightBrow.opacity.toFixed(3) : undefined}
          data-name="right brow morph"
        />
      )}
      {pose.centerDot.visible && (
        <path
          d={contourToPath(pose.centerDot.verts)}
          fill={pose.centerDot.fill}
          opacity={pose.centerDot.opacity < 0.999 ? pose.centerDot.opacity.toFixed(3) : undefined}
          data-name="center dot morph"
        />
      )}

      {/* Persistent morphed left & right eyes (arcs <-> open circles <-> voice bars <-> clay eyes) */}
      {pose.leftEye.visible && (
        <path
          d={contourToPath(pose.leftEye.verts)}
          fill={pose.leftEye.fill}
          opacity={pose.leftEye.opacity < 0.999 ? pose.leftEye.opacity.toFixed(3) : undefined}
          data-name="left eye morph"
        />
      )}
      {pose.rightEye.visible && (
        <path
          d={contourToPath(pose.rightEye.verts)}
          fill={pose.rightEye.fill}
          opacity={pose.rightEye.opacity < 0.999 ? pose.rightEye.opacity.toFixed(3) : undefined}
          data-name="right eye morph"
        />
      )}

      {/* Pupils growing/shrinking geometrically inside the open listening eye circles */}
      {pose.pupilRadius > 0.05 && (
        <>
          <circle
            cx="986.5"
            cy={pose.pupilY.toFixed(2)}
            r={pose.pupilRadius.toFixed(2)}
            fill="var(--color-bubble-pupil)"
            data-name="pupil left"
          />
          <circle
            cx="1013.5"
            cy={pose.pupilY.toFixed(2)}
            r={pose.pupilRadius.toFixed(2)}
            fill="var(--color-bubble-pupil)"
            data-name="pupil right"
          />
        </>
      )}

      {/* Persistent morphed mouth (smile <-> oval <-> voice bar <-> work bar <-> flat <-> frown) */}
      {pose.mouth.visible && (
        <path
          d={contourToPath(pose.mouth.verts)}
          fill={pose.mouth.fill}
          opacity={pose.mouth.opacity < 0.999 ? pose.mouth.opacity.toFixed(3) : undefined}
          data-name="mouth morph"
        />
      )}

      {/* Lower working progress bar */}
      {pose.workBarLower.visible && (
        <path
          d={contourToPath(pose.workBarLower.verts)}
          fill={pose.workBarLower.fill}
          opacity={pose.workBarLower.opacity < 0.999 ? pose.workBarLower.opacity.toFixed(3) : undefined}
          data-name="work bar lower morph"
        />
      )}

      {/* Timer minutes readout */}
      {pose.timerTextOpacity > 0.02 && (
        <text
          x={cx.toFixed(2)}
          y={(496.0 + (1 - pose.timerTextScale) * 4.0).toFixed(2)}
          fontFamily="var(--font-sans)"
          fontSize={(14 * (0.72 + 0.28 * pose.timerTextScale)).toFixed(2)}
          fontWeight="600"
          fill="var(--color-bubble-face)"
          opacity={pose.timerTextOpacity.toFixed(3)}
          textAnchor="middle"
          data-name="timer minutes"
        >
          {formattedTimer}
        </text>
      )}
    </g>
  );
}

/**
 * Unified 9-state DopaPal Bubble component (Flow 8 Phase 2, §2A #2/#4, §2B #1/#3, §2C #1 & §3).
 *
 * Built directly from 2-bubble/12-bubble-states-b.svg:
 * - Single component taking `state`: idle | listening | thinking | speaking |
 *   working | done | low-energy | error | timer.
 * - Continuously morphs the 64-vertex organic body path, inner shadow, inner glow,
 *   specular highlights, rim light, contact shadow, AND every facial feature contour
 *   geometrically between states (zero face cross-fade, never cuts).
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

  const initialSil = BUBBLE_STATE_SILHOUETTES[targetState];
  const initialAmbient = sampleAmbientFrame(targetState, 0, true);
  const initialFacePose = buildFaceTargetPose(targetState, initialAmbient);

  // Mutable animation state persisted across state changes so both body AND face morphs
  // ALWAYS start from the exact live in-flight vertices (zero discontinuity, zero cross-fade).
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
    fromFacePose: initialFacePose,
    liveFacePose: initialFacePose,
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
    facePose: interpolateFacePose(initialFacePose, initialFacePose, 1, resolveFaceTokenRgb()),
    morphProgress: 1,
  }));

  // Trigger continuous body + face geometric morph whenever targetState changes
  useEffect(() => {
    const a = animRef.current;
    if (a.currentState === targetState) return;
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const tokenRgb = resolveFaceTokenRgb();

    if (isReduced) {
      const sil = BUBBLE_STATE_SILHOUETTES[targetState];
      const verts = computeSilhouetteVertices(sil.scaleX, sil.scaleY, 0, sil.offsetY);
      const ambient = sampleAmbientFrame(targetState, 0, true);
      const targetPose = buildFaceTargetPose(targetState, ambient);
      const resolvedPose = interpolateFacePose(targetPose, targetPose, 1, tokenRgb);
      a.currentState = targetState;
      a.prevState = null;
      a.morphing = false;
      a.fromSil = { ...sil, offsetX: 0 };
      a.liveSil = { ...sil, offsetX: 0 };
      a.fromVerts = verts;
      a.liveVerts = verts;
      a.fromFacePose = resolvedPose;
      a.liveFacePose = resolvedPose;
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
        facePose: resolvedPose,
        morphProgress: 1,
      });
      return;
    }

    a.prevState = a.currentState;
    a.currentState = targetState;
    a.fromSil = { ...a.liveSil };
    a.fromVerts = a.liveVerts;
    a.fromFacePose = a.liveFacePose;
    a.morphStartTs = now;
    a.stateEnteredTs = now;
    a.morphing = true;
  }, [targetState, isReduced]);

  // Master rAF loop: drives continuous body + face geometric morph and Option B ambient motion;
  // completely stopped under reduced motion.
  useEffect(() => {
    const a = animRef.current;
    const tokenRgb = resolveFaceTokenRgb();

    if (isReduced) {
      const sil = BUBBLE_STATE_SILHOUETTES[targetState];
      const verts = computeSilhouetteVertices(sil.scaleX, sil.scaleY, 0, sil.offsetY);
      const ambient = sampleAmbientFrame(targetState, 0, true);
      const targetPose = buildFaceTargetPose(targetState, ambient);
      const resolvedPose = interpolateFacePose(targetPose, targetPose, 1, tokenRgb);
      a.prevState = null;
      a.morphing = false;
      a.liveSil = { ...sil, offsetX: 0 };
      a.liveVerts = verts;
      a.liveFacePose = resolvedPose;
      setFrame({
        bodyPath: verticesToPath(verts),
        scaleX: sil.scaleX,
        scaleY: sil.scaleY,
        offsetX: 0,
        offsetY: sil.offsetY,
        tiltDeg: 0,
        shadowScaleX: sil.shadowScaleX,
        shadowOpacity: sil.shadowOpacity,
        facePose: resolvedPose,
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

      const targetFacePose = buildFaceTargetPose(a.currentState, ambient);

      let scaleX = targetScaleX;
      let scaleY = targetScaleY;
      let offsetX = targetOffsetX;
      let offsetY = targetOffsetY;
      let shadowScaleX = targetShadowScaleX;
      let shadowOpacity = targetShadowOpacity;
      let verts = computeSilhouetteVertices(targetScaleX, targetScaleY, targetOffsetX, targetOffsetY);
      let facePose = interpolateFacePose(targetFacePose, targetFacePose, 1, tokenRgb);
      let morphProgress = 1;

      if (a.morphing && a.prevState) {
        const rawP = Math.min(1, Math.max(0, (now - a.morphStartTs) / tr.morphDurationMs));
        morphProgress = rawP;
        const eased = easeOutQuinticSoft(rawP);
        const jelly = Math.sin(rawP * Math.PI) * tr.jellyBounceAmp * (1 - rawP * 0.5);

        scaleX = a.fromSil.scaleX + (targetScaleX - a.fromSil.scaleX) * eased - jelly * 0.6;
        scaleY = a.fromSil.scaleY + (targetScaleY - a.fromSil.scaleY) * eased + jelly;
        offsetX = a.fromSil.offsetX + (targetOffsetX - a.fromSil.offsetX) * eased;
        offsetY = a.fromSil.offsetY + (targetOffsetY - a.fromSil.offsetY) * eased;
        shadowScaleX = a.fromSil.shadowScaleX + (targetShadowScaleX - a.fromSil.shadowScaleX) * eased;
        shadowOpacity = a.fromSil.shadowOpacity + (targetShadowOpacity - a.fromSil.shadowOpacity) * eased;

        const targetVerts = computeSilhouetteVertices(
          targetScaleX - jelly * 0.6,
          targetScaleY + jelly,
          targetOffsetX,
          targetOffsetY
        );
        verts = interpolateVertices(a.fromVerts, targetVerts, eased);
        facePose = interpolateFacePose(a.fromFacePose, targetFacePose, eased, tokenRgb);

        if (rawP >= 1) {
          a.morphing = false;
          a.prevState = null;
        }
      }

      a.liveVerts = verts;
      a.liveSil = { scaleX, scaleY, offsetX, offsetY, shadowScaleX, shadowOpacity };
      a.liveFacePose = facePose;

      setFrame({
        bodyPath: verticesToPath(verts),
        scaleX,
        scaleY,
        offsetX,
        offsetY,
        tiltDeg: ambient.tiltDeg,
        shadowScaleX,
        shadowOpacity,
        facePose,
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
      data-face-transition="geometric-morph"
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

        {/* 1. Grounded contact shadows anchored cleanly to the morphed silhouette */}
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

        {/* 3. Specular, rim light, depth overlays, rim, and true geometrically-morphed single face */}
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

          <MorphedBubbleFace
            pose={frame.facePose}
            timerMinutes={timerMinutes}
            timerProgress={timerProgress}
            timerLabel={timerLabel}
          />
        </g>
      </svg>
    </span>
  );
}
