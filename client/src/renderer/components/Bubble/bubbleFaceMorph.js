/**
 * True Geometric Face Morph Engine for <DopaPalBubble /> (Flow 8 §2B #3, §2C #1).
 *
 * Replaces dual-layer face cross-fading with a single unified geometric face skeleton:
 * - Every primary face feature (leftEye, rightEye, mouth, leftBrow, rightBrow,
 *   workBarLower, centerDot) is parameterized as a matched 32-point clockwise closed
 *   contour with aligned cardinal indices (0 = East, 8 = South, 16 = West, 24 = North).
 * - Quadratic arcs with round caps, straight lines, open circles, ovals, and rounded
 *   voice/work bars all share this exact 32-point topology, so ANY state transitions
 *   smoothly into ANY other state by vertex-by-vertex geometric interpolation and RGB
 *   color interpolation — never a two-layer opacity cross-fade.
 * - State-specific attachments (listening pupils, listening halo, done sparks, timer
 *   progress ring) morph smoothly via radius, stroke-width, and radial reach.
 * - Zero hex literals: live RGB values are read from tokens.css custom properties.
 */

export const FACE_CONTOUR_POINTS = 32;

const FALLBACK_RGB = {
  face: [255, 253, 248],
  error: [158, 58, 33],
  working: [168, 184, 150],
};

function parseCssColorToRgb(raw, fallback) {
  if (!raw || typeof raw !== 'string') return fallback;
  const s = raw.trim();
  const rgbMatch = s.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
  if (rgbMatch) {
    return [Number(rgbMatch[1]), Number(rgbMatch[2]), Number(rgbMatch[3])];
  }
  if (s.startsWith('#') && (s.length === 7 || s.length === 4)) {
    if (s.length === 4) {
      return [
        parseInt(s[1] + s[1], 16),
        parseInt(s[2] + s[2], 16),
        parseInt(s[3] + s[3], 16),
      ];
    }
    return [
      parseInt(s.slice(1, 3), 16),
      parseInt(s.slice(3, 5), 16),
      parseInt(s.slice(5, 7), 16),
    ];
  }
  return fallback;
}

export function resolveFaceTokenRgb() {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return FALLBACK_RGB;
  }
  const cs = window.getComputedStyle(document.documentElement);
  return {
    face: parseCssColorToRgb(cs.getPropertyValue('--color-bubble-face'), FALLBACK_RGB.face),
    error: parseCssColorToRgb(cs.getPropertyValue('--color-bubble-error'), FALLBACK_RGB.error),
    working: parseCssColorToRgb(cs.getPropertyValue('--color-bubble-working'), FALLBACK_RGB.working),
  };
}

