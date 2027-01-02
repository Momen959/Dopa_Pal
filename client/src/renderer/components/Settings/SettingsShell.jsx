import React from 'react';
import './Settings.css';

export function isolateLtr(value) {
  return `\u2066\u200E${String(value)}\u200E\u2069`;
}

export const SETTINGS_CATEGORIES = [
  { id: 'appearance', titleKey: 'settings.catAppearance', descKey: 'settings.catAppearanceDesc' },
  { id: 'account', titleKey: 'dashboard.catAccount', descKey: 'dashboard.catAccountDesc' },
  { id: 'language', titleKey: 'dashboard.catLanguage', descKey: 'dashboard.catLanguageDesc' },
  { id: 'notifications', titleKey: 'dashboard.catNotifications', descKey: 'dashboard.catNotificationsDesc' },
  { id: 'sync', titleKey: 'dashboard.catSync', descKey: 'dashboard.catSyncDesc' },
  { id: 'privacy', titleKey: 'dashboard.catPrivacy', descKey: 'dashboard.catPrivacyDesc' },
  { id: 'keys', titleKey: 'settings.catKeys', descKey: 'settings.catKeysDesc' },
];

/**
 * Shared v1.1 Settings two-column master-detail shell (14-settings screens 107-113, 125, 126).
 * Left column holds the 7 category cards + theme note; right column holds one lifted cream card.
 */
export default function SettingsShell({
  screenId,
  activeCategory = 'account',
  titleOverride,
  subOverride,
  onSelectCategory,
  t,
  dir,
  children,
}) {
  const activeMeta = SETTINGS_CATEGORIES.find((c) => c.id === activeCategory) || SETTINGS_CATEGORIES[0];
  const heading = titleOverride || t(activeMeta.titleKey);
  const subText = subOverride || t(activeMeta.descKey);

  return (
    <div className="dp-set-shell-page" dir={dir} data-screen={screenId}>
      <header className="dp-set-shell-header">
        <span className="dp-set-shell-kicker">{t('settings.title')}</span>
        <h1 className="dp-set-shell-title">{heading}</h1>
        <p className="dp-set-shell-sub">{subText}</p>
      </header>

      <div className="dp-set-shell-columns">
        <aside className="dp-set-cat-col" aria-label={t('settings.title')}>
          <div className="dp-set-cat-list" role="tablist" aria-orientation="vertical">
            {SETTINGS_CATEGORIES.map((cat) => {
              const active = cat.id === activeCategory;
              return (
                <button
                  key={cat.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-set-cat={cat.id}
                  className={`dp-set-cat-card${active ? ' is-active' : ''}`}
                  onClick={() => onSelectCategory && onSelectCategory(cat.id)}
                >
                  <span className="dp-set-cat-title">{t(cat.titleKey)}</span>
                  <span className="dp-set-cat-desc">{t(cat.descKey)}</span>
                </button>
              );
            })}
          </div>
          <p className="dp-set-rail-note">{t('settings.railThemeNote')}</p>
        </aside>

        <section className="dp-set-detail-panel" aria-label={heading}>
          {children}
        </section>
      </div>
    </div>
  );
}
