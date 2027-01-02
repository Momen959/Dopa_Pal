import React from 'react';
import SettingsShell, { isolateLtr } from './SettingsShell';

/**
 * 108-settings-language-b
 * 3-column 11-language grid, spoken/voice language pills, and language chooser CTA.
 */
export function SettingsLanguageSurface({
  activeLang = 'en',
  activeSpokenLang = 'en',
  languageOptions = [], // [{ code, title, coverageText, dir }]
  spokenOptions = [], // [{ code, label }]
  onSelectLanguage,
  onSelectSpokenLanguage,
  onOpenLanguageChooser,
  onSelectCategory,
  t,
  dir,
}) {
  return (
    <SettingsShell
      screenId="108-settings-language"
      activeCategory="language"
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('settings.yourLanguageEyebrow')}</span>
        <p className="dp-set-pane-sub">{t('settings.yourLanguageSub')}</p>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.textLanguageSection')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-lang-grid">
          {languageOptions.map((opt) => {
            const selected = opt.code === activeLang;
            return (
              <button
                key={opt.code}
                type="button"
                data-set-lang={opt.code}
                aria-pressed={selected}
                className={`dp-set-lang-tile${selected ? ' is-selected' : ''}`}
                onClick={() => onSelectLanguage && onSelectLanguage(opt.code)}
              >
                <span className="dp-set-lang-title" dir="auto">{opt.title}</span>
                <span className="dp-set-lang-cov">{opt.coverageText}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.spokenLanguageLabel')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-spoken-row">
          {spokenOptions.map((sp) => {
            const active = sp.code === activeSpokenLang;
            return (
              <button
                key={sp.code}
                type="button"
                data-set-spoken={sp.code}
                aria-pressed={active}
                className={`dp-set-spoken-pill${active ? ' is-active' : ''}`}
                onClick={() => onSelectSpokenLanguage && onSelectSpokenLanguage(sp.code)}
              >
                {sp.label}
              </button>
            );
          })}
        </div>

        <p className="dp-set-pane-caption">{t('settings.voiceNotesCaption')}</p>

        <div className="dp-set-signout-row">
          <button
            type="button"
            className="dp-set-soft-pill-btn"
            data-set-action="choose-another-lang"
            onClick={onOpenLanguageChooser}
          >
            {t('settings.chooseAnotherLang')}
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 108-settings-profile-b & 108-settings-profile-exported-b
 * Transparent recorded profile facets (Stated / Observed) + Export profile JSON feedback.
 */
export function SettingsProfileSurface({
  screenId,
  facets = [], // [{ id, label, value, ltrValue, sourceKind: 'stated'|'observed'|'' }]
  exportedReceipt = null, // { sizeLabel: '4 KB', filename: 'profile-momen-2026-12-29.json' } | null
  exportBusy = false,
  onViewProfile,
  onExportProfile,
  onSwitchToAccount,
  onSelectCategory,
  t,
  dir,
}) {
  const isExported = Boolean(exportedReceipt);
  const resolvedScreenId = screenId || (isExported ? '108-settings-profile-exported' : '108-settings-profile');

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="account"
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head-row">
        <div className="dp-set-pane-head">
          <span className="dp-set-eyebrow">{t('settings.yourProfileEyebrow')}</span>
          <p className="dp-set-pane-sub">{t('settings.yourProfileSub')}</p>
        </div>
        {onSwitchToAccount ? (
          <button type="button" className="dp-set-sub-link" onClick={onSwitchToAccount}>
            {t('settings.subTabAccount')}
          </button>
        ) : null}
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.whatIsRecordedSection')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-facet-list">
          {facets.map((f) => {
            const sourceLabel =
              f.sourceKind === 'stated'
                ? t('settings.sourceStated')
                : f.sourceKind === 'observed'
                  ? t('settings.sourceObserved')
                  : f.sourceLabel || '';
            return (
              <div key={f.id} className="dp-set-facet-row" data-set-facet={f.id}>
                <span className="dp-set-facet-label">{f.label}</span>
                <span className={`dp-set-facet-val${f.muted ? ' is-muted' : ''}`} dir="auto">
                  {f.ltrValue ? isolateLtr(f.value) : f.value}
                </span>
                {sourceLabel ? (
                  <span className="dp-set-source-pill">{sourceLabel}</span>
                ) : (
                  <span className="dp-set-source-spacer" aria-hidden="true" />
                )}
              </div>
            );
          })}
        </div>

        <p className="dp-set-pane-caption">{t('settings.profileProvisionalCaption')}</p>

        <div className="dp-set-profile-actions">
          <button
            type="button"
            className="dp-set-soft-pill-btn dp-set-soft-pill-btn--sm"
            data-set-action="view-profile"
            onClick={onViewProfile}
          >
            {t('settings.viewProfileBtn')}
          </button>

          <button
            type="button"
            className="dp-set-cta-pill"
            data-set-action="export-profile"
            disabled={exportBusy}
            onClick={onExportProfile}
          >
            {isExported
              ? t('settings.exportedSize', { size: exportedReceipt.sizeLabel })
              : exportBusy
                ? t('settings.exporting')
                : t('settings.exportProfile')}
          </button>
        </div>

        {isExported ? (
          <p className="dp-set-export-caption" role="status">
            {t('settings.savedToDownloads', { filename: isolateLtr(exportedReceipt.filename) })}
          </p>
        ) : null}
      </div>
    </SettingsShell>
  );
}
