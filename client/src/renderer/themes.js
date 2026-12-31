// Flow 8 Phase 1 — All colour values live exclusively in styles/tokens.css.
// This module holds theme/palette metadata and CSS custom-property bindings only (zero hex literals).

export const ORB_MATERIALS = [
  { id: 'gummy', name: 'Gummy', labelAr: 'جامي', description: 'Gradient, crisp rim & tinted specular (default).' },
  { id: 'jelly', name: 'Jelly', labelAr: 'جيلي', description: 'Soft inner glow with a bright crown highlight.' },
  { id: 'putty', name: 'Putty', labelAr: 'معجون', description: 'Matte, textured & quiet for low-stimulation days.' },
];

export const ORB_PALETTES = [
  {
    id: 'plum',
    name: 'Plum',
    labelAr: 'برقوقي',
    base: 'var(--orb-pal-plum-base)',
    deep: 'var(--orb-pal-plum-deep)',
    light: 'var(--orb-pal-plum-light)',
    specular: 'var(--orb-pal-plum-specular)',
  },
  {
    id: 'amber',
    name: 'Amber',
    labelAr: 'كهرماني',
    base: 'var(--orb-pal-amber-base)',
    deep: 'var(--orb-pal-amber-deep)',
    light: 'var(--orb-pal-amber-light)',
    specular: 'var(--orb-pal-amber-specular)',
  },
  {
    id: 'sage',
    name: 'Sage',
    labelAr: 'مرمية',
    base: 'var(--orb-pal-sage-base)',
    deep: 'var(--orb-pal-sage-deep)',
    light: 'var(--orb-pal-sage-light)',
    specular: 'var(--orb-pal-sage-specular)',
  },
  {
    id: 'rose',
    name: 'Rose',
    labelAr: 'وردي',
    base: 'var(--orb-pal-rose-base)',
    deep: 'var(--orb-pal-rose-deep)',
    light: 'var(--orb-pal-rose-light)',
    specular: 'var(--orb-pal-rose-specular)',
  },
];

// Flow 8 §2A #8: stored theme ID is 'purple-white' with display label 'Purple & White'.
export const THEMES = [
  {
    id: 'purple-white',
    name: 'Purple & White',
    cost: 0,
    accent: 'var(--swatch-purple)',
    dim: 'var(--color-soft-bg)',
    'overlay-rgb': '34, 29, 25',
  },
  {
    id: 'default',
    name: 'Material Dark',
    cost: 0,
    accent: 'var(--swatch-dark)',
    dim: 'var(--accent-dim)',
    'overlay-rgb': '255, 255, 255',
  },
  {
    id: 'calmed-light',
    name: 'Clean Light',
    cost: 0,
    accent: 'var(--swatch-light)',
    dim: 'var(--color-soft-bg)',
    'overlay-rgb': '34, 29, 25',
  },
  {
    id: 'ocean',
    name: 'Ocean Breeze',
    cost: 500,
    accent: 'var(--swatch-ocean)',
    dim: 'var(--accent-dim)',
    'overlay-rgb': '255, 255, 255',
  },
  {
    id: 'sunset',
    name: 'Sunset Flare',
    cost: 1500,
    accent: 'var(--swatch-sunset)',
    dim: 'var(--accent-dim)',
    'overlay-rgb': '255, 255, 255',
  },
  {
    id: 'cyber',
    name: 'Neon Cyberpunk',
    cost: 3000,
    accent: 'var(--swatch-cyber)',
    dim: 'var(--accent-dim)',
    'overlay-rgb': '255, 255, 255',
  },
  {
    id: 'gold',
    name: 'Midnight Gold',
    cost: 10000,
    accent: 'var(--swatch-gold)',
    dim: 'var(--accent-dim)',
    'overlay-rgb': '255, 255, 255',
  },
];

export function normalizeThemeId(themeId) {
  if (!themeId || themeId === 'paper-v12') return 'purple-white';
  return THEMES.some(t => t.id === themeId) ? themeId : 'purple-white';
}

export function applyTheme(themeId) {
  const id = normalizeThemeId(themeId);
  const theme = THEMES.find(t => t.id === id) || THEMES[0];
  document.documentElement.setAttribute('data-theme', theme.id);
}

export function getActiveThemeId() {
  try {
    const stored = localStorage.getItem('dopapal_active_theme_v3');
    const normalized = normalizeThemeId(stored);
    if (stored === 'paper-v12') {
      try { localStorage.setItem('dopapal_active_theme_v3', normalized); } catch {}
    }
    return normalized;
  } catch {
    return 'purple-white';
  }
}

export function getStoredOrbMaterial() {
  try {
    const val = localStorage.getItem('dopapal_orb_material');
    return ORB_MATERIALS.some(m => m.id === val) ? val : 'jelly';
  } catch {
    return 'jelly';
  }
}

export function getStoredOrbPalette() {
  try {
    const val = localStorage.getItem('dopapal_orb_palette');
    return ORB_PALETTES.some(p => p.id === val) ? val : 'plum';
  } catch {
    return 'plum';
  }
}

export const TEXT_SIZES = [
  { id: 'compact', name: 'Compact', description: 'Tighter type scale for more on screen.' },
  { id: 'standard', name: 'Standard', description: 'Balanced default scale.' },
  { id: 'large', name: 'Large', description: 'Easier scanning with larger type.' },
  { id: 'xlarge', name: 'Extra large', description: 'Maximum readability across every panel.' },
];

export function getStoredTextSize() {
  try {
    const val = localStorage.getItem('dopapal_text_size');
    return TEXT_SIZES.some(s => s.id === val) ? val : 'standard';
  } catch {
    return 'standard';
  }
}

export function getStoredReducedMotion() {
  try {
    const stored = localStorage.getItem('dopapal_reduced_motion');
    if (stored !== null) return stored === '1';
    return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}
