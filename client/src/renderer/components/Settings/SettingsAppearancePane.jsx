import React from 'react';
import SettingsShell from './SettingsShell';
import DopaPalOrb from '../Orb/DopaPalOrb';

const MATERIAL_CARDS = [
  { id: 'gummy', name: 'Gummy', descKey: 'settings.matGummyDesc' },
  { id: 'jelly', name: 'Jelly', descKey: 'settings.matJellyDesc' },
  { id: 'putty', name: 'Putty', descKey: 'settings.matPuttyDesc' },
];

const PALETTE_CARDS = [
  { id: 'amber', name: 'Amber', subKey: 'settings.palAmberSub', swatchVar: 'var(--orb-pal-amber-base)' },
  { id: 'plum', name: 'Plum', subKey: 'settings.palPlumSub', swatchVar: 'var(--orb-pal-plum-base)' },
  { id: 'sage', name: 'Sage', subKey: 'settings.palSageSub', swatchVar: 'var(--orb-pal-sage-base)' },
  { id: 'rose', name: 'Rose', subKey: 'settings.palRoseSub', swatchVar: 'var(--orb-pal-rose-base)' },
];

const THEME_CARDS = [
  {
    id: 'handmade',
    titleKey: 'settings.themeHandmade',
    pairKey: 'settings.themePairHandmade',
    previewClass: 'dp-set-mini--handmade',
  },
  {
    id: 'toy',
    titleKey: 'settings.themeToy',
    pairKey: 'settings.themePairToy',
    previewClass: 'dp-set-mini--toy',
  },
  {
    id: 'poster',
    titleKey: 'settings.themePoster',
    pairKey: 'settings.themePairPoster',
    previewClass: 'dp-set-mini--poster',
  },
  {
    id: 'diorama',
    titleKey: 'settings.themeDiorama',
    pairKey: 'settings.themePairDiorama',
    previewClass: 'dp-set-mini--diorama',
  },
];

const TEXT_SIZE_CHIPS = [
  { id: 'compact', short: 'S' },
  { id: 'standard', short: 'M' },
  { id: 'large', short: 'L' },
  { id: 'xlarge', short: 'XL' },
];

/**
 * 109-settings-appearance-orb-b & 109-settings-appearance-orb-jelly-sage-b
 * Two independent axes (Material x Palette) with real <DopaPalOrb /> live preview.
 */
