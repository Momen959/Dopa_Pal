/**
 * Authoritative Bubble Silhouette & Motion Configuration (Flow 8 Phase 2, §2A #2 & §3).
 *
 * Every silhouette parameter, state-transition morph timing, and per-state ambient
 * loop constant lives in this single file so no timing is scattered across components
 * or CSS and every number can be audited and logged cleanly.
 *
 * Binding rule (2-bubble/12-bubble-states-b.svg):
 *   "Every state holds still when reduced motion is on."
 */

export const BUBBLE_STATES = [
  'idle',
  'listening',
  'thinking',
  'speaking',
  'working',
  'done',
  'low-energy',
  'error',
  'timer',
];

export function normalizeBubbleState(raw) {
  const key = String(raw || 'idle').trim().toLowerCase();
  if (key === 'low' || key === 'low_energy' || key === 'low-energy' || key === 'tired') {
    return 'low-energy';
  }
  if (key === 'focus' || key === 'play' || key === 'running') {
    return 'timer';
  }
  return BUBBLE_STATES.includes(key) ? key : 'idle';
}

/**
 * Exact 64-vertex organic jelly silhouette from 2-bubble/12-bubble-states-b.svg
 * centered around (1000, 470): width = 90.64 (955.89..1046.53), height = 83.70 (427.12..510.82).
 */
export const BUBBLE_CENTER = { x: 1000, y: 470 };
export const BUBBLE_BODY_WIDTH = 90.64;

export const BUBBLE_BASE_VERTICES = [
  [1046.53, 470.00], [1046.30, 474.21], [1045.41, 478.33], [1043.94, 482.29],
  [1042.01, 486.05], [1039.77, 489.61], [1037.32, 493.00], [1034.70, 496.27],
  [1031.86, 499.38], [1028.71, 502.27], [1025.21, 504.81], [1021.37, 506.87],
  [1017.25, 508.41], [1012.97, 509.45], [1008.65, 510.10], [1004.32, 510.49],
  [1000.00, 510.72], [995.64, 510.82], [991.22, 510.71], [986.76, 510.25],
  [982.34, 509.32], [978.08, 507.83], [974.08, 505.78], [970.44, 503.23],
  [967.18, 500.27], [964.31, 497.01], [961.84, 493.52], [959.78, 489.83],
  [958.15, 485.99], [956.99, 482.03], [956.26, 478.02], [955.92, 474.00],
  [955.89, 470.00], [956.09, 466.01], [956.51, 462.02], [957.20, 458.02],
  [958.27, 454.06], [959.83, 450.20], [961.96, 446.56], [964.63, 443.23],
  [967.76, 440.27], [971.21, 437.65], [974.86, 435.29], [978.64, 433.14],
  [982.56, 431.17], [986.66, 429.45], [990.96, 428.10], [995.44, 427.29],
  [1000.00, 427.12], [1004.53, 427.62], [1008.90, 428.71], [1013.07, 430.25],
  [1017.03, 432.09], [1020.80, 434.10], [1024.44, 436.27], [1027.94, 438.60],
  [1031.27, 441.16], [1034.38, 443.98], [1037.21, 447.07], [1039.72, 450.42],
  [1041.89, 453.99], [1043.72, 457.77], [1045.16, 461.71], [1046.13, 465.81],
];

/**
 * Exact per-state resting silhouettes read from 2-bubble/12-bubble-states-b.svg:
 * - listening: scale(1, 1.08)
 * - done: scale(1, 0.90), lift offsetY = -6 / 1.1818 = -5.08 body units
 * - low-energy: scale(1, 0.96)
 * - all others: scale(1, 1.00), offsetY = 0
 */
