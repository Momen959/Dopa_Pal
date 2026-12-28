import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../services/api';
import {
  THEMES,
  ORB_MATERIALS,
  ORB_PALETTES,
  TEXT_SIZES,
  applyTheme,
  getActiveThemeId,
  getStoredOrbMaterial,
  getStoredOrbPalette,
  getStoredTextSize,
  getStoredReducedMotion,
} from '../themes';

const ThemeContext = createContext();

/**
 * Flow 11 (FR-SET-03, FR-SET-05, AC-SET-02):
 * Hydrates and persists appearance settings (`theme`, `orb_material`, `orb_palette`,
 * `text_size`, `reduce_motion`) against `/api/v1/settings` so changes apply immediately
 * without restart and carry across devices / sessions.
 */
export function ThemeProvider({ children }) {
  const [themeId, setThemeId] = useState(() => getActiveThemeId());
  const [orbMaterial, setOrbMaterialState] = useState(() => getStoredOrbMaterial());
  const [orbPalette, setOrbPaletteState] = useState(() => getStoredOrbPalette());
  const [textSize, setTextSizeState] = useState(() => getStoredTextSize());
  const [reducedMotion, setReducedMotionState] = useState(() => getStoredReducedMotion());

  const activeTheme = THEMES.find(t => t.id === themeId) || THEMES[0];
  const activePalette = ORB_PALETTES.find(p => p.id === orbPalette) || ORB_PALETTES[0];

  useEffect(() => {
    applyTheme(themeId);
  }, [themeId]);

  useEffect(() => {
    document.documentElement.setAttribute('data-orb-material', orbMaterial);
    document.documentElement.setAttribute('data-orb-palette', orbPalette);
    document.documentElement.setAttribute('data-text-size', textSize);
    document.documentElement.setAttribute('data-reduced-motion', reducedMotion ? '1' : '0');
    const rootStyle = document.documentElement.style;
    rootStyle.setProperty('--orb-base', activePalette.base);
    rootStyle.setProperty('--orb-deep', activePalette.deep);
    rootStyle.setProperty('--orb-light', activePalette.light);
    rootStyle.setProperty('--orb-specular', activePalette.specular);
  }, [orbMaterial, orbPalette, textSize, reducedMotion, activePalette]);

  useEffect(() => {
    const onStorage = (e) => {
      if (e.key === 'dopapal_active_theme_v3' && e.newValue && THEMES.some(t => t.id === e.newValue)) {
        setThemeId(e.newValue);
      } else if (e.key === 'dopapal_orb_material' && e.newValue && ORB_MATERIALS.some(m => m.id === e.newValue)) {
        setOrbMaterialState(e.newValue);
      } else if (e.key === 'dopapal_orb_palette' && e.newValue && ORB_PALETTES.some(p => p.id === e.newValue)) {
        setOrbPaletteState(e.newValue);
      } else if (e.key === 'dopapal_text_size' && e.newValue && TEXT_SIZES.some(s => s.id === e.newValue)) {
        setTextSizeState(e.newValue);
      } else if (e.key === 'dopapal_reduced_motion' && e.newValue !== null) {
        setReducedMotionState(e.newValue === '1');
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const hydrateAppearance = useCallback((appearance, fallbackTheme) => {
    const nextTheme = appearance?.theme || fallbackTheme;
    if (nextTheme && THEMES.some(t => t.id === nextTheme)) {
      setThemeId(nextTheme);
      try { localStorage.setItem('dopapal_active_theme_v3', nextTheme); } catch {}
    }
    if (appearance?.orb_material && ORB_MATERIALS.some(m => m.id === appearance.orb_material)) {
      setOrbMaterialState(appearance.orb_material);
      try { localStorage.setItem('dopapal_orb_material', appearance.orb_material); } catch {}
    }
    if (appearance?.orb_palette && ORB_PALETTES.some(p => p.id === appearance.orb_palette)) {
      setOrbPaletteState(appearance.orb_palette);
      try { localStorage.setItem('dopapal_orb_palette', appearance.orb_palette); } catch {}
    }
    if (appearance?.text_size && TEXT_SIZES.some(s => s.id === appearance.text_size)) {
      setTextSizeState(appearance.text_size);
      try { localStorage.setItem('dopapal_text_size', appearance.text_size); } catch {}
    }
    if (typeof appearance?.reduce_motion === 'boolean') {
      setReducedMotionState(appearance.reduce_motion);
      try { localStorage.setItem('dopapal_reduced_motion', appearance.reduce_motion ? '1' : '0'); } catch {}
    }
  }, []);

  useEffect(() => {
    api.getSettings()
      .then(data => {
        hydrateAppearance(data?.appearance, data?.theme);
      })
      .catch(() => {
        // Offline/local fallback silently uses cached localStorage values
      });
  }, [hydrateAppearance]);

  const changeTheme = useCallback(async (newThemeId) => {
    if (!THEMES.some(t => t.id === newThemeId)) return;
    setThemeId(newThemeId);
    try { localStorage.setItem('dopapal_active_theme_v3', newThemeId); } catch {}
    applyTheme(newThemeId);
    try {
      await api.updateSettings({ theme: newThemeId });
    } catch (e) {
      console.warn('Could not persist theme to backend:', e);
    }
  }, []);

  const setOrbMaterial = useCallback(async (materialId) => {
    if (!ORB_MATERIALS.some(m => m.id === materialId)) return;
    setOrbMaterialState(materialId);
    try { localStorage.setItem('dopapal_orb_material', materialId); } catch {}
    try {
      await api.updateSettings({ orb_material: materialId });
    } catch (e) {
      console.warn('Could not persist orb_material to backend:', e);
    }
  }, []);

  const setOrbPalette = useCallback(async (paletteId) => {
    if (!ORB_PALETTES.some(p => p.id === paletteId)) return;
    setOrbPaletteState(paletteId);
    try { localStorage.setItem('dopapal_orb_palette', paletteId); } catch {}
    try {
      await api.updateSettings({ orb_palette: paletteId });
    } catch (e) {
      console.warn('Could not persist orb_palette to backend:', e);
    }
  }, []);

  const setTextSize = useCallback(async (sizeId) => {
    if (!TEXT_SIZES.some(s => s.id === sizeId)) return;
    setTextSizeState(sizeId);
    try { localStorage.setItem('dopapal_text_size', sizeId); } catch {}
    try {
      await api.updateSettings({ text_size: sizeId });
    } catch (e) {
      console.warn('Could not persist text_size to backend:', e);
    }
  }, []);

  const setReducedMotion = useCallback(async (enabled) => {
    const val = Boolean(enabled);
    setReducedMotionState(val);
    try { localStorage.setItem('dopapal_reduced_motion', val ? '1' : '0'); } catch {}
    try {
      await api.updateSettings({ reduce_motion: val });
    } catch (e) {
      console.warn('Could not persist reduce_motion to backend:', e);
    }
  }, []);

  const toggleTheme = useCallback(() => {
    changeTheme(themeId === 'paper-v12' ? 'default' : 'paper-v12');
  }, [themeId, changeTheme]);

  return (
    <ThemeContext.Provider
      value={{
        theme: activeTheme,
        changeTheme,
        toggleTheme,
        orbMaterial,
        orbPalette,
        activePalette,
        textSize,
        reducedMotion,
        setOrbMaterial,
        setOrbPalette,
        setTextSize,
        setReducedMotion,
        hydrateAppearance,
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error('useTheme must be used inside <ThemeProvider>');
  return ctx;
}