export function SettingsAppearanceOrbSurface({
  screenId,
  orbMaterial = 'gummy',
  orbPalette = 'plum',
  followsApp = true,
  reducedMotion = false,
  onSelectMaterial,
  onSelectPalette,
  onToggleFollowsApp,
  onResetDefault,
  onSwitchToThemes,
  onSelectCategory,
  t,
  dir,
}) {
  const isJellySage = orbMaterial === 'jelly' && orbPalette === 'sage';
  const resolvedScreenId =
    screenId || (isJellySage ? '109-settings-appearance-orb-jelly-sage' : '109-settings-appearance-orb');

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="appearance"
      subOverride={t('settings.appearanceOrbSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('settings.yourOrbEyebrow')}</span>
          <p className="dp-set-pane-sub">{t('settings.yourOrbSub')}</p>
        </div>
        {onSwitchToThemes ? (
          <button type="button" className="dp-set-sub-link" onClick={onSwitchToThemes}>
            {t('settings.subTabTheme')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-orb-stage-card">
        <span className="dp-set-eyebrow">{t('settings.livePreview')}</span>
        <div className="dp-set-orb-stage-row">
          <div className="dp-set-orb-stage-figure" data-orb-mat={orbMaterial} data-orb-pal={orbPalette}>
            <DopaPalOrb
              state="idle"
              material={orbMaterial}
              paletteId={orbPalette}
              size={60}
              reducedMotion={reducedMotion}
            />
          </div>
          <div className="dp-set-orb-stage-copy">
            <strong className="dp-set-orb-stage-line">{t('settings.orbPreviewLine')}</strong>
            <span className="dp-set-orb-stage-sub">{t('settings.orbPreviewFollows')}</span>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={followsApp}
            aria-label={t('settings.orbPreviewFollows')}
            data-set-action="toggle-orb-follows"
            className={`dp-set-capsule-switch${followsApp ? ' is-on' : ''}`}
            onClick={() => onToggleFollowsApp && onToggleFollowsApp(!followsApp)}
          >
            <span className="dp-set-capsule-knob" />
          </button>
        </div>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.materialLabel')}</span>
        <div className="dp-set-hairline" />
        <div className="dp-set-mat-grid">
          {MATERIAL_CARDS.map((mat) => {
            const active = mat.id === orbMaterial;
            return (
              <button
                key={mat.id}
                type="button"
                data-set-material={mat.id}
                aria-pressed={active}
                className={`dp-set-axis-card${active ? ' is-selected' : ''}`}
                onClick={() => onSelectMaterial && onSelectMaterial(mat.id)}
              >
                <div className="dp-set-axis-top">
                  <span className="dp-set-axis-title">{mat.name}</span>
                  {active ? <span className="dp-set-axis-dot" aria-hidden="true" /> : null}
                </div>
                <span className="dp-set-axis-sub">{t(mat.descKey)}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.paletteLabel')}</span>
        <div className="dp-set-hairline" />
        <div className="dp-set-pal-grid">
          {PALETTE_CARDS.map((pal) => {
            const active = pal.id === orbPalette;
            return (
              <button
                key={pal.id}
                type="button"
                data-set-palette={pal.id}
                aria-pressed={active}
                className={`dp-set-axis-card dp-set-axis-card--pal${active ? ' is-selected' : ''}`}
                onClick={() => onSelectPalette && onSelectPalette(pal.id)}
              >
                <div className="dp-set-pal-head">
                  <span className="dp-set-pal-swatch" style={{ background: pal.swatchVar }} aria-hidden="true" />
                  <span className="dp-set-axis-title">{pal.name}</span>
                </div>
                <span className="dp-set-axis-sub">{t(pal.subKey)}</span>
              </button>
            );
          })}
        </div>

        <div className="dp-set-signout-row">
          <button
            type="button"
            className="dp-set-soft-pill-btn dp-set-soft-pill-btn--sm"
            data-set-action="reset-orb"
            onClick={onResetDefault}
          >
            {t('settings.resetToDefault')}
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 109-settings-appearance-theme-b & 109-settings-appearance-theme-toy-b
 * 2x2 theme cards with mini Today preview, S/M/L/XL text size row, and Reduce motion toggle.
 */
export function SettingsAppearanceThemeSurface({
  screenId,
  activeThemeKey = 'handmade', // 'handmade' | 'toy' | 'poster' | 'diorama'
  textSize = 'standard', // 'compact' | 'standard' | 'large' | 'xlarge'
  reducedMotion = false,
  onSelectTheme,
  onSelectTextSize,
  onToggleReducedMotion,
  onSwitchToOrb,
  onSelectCategory,
  t,
  dir,
}) {
  const resolvedScreenId =
    screenId ||
    (activeThemeKey === 'toy' ? '109-settings-appearance-theme-toy' : '109-settings-appearance-theme');

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="appearance"
      subOverride={t('settings.appearanceThemeSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('settings.loadingEyebrow')}</span>
          <p className="dp-set-pane-sub">{t('settings.yourThemeSub')}</p>
        </div>
        {onSwitchToOrb ? (
          <button type="button" className="dp-set-sub-link" onClick={onSwitchToOrb}>
            {t('settings.subTabOrb')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-theme-grid">
        {THEME_CARDS.map((card) => {
          const inUse = card.id === activeThemeKey;
          return (
            <button
              key={card.id}
              type="button"
              data-set-theme={card.id}
              aria-pressed={inUse}
              className={`dp-set-theme-card${inUse ? ' is-selected' : ''}`}
              onClick={() => onSelectTheme && onSelectTheme(card.id)}
            >
              <div className={`dp-set-mini-preview ${card.previewClass}`}>
                <span className="dp-set-mini-eyebrow">{t('day.today')}</span>
                <span className="dp-set-mini-title">{t('day.today')}</span>
                <span className="dp-set-mini-row">{t('settings.previewRow1')}</span>
                <span className="dp-set-mini-row">{t('settings.previewRow2')}</span>
              </div>

              <div className="dp-set-theme-foot">
                <div className="dp-set-theme-copy">
                  <span className="dp-set-theme-name">{t(card.titleKey)}</span>
                  <span className="dp-set-theme-pair">{t(card.pairKey)}</span>
                </div>
                {inUse ? <span className="dp-set-inuse-pill">{t('settings.inUseBadge')}</span> : null}
              </div>
            </button>
          );
        })}
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.textSize')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-size-row">
          {TEXT_SIZE_CHIPS.map((sz) => {
            const selected = sz.id === textSize;
            return (
              <button
                key={sz.id}
                type="button"
                data-set-size={sz.id}
                aria-pressed={selected}
                className={`dp-set-size-chip${selected ? ' is-selected' : ''}`}
                onClick={() => onSelectTextSize && onSelectTextSize(sz.id)}
              >
                {sz.short}
              </button>
            );
          })}
        </div>

        <div className="dp-set-motion-strip">
          <strong className="dp-set-motion-title">{t('settings.reduceMotion')}</strong>
          <span className="dp-set-motion-desc">{t('settings.reduceMotionDesc')}</span>
          <button
            type="button"
            role="switch"
            aria-checked={reducedMotion}
            aria-label={t('settings.reduceMotion')}
            data-set-action="toggle-reduce-motion"
            className={`dp-set-capsule-switch${reducedMotion ? ' is-on' : ''}`}
            onClick={() => onToggleReducedMotion && onToggleReducedMotion(!reducedMotion)}
          >
            <span className="dp-set-capsule-knob" />
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}