export const BUBBLE_STATE_SILHOUETTES = {
  idle:         { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
  listening:    { scaleX: 1.00, scaleY: 1.08, offsetY: 0.00, shadowScaleX: 0.94, shadowOpacity: 0.94 },
  thinking:     { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
  speaking:     { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
  working:      { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
  done:         { scaleX: 1.00, scaleY: 0.90, offsetY: -5.08, shadowScaleX: 1.06, shadowOpacity: 0.88 },
  'low-energy': { scaleX: 1.00, scaleY: 0.96, offsetY: 0.00, shadowScaleX: 1.03, shadowOpacity: 1.04 },
  error:        { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
  timer:        { scaleX: 1.00, scaleY: 1.00, offsetY: 0.00, shadowScaleX: 1.00, shadowOpacity: 1.00 },
};

/**
 * Single authoritative motion timing registry (Flow 8 §2A #2 — Option B ambient loops
 * plus continuous body/face/glow/rim state-to-state morphing).
 */
export const BUBBLE_MOTION_CONFIG = {
  transition: {
    morphDurationMs: 380,
    jellyBounceAmp: 0.014,
    faceOutEnd: 0.65,
    faceInStart: 0.20,
    faceCarryDy: 2.2,
    faceScaleDip: 0.08,
  },
  ambient: {
    idle: {
      mode: 'loop',
      periodMs: 4200,
      scaleYAmp: 0.015,
      scaleXAmp: -0.008,
      offsetYAmp: 0.8,
      shadowRxAmp: 1.0,
    },
    listening: {
      mode: 'loop',
      periodMs: 1600,
      scaleYAmp: 0.018,
      scaleXAmp: -0.009,
      offsetYAmp: 0.6,
      haloRadiusAmp: 3.0,
      haloOpacityMin: 0.28,
      haloOpacityMax: 0.60,
    },
    thinking: {
      mode: 'loop',
      periodMs: 2400,
      scaleYAmp: 0.008,
      scaleXAmp: -0.004,
      offsetYAmp: 2.0,
      tiltDegAmp: 1.3,
      dotPhaseStepRad: 1.05,
      dotLiftAmp: 1.4,
      dotOpacityMin: 0.42,
    },
    speaking: {
      mode: 'loop',
      periodMs: 650,
      scaleYAmp: 0.014,
      scaleXAmp: -0.007,
      offsetYAmp: 0.5,
      barAmpFraction: 0.40,
      barPhaseStepRad: 0.95,
    },
    working: {
      mode: 'loop',
      periodMs: 1800,
      scaleYAmp: 0.008,
      scaleXAmp: -0.004,
      offsetYAmp: 0.3,
      workBarOpacityMin: 0.52,
      workBarWidthAmp: 2.2,
    },
    done: {
      mode: 'settle-then-idle',
      settleMs: 420,
      settleScaleYOvershoot: -0.045,
      settleLiftExtra: -3.0,
      sparkPopScale: 1.12,
      postSettlePeriodMs: 4200,
      postSettleScaleYAmp: 0.008,
      postSettleScaleXAmp: -0.004,
      postSettleOffsetYAmp: 0.45,
    },
    'low-energy': {
      mode: 'loop',
      periodMs: 5500,
      scaleYAmp: 0.012,
      scaleXAmp: -0.006,
      offsetYAmp: 0.7,
    },
    error: {
      mode: 'oneshot',
      tremorMs: 240,
      tremorCycles: 2,
      tremorOffsetXAmp: 2.4,
    },
    timer: {
      mode: 'loop',
      periodMs: 2000,
      scaleYAmp: 0.010,
      scaleXAmp: -0.005,
      offsetYAmp: 0.4,
      ringOpacityMin: 0.86,
      ringOpacityMax: 1.0,
    },
  },
};

/**
 * Smooth cubic-bezier(0.22, 1, 0.36, 1) ease-out approximation for continuous morphing.
 */
export function easeOutQuinticSoft(t) {
  const clamped = Math.max(0, Math.min(1, t));
  return 1 - Math.pow(1 - clamped, 3.2);
}

/**
 * Compute all 64 vertex coordinates for a deformed organic jelly silhouette.
 */
export function computeSilhouetteVertices(scaleX, scaleY, offsetX = 0, offsetY = 0) {
  const cx = BUBBLE_CENTER.x;
  const cy = BUBBLE_CENTER.y;
  return BUBBLE_BASE_VERTICES.map(([bx, by]) => [
    cx + (bx - cx) * scaleX + offsetX,
    cy + (by - cy) * scaleY + offsetY,
  ]);
}

/**
 * Interpolate point-by-point between two 64-vertex silhouettes and serialize to an SVG path string.
 */
export function verticesToPath(verts) {
  let d = '';
  for (let i = 0; i < verts.length; i += 1) {
    const [x, y] = verts[i];
    d += `${i === 0 ? 'M' : ' L'}${x.toFixed(2)} ${y.toFixed(2)}`;
  }
  return `${d} Z`;
}

export function interpolateVertices(fromVerts, toVerts, alpha) {
  const out = new Array(fromVerts.length);
  for (let i = 0; i < fromVerts.length; i += 1) {
    out[i] = [
      fromVerts[i][0] + (toVerts[i][0] - fromVerts[i][0]) * alpha,
      fromVerts[i][1] + (toVerts[i][1] - fromVerts[i][1]) * alpha,
    ];
  }
  return out;
}

/**
 * Evaluate the live ambient offsets (scaleX delta, scaleY delta, offsetX, offsetY, tiltDeg,
 * and state-specific micro-motion parameters) at elapsed ms since entering `state`.
 * Returns exact zero deltas when `reducedMotion` is true.
 */
export function sampleAmbientFrame(state, elapsedMs, reducedMotion = false) {
  const zero = {
    dScaleX: 0,
    dScaleY: 0,
    dOffsetX: 0,
    dOffsetY: 0,
    tiltDeg: 0,
    shadowRxDelta: 0,
    haloRadiusDelta: 0,
    haloOpacity: 0.55,
    dotLifts: [0, 0, 0],
    dotOpacities: [1, 1, 1],
    voiceBarHeights: [6, 13, 20, 13, 7],
    workBarWidths: [16, 11],
    workBarOpacities: [1, 1],
    sparkScale: 1,
    ringOpacity: 1,
  };
  if (reducedMotion) return zero;

  const cfg = BUBBLE_MOTION_CONFIG.ambient[state] || BUBBLE_MOTION_CONFIG.ambient.idle;
  const t = Math.max(0, elapsedMs);

  if (state === 'idle') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -s * cfg.offsetYAmp,
      shadowRxDelta: -s * cfg.shadowRxAmp,
    };
  }

  if (state === 'listening') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    const u = (s + 1) * 0.5;
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -s * cfg.offsetYAmp,
      haloRadiusDelta: u * cfg.haloRadiusAmp,
      haloOpacity: cfg.haloOpacityMax - u * (cfg.haloOpacityMax - cfg.haloOpacityMin),
    };
  }

  if (state === 'thinking') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    const dotLifts = [0, 1, 2].map((i) => -Math.sin(ph + i * cfg.dotPhaseStepRad) * cfg.dotLiftAmp);
    const dotOpacities = [0, 1, 2].map((i) => {
      const u = (Math.sin(ph + i * cfg.dotPhaseStepRad) + 1) * 0.5;
      return cfg.dotOpacityMin + u * (1 - cfg.dotOpacityMin);
    });
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -s * cfg.offsetYAmp,
      tiltDeg: Math.sin(ph * 0.5) * cfg.tiltDegAmp,
      dotLifts,
      dotOpacities,
    };
  }

  if (state === 'speaking') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    const baseHeights = [6, 13, 20, 13, 7];
    const voiceBarHeights = baseHeights.map((h, i) => {
      const wave = Math.sin(ph * 1.4 + i * cfg.barPhaseStepRad);
      return Math.max(4, h * (1 + wave * cfg.barAmpFraction));
    });
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -Math.abs(s) * cfg.offsetYAmp,
      voiceBarHeights,
    };
  }

  if (state === 'working') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    const u0 = (s + 1) * 0.5;
    const u1 = (Math.sin(ph + Math.PI) + 1) * 0.5;
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -s * cfg.offsetYAmp,
      workBarWidths: [16 + (u0 - 0.5) * cfg.workBarWidthAmp, 11 + (u1 - 0.5) * cfg.workBarWidthAmp],
      workBarOpacities: [
        cfg.workBarOpacityMin + u0 * (1 - cfg.workBarOpacityMin),
        cfg.workBarOpacityMin + u1 * (1 - cfg.workBarOpacityMin),
      ],
    };
  }

  if (state === 'done') {
    if (t < cfg.settleMs) {
      const p = t / cfg.settleMs;
      const env = Math.sin(p * Math.PI) * (1 - p * 0.35);
      return {
        ...zero,
        dScaleY: env * cfg.settleScaleYOvershoot,
        dScaleX: -env * cfg.settleScaleYOvershoot * 0.5,
        dOffsetY: env * cfg.settleLiftExtra,
        sparkScale: 1 + env * (cfg.sparkPopScale - 1),
      };
    }
    const ph = ((t - cfg.settleMs) / cfg.postSettlePeriodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    return {
      ...zero,
      dScaleY: s * cfg.postSettleScaleYAmp,
      dScaleX: s * cfg.postSettleScaleXAmp,
      dOffsetY: -s * cfg.postSettleOffsetYAmp,
    };
  }

  if (state === 'low-energy') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: (s + 1) * 0.5 * cfg.offsetYAmp,
    };
  }

  if (state === 'error') {
    if (t < cfg.tremorMs) {
      const p = t / cfg.tremorMs;
      const decay = 1 - p;
      const shake = Math.sin(p * cfg.tremorCycles * Math.PI * 2) * cfg.tremorOffsetXAmp * decay;
      return {
        ...zero,
        dOffsetX: shake,
      };
    }
    return zero;
  }

  if (state === 'timer') {
    const ph = (t / cfg.periodMs) * Math.PI * 2;
    const s = Math.sin(ph);
    const u = (s + 1) * 0.5;
    return {
      ...zero,
      dScaleY: s * cfg.scaleYAmp,
      dScaleX: s * cfg.scaleXAmp,
      dOffsetY: -s * cfg.offsetYAmp,
      ringOpacity: cfg.ringOpacityMin + u * (cfg.ringOpacityMax - cfg.ringOpacityMin),
    };
  }

  return zero;
}