function tokenVarForKey(key) {
  if (key === 'error') return 'var(--color-bubble-error)';
  if (key === 'working') return 'var(--color-bubble-working)';
  return 'var(--color-bubble-face)';
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

/**
 * 32-point clockwise ellipse contour: k=0 East, k=8 South, k=16 West, k=24 North.
 */
export function sampleEllipseContour(cx, cy, rx, ry) {
  const pts = new Array(FACE_CONTOUR_POINTS);
  for (let k = 0; k < FACE_CONTOUR_POINTS; k += 1) {
    const a = (k / FACE_CONTOUR_POINTS) * Math.PI * 2;
    pts[k] = [cx + rx * Math.cos(a), cy + ry * Math.sin(a)];
  }
  return pts;
}

export function sampleCollapsedContour(cx, cy) {
  return sampleEllipseContour(cx, cy, 0.01, 0.01);
}

/**
 * 32-point clockwise rounded-capsule contour around a quadratic Bézier curve
 * M(x0,y0) Q(qx,qy) (x1,y1) with round endcaps of radius strokeWidth / 2.
 * Ensures left-to-right orientation (x0 <= x1) so cardinal indices match
 * sampleEllipseContour: k=0 East tip, k=8 South mid, k=16 West tip, k=24 North mid.
 */
export function sampleCapsuleArcContour(ax, ay, qx, qy, bx, by, strokeWidth) {
  let x0 = ax;
  let y0 = ay;
  let x1 = bx;
  let y1 = by;
  if (x1 < x0) {
    x0 = bx;
    y0 = by;
    x1 = ax;
    y1 = ay;
  }

  const r = Math.max(0.05, strokeWidth * 0.5);

  const evalPt = (u) => {
    const inv = 1 - u;
    return [
      inv * inv * x0 + 2 * inv * u * qx + u * u * x1,
      inv * inv * y0 + 2 * inv * u * qy + u * u * y1,
    ];
  };

  const evalTan = (u) => {
    const dx = 2 * (1 - u) * (qx - x0) + 2 * u * (x1 - qx);
    const dy = 2 * (1 - u) * (qy - y0) + 2 * u * (y1 - qy);
    const len = Math.hypot(dx, dy) || 1;
    return [dx / len, dy / len];
  };

  const [tx0, ty0] = evalTan(0);
  const [tx1, ty1] = evalTan(1);
  const th0 = Math.atan2(ty0, tx0);
  const th1 = Math.atan2(ty1, tx1);

  const pts = new Array(FACE_CONTOUR_POINTS);

  // k = 0..2: right endcap lower half (East tip -> South-East join)
  for (let k = 0; k <= 2; k += 1) {
    const a = th1 + (k / 2) * (Math.PI * 0.5);
    pts[k] = [x1 + r * Math.cos(a), y1 + r * Math.sin(a)];
  }

  // k = 3..13 (11 pts): bottom edge u = 1 -> 0 (k=8 is u=0.5 South mid)
  for (let i = 0; i < 11; i += 1) {
    const u = 1 - (i + 0.5) / 11;
    const [px, py] = evalPt(u);
    const [tx, ty] = evalTan(u);
    // Clockwise normal pointing +y (down) when tangent points +x (right) is (-ty, tx)
    pts[3 + i] = [px - ty * r, py + tx * r];
  }

  // k = 14..18 (5 pts): left endcap (South-West -> West tip at k=16 -> North-West)
  for (let i = 0; i < 5; i += 1) {
    const a = th0 + Math.PI * 0.5 + (i / 4) * Math.PI;
    pts[14 + i] = [x0 + r * Math.cos(a), y0 + r * Math.sin(a)];
  }

  // k = 19..29 (11 pts): top edge u = 0 -> 1 (k=24 is u=0.5 North mid)
  for (let i = 0; i < 11; i += 1) {
    const u = (i + 0.5) / 11;
    const [px, py] = evalPt(u);
    const [tx, ty] = evalTan(u);
    // Normal pointing -y (up) when tangent points +x (right) is (ty, -tx)
    pts[19 + i] = [px + ty * r, py - tx * r];
  }

  // k = 30..31: right endcap upper half (North-East join -> approaching East tip)
  for (let i = 0; i < 2; i += 1) {
    const a = th1 - Math.PI * 0.5 + ((i + 1) / 3) * (Math.PI * 0.5);
    pts[30 + i] = [x1 + r * Math.cos(a), y1 + r * Math.sin(a)];
  }

  return pts;
}

export function sampleLineContour(x0, y0, x1, y1, strokeWidth) {
  return sampleCapsuleArcContour(x0, y0, (x0 + x1) * 0.5, (y0 + y1) * 0.5, x1, y1, strokeWidth);
}

/**
 * 32-point clockwise rounded-rectangle / stadium bar contour centered at (cx, cy),
 * aligned at k=0 East mid, k=8 South mid, k=16 West mid, k=24 North mid.
 */
export function sampleRoundedRectContour(cx, cy, width, height, rx = 2) {
  const hw = Math.max(0.05, width * 0.5);
  const hh = Math.max(0.05, height * 0.5);
  const cr = Math.min(rx, hw, hh);
  const ix = hw - cr;
  const iy = hh - cr;

  // Parameterize perimeter uniformly by angle mapped onto superellipse/rounded-rect boundary
  const pts = new Array(FACE_CONTOUR_POINTS);
  for (let k = 0; k < FACE_CONTOUR_POINTS; k += 1) {
    const a = (k / FACE_CONTOUR_POINTS) * Math.PI * 2;
    const ca = Math.cos(a);
    const sa = Math.sin(a);
    // Project ray from center onto outer box, clamp into corner circle
    const tx = Math.abs(ca) > 1e-6 ? hw / Math.abs(ca) : 1e6;
    const ty = Math.abs(sa) > 1e-6 ? hh / Math.abs(sa) : 1e6;
    const t = Math.min(tx, ty);
    let px = ca * t;
    let py = sa * t;
    if (Math.abs(px) > ix && Math.abs(py) > iy) {
      const sx = px >= 0 ? 1 : -1;
      const sy = py >= 0 ? 1 : -1;
      const dx = px - sx * ix;
      const dy = py - sy * iy;
      const d = Math.hypot(dx, dy) || 1;
      px = sx * ix + (dx / d) * cr;
      py = sy * iy + (dy / d) * cr;
    }
    pts[k] = [cx + px, cy + py];
  }
  return pts;
}

export function contourToPath(pts) {
  let d = '';
  for (let i = 0; i < pts.length; i += 1) {
    d += `${i === 0 ? 'M' : ' L'}${pts[i][0].toFixed(2)} ${pts[i][1].toFixed(2)}`;
  }
  return `${d} Z`;
}

function makeSlot(verts, colorKey = 'face', visible = true, opacity = 1) {
  return { verts, colorKey, visible, opacity: visible ? opacity : 0 };
}

/**
 * Build the complete parametric target face pose for any of the 9 bubble states
 * using exact coordinates from 2-bubble/12-bubble-states-b.svg.
 */
export function buildFaceTargetPose(state, ambient) {
  const dots = ambient?.dotLifts || [0, 0, 0];
  const dotOp = ambient?.dotOpacities || [1, 1, 1];
  const voiceH = ambient?.voiceBarHeights || [6, 13, 20, 13, 7];
  const workW = ambient?.workBarWidths || [16, 11];
  const workOp = ambient?.workBarOpacities || [1, 1];

  const base = {
    leftEye: makeSlot(sampleCapsuleArcContour(981.5, 467.8, 986.8, 462.1, 992.1, 467.8, 4.6), 'face', true),
    rightEye: makeSlot(sampleCapsuleArcContour(1007.9, 467.8, 1013.2, 462.1, 1018.5, 467.8, 4.6), 'face', true),
    mouth: makeSlot(sampleCapsuleArcContour(988.0, 480.6, 1000.0, 492.6, 1012.0, 480.6, 4.3), 'face', true),
    leftBrow: makeSlot(sampleCollapsedContour(986.5, 461.0), 'face', false),
    rightBrow: makeSlot(sampleCollapsedContour(1013.5, 461.0), 'face', false),
    centerDot: makeSlot(sampleCollapsedContour(1000.0, 437.0), 'face', false),
    workBarLower: makeSlot(sampleCollapsedContour(1000.0, 487.6), 'working', false),
    pupilRadius: 0,
    pupilY: 466.0,
    haloRadius: 44.0,
    haloStrokeWidth: 0,
    haloOpacity: 0,
    sparkReach: 0,
    sparkScale: 1,
    timerRingRadius: 44.0,
    timerRingStroke: 0,
    timerRingOpacity: 0,
    timerTextScale: 0,
    timerTextOpacity: 0,
  };

  if (state === 'idle') {
    return base;
  }

  if (state === 'listening') {
    return {
      ...base,
      leftEye: makeSlot(sampleEllipseContour(986.5, 466.0, 5.4, 5.4), 'face', true),
      rightEye: makeSlot(sampleEllipseContour(1013.5, 466.0, 5.4, 5.4), 'face', true),
      mouth: makeSlot(sampleEllipseContour(1000.0, 481.0, 4.2, 3.2), 'face', true),
      pupilRadius: 2.1,
      pupilY: 466.0,
      haloRadius: 52.0 + (ambient?.haloRadiusDelta || 0),
      haloStrokeWidth: 1.6,
      haloOpacity: ambient?.haloOpacity ?? 0.55,
    };
  }

  if (state === 'thinking') {
    return {
      ...base,
      leftEye: makeSlot(sampleCapsuleArcContour(981.5, 459.8, 986.8, 454.1, 992.1, 459.8, 4.6), 'face', true),
      rightEye: makeSlot(sampleCapsuleArcContour(1007.9, 459.8, 1013.2, 454.1, 1018.5, 459.8, 4.6), 'face', true),
      mouth: makeSlot(sampleCollapsedContour(1000.0, 474.0), 'face', false),
      leftBrow: makeSlot(sampleEllipseContour(987.0, 441.0 + dots[0], 2.6, 2.6), 'face', true, dotOp[0]),
      rightBrow: makeSlot(sampleEllipseContour(1013.0, 441.0 + dots[2], 2.6, 2.6), 'face', true, dotOp[2]),
      centerDot: makeSlot(sampleEllipseContour(1000.0, 437.0 + dots[1], 2.6, 2.6), 'face', true, dotOp[1]),
    };
  }

  if (state === 'speaking') {
    // 5 voice bars at x = 985, 992.5, 1000, 1007.5, 1015 (width 4 => centers 987, 994.5, 1002, 1009.5, 1017)
    return {
      ...base,
      leftBrow: makeSlot(sampleRoundedRectContour(987.0, 482.0, 4.0, voiceH[0], 2.0), 'face', true),
      leftEye: makeSlot(sampleRoundedRectContour(994.5, 482.0, 4.0, voiceH[1], 2.0), 'face', true),
      mouth: makeSlot(sampleRoundedRectContour(1002.0, 482.0, 4.0, voiceH[2], 2.0), 'face', true),
      rightEye: makeSlot(sampleRoundedRectContour(1009.5, 482.0, 4.0, voiceH[3], 2.0), 'face', true),
      rightBrow: makeSlot(sampleRoundedRectContour(1017.0, 482.0, 4.0, voiceH[4], 2.0), 'face', true),
    };
  }

  if (state === 'working') {
    return {
      ...base,
      leftBrow: makeSlot(sampleLineContour(980.5, 462.0, 992.5, 462.0, 2.4), 'face', true),
      leftEye: makeSlot(sampleCapsuleArcContour(981.0, 464.4, 986.5, 469.6, 992.0, 464.4, 2.2), 'face', true),
      rightBrow: makeSlot(sampleLineContour(1007.5, 462.0, 1019.5, 462.0, 2.4), 'face', true),
      rightEye: makeSlot(sampleCapsuleArcContour(1008.0, 464.4, 1013.5, 469.6, 1019.0, 464.4, 2.2), 'face', true),
      mouth: makeSlot(sampleRoundedRectContour(1000.0, 479.6, workW[0], 3.2, 1.6), 'working', true, workOp[0]),
      workBarLower: makeSlot(sampleRoundedRectContour(1000.0, 487.6, workW[1], 3.2, 1.6), 'working', true, workOp[1]),
    };
  }

  if (state === 'done') {
    return {
      ...base,
      leftEye: makeSlot(sampleCapsuleArcContour(981.5, 467.8, 986.8, 460.1, 992.1, 467.8, 4.6), 'face', true),
      rightEye: makeSlot(sampleCapsuleArcContour(1007.9, 467.8, 1013.2, 460.1, 1018.5, 467.8, 4.6), 'face', true),
      mouth: makeSlot(sampleCapsuleArcContour(990.3, 475.0, 1000.0, 489.5, 1009.7, 475.0, 4.3), 'face', true),
      sparkReach: 1,
      sparkScale: ambient?.sparkScale ?? 1,
    };
  }

  if (state === 'low-energy') {
    return {
      ...base,
      leftBrow: makeSlot(sampleLineContour(979.5, 455.0, 992.5, 459.5, 2.3), 'face', true),
      leftEye: makeSlot(sampleCapsuleArcContour(981.0, 470.6, 986.5, 474.6, 992.0, 470.6, 2.2), 'face', true),
      rightBrow: makeSlot(sampleLineContour(1006.5, 455.0, 1019.5, 459.5, 2.3), 'face', true),
      rightEye: makeSlot(sampleCapsuleArcContour(1008.0, 470.6, 1013.5, 474.6, 1019.0, 470.6, 2.2), 'face', true),
      mouth: makeSlot(sampleLineContour(994.0, 483.0, 1006.0, 483.0, 2.4), 'face', true),
    };
  }

  if (state === 'error') {
    return {
      ...base,
      leftBrow: makeSlot(sampleLineContour(981.0, 463.4, 993.0, 458.6, 2.3), 'error', true),
      leftEye: makeSlot(sampleEllipseContour(986.5, 468.6, 4.4, 4.4), 'error', true),
      rightBrow: makeSlot(sampleLineContour(1007.0, 458.6, 1019.0, 463.4, 2.3), 'error', true),
      rightEye: makeSlot(sampleEllipseContour(1013.5, 468.6, 4.4, 4.4), 'error', true),
      mouth: makeSlot(sampleCapsuleArcContour(990.3, 486.0, 1000.0, 475.0, 1009.7, 486.0, 2.8), 'error', true),
    };
  }

  if (state === 'timer') {
    return {
      ...base,
      timerRingRadius: 53.0,
      timerRingStroke: 4.0,
      timerRingOpacity: ambient?.ringOpacity ?? 1,
      timerTextScale: 1,
      timerTextOpacity: 1,
    };
  }

  return base;
}

const SLOT_KEYS = ['leftEye', 'rightEye', 'mouth', 'leftBrow', 'rightBrow', 'centerDot', 'workBarLower'];

function interpolateSlot(fromSlot, toSlot, alpha, tokenRgb) {
  const verts = new Array(FACE_CONTOUR_POINTS);
  for (let i = 0; i < FACE_CONTOUR_POINTS; i += 1) {
    verts[i] = [
      lerp(fromSlot.verts[i][0], toSlot.verts[i][0], alpha),
      lerp(fromSlot.verts[i][1], toSlot.verts[i][1], alpha),
    ];
  }

  // Keep opacity solid (1.0) whenever morphing between two visible shapes so
  // features genuinely morph rather than cross-fading. Only drop opacity when
  // collapsing into or emerging from a zero-radius hidden anchor.
  let opacity = lerp(fromSlot.opacity, toSlot.opacity, alpha);
  if (fromSlot.visible && toSlot.visible) {
    opacity = lerp(fromSlot.opacity, toSlot.opacity, alpha);
  } else if (!fromSlot.visible && toSlot.visible) {
    opacity = Math.min(1, alpha * 3.5) * toSlot.opacity;
  } else if (fromSlot.visible && !toSlot.visible) {
    opacity = Math.min(1, (1 - alpha) * 3.5) * fromSlot.opacity;
  }

  // When resting or same color key, preserve exact CSS variable token;
  // when transitioning across distinct colors (e.g. cream <-> clay or cream <-> sage),
  // smoothly interpolate RGB channels.
  let fill;
  const effectiveFromColor = fromSlot.visible ? fromSlot.colorKey : toSlot.colorKey;
  const effectiveToColor = toSlot.visible ? toSlot.colorKey : fromSlot.colorKey;
  if (effectiveFromColor === effectiveToColor || alpha <= 0.001) {
    fill = tokenVarForKey(effectiveFromColor);
  } else if (alpha >= 0.999) {
    fill = tokenVarForKey(effectiveToColor);
  } else {
    const c0 = tokenRgb[effectiveFromColor] || tokenRgb.face;
    const c1 = tokenRgb[effectiveToColor] || tokenRgb.face;
    const r = Math.round(lerp(c0[0], c1[0], alpha));
    const g = Math.round(lerp(c0[1], c1[1], alpha));
    const b = Math.round(lerp(c0[2], c1[2], alpha));
    fill = `rgb(${r}, ${g}, ${b})`;
  }

  return {
    verts,
    colorKey: alpha >= 0.5 ? effectiveToColor : effectiveFromColor,
    visible: opacity > 0.005,
    opacity,
    fill,
  };
}

/**
 * Interpolate an entire face pose geometrically from `fromPose` to `toPose` at `alpha ∈ [0, 1]`.
 */
export function interpolateFacePose(fromPose, toPose, alpha, tokenRgb) {
  const t = Math.max(0, Math.min(1, alpha));
  const out = {
    pupilRadius: lerp(fromPose.pupilRadius, toPose.pupilRadius, t),
    pupilY: lerp(fromPose.pupilY, toPose.pupilY, t),
    haloRadius: lerp(fromPose.haloRadius, toPose.haloRadius, t),
    haloStrokeWidth: lerp(fromPose.haloStrokeWidth, toPose.haloStrokeWidth, t),
    haloOpacity: lerp(fromPose.haloOpacity, toPose.haloOpacity, t),
    sparkReach: lerp(fromPose.sparkReach, toPose.sparkReach, t),
    sparkScale: lerp(fromPose.sparkScale, toPose.sparkScale, t),
    timerRingRadius: lerp(fromPose.timerRingRadius, toPose.timerRingRadius, t),
    timerRingStroke: lerp(fromPose.timerRingStroke, toPose.timerRingStroke, t),
    timerRingOpacity: lerp(fromPose.timerRingOpacity, toPose.timerRingOpacity, t),
    timerTextScale: lerp(fromPose.timerTextScale, toPose.timerTextScale, t),
    timerTextOpacity: lerp(fromPose.timerTextOpacity, toPose.timerTextOpacity, t),
  };
  for (const key of SLOT_KEYS) {
    out[key] = interpolateSlot(fromPose[key], toPose[key], t, tokenRgb);
  }
  return out;
}

/**
 * Compute radial spark transforms for the 4 gold celebratory sparks in `done`,
 * smoothly extending outward from the body perimeter as `sparkReach: 0 -> 1`.
 */
export const DONE_SPARK_SPECS = [
  { tx: 952.51, ty: 442.44, deg: -58 },
  { tx: 977.22, ty: 422.50, deg: -24 },
  { tx: 1022.78, ty: 422.50, deg: 24 },
  { tx: 1047.49, ty: 442.44, deg: 58 },
];
