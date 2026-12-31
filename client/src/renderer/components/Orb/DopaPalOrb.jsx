import React from 'react';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import { ORB_PALETTES } from '../../themes';

/**
 * Compatibility wrapper delegating all existing DopaPalOrb call sites to the
 * unified v1.1 nine-state DopaPalBubble component (Flow 8 Phase 2, §2A #2 & §3).
 */
export default function DopaPalOrb({
  state = 'idle',
  material = 'jelly',
  paletteId = 'plum',
  size = 107,
  reducedMotion = false,
  timerMinutes = null,
  timerProgress = 0.75,
  timerLabel = null,
  className = '',
  onClick = undefined,
}) {
  const palette = ORB_PALETTES.find((p) => p.id === paletteId) || ORB_PALETTES[0];
  return (
    <DopaPalBubble
      state={state}
      material={material}
      paletteId={palette.id}
      size={size}
      reducedMotion={reducedMotion}
      timerMinutes={timerMinutes ?? 24}
      timerProgress={timerProgress}
      timerLabel={timerLabel}
      className={className}
      onClick={onClick}
      ariaLabel={`DopaPal (${material}, ${palette.name}, ${state})`}
    />
  );
}
