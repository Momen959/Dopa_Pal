import React from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import BrandMark from '../Bubble/BrandMark';
import './AppShell.css';

export { BrandMark };

/**
 * Hand-drawn 8-spoke Settings cog copied verbatim from 4-today/37-today-b.svg
 * (Section 5 #10: 1.3–1.5 stroke widths, round caps, never substituted from an icon font).
 */
export function SettingsCogIcon() {
  return (
    <svg width="20" height="20" viewBox="-10 -10 20 20" aria-hidden="true" focusable="false">
      <circle r="4.40" fill="none" stroke="currentColor" strokeWidth="1.30" />
      <line x1="6.20" y1="0.00" x2="8.20" y2="0.00" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="4.38" y1="4.38" x2="5.80" y2="5.80" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="0.00" y1="6.20" x2="0.00" y2="8.20" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="-4.38" y1="4.38" x2="-5.80" y2="5.80" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="-6.20" y1="0.00" x2="-8.20" y2="0.00" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="-4.38" y1="-4.38" x2="-5.80" y2="-5.80" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="0.00" y1="-6.20" x2="0.00" y2="-8.20" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <line x1="4.38" y1="-4.38" x2="5.80" y2="-5.80" stroke="currentColor" strokeWidth="1.50" strokeLinecap="round" />
      <circle r="1.40" fill="currentColor" />
    </svg>
  );
}

const NAV_ITEMS = [
  { id: 'home', labelKey: 'nav.today' },
  { id: 'tasks', labelKey: 'nav.tasks' },
  { id: 'week', labelKey: 'nav.week' },
  { id: 'habits', labelKey: 'nav.habits' },
  { id: 'vault', labelKey: 'nav.vault' },
  { id: 'audio-lab', labelKey: 'nav.audioLab' },
  { id: 'shop', labelKey: 'nav.shop' },
];

export default function AppRail({
  activeTab,
  onSelectTab,
  userName,
  accountSub,
}) {
  const { t } = useLanguage();

  // Map secondary views (assistant, proposals, sync-queue, focus-orb) back to Today highlight
  // when none of the 7 primary items or settings/profile is selected.
  const primaryActive = NAV_ITEMS.some(item => item.id === activeTab)
    ? activeTab
    : (activeTab === 'settings' || activeTab === 'profile' || activeTab === 'account')
      ? null
      : 'home';

  return (
    <aside className="dp-rail" aria-label={t('nav.menu')}>
      <div className="dp-rail-brand">
        <BrandMark size={14} className="dp-rail-mark" />
        <span className="dp-rail-wordmark">DopaPal</span>
      </div>

      <nav className="dp-rail-nav" aria-label={t('nav.menu')}>
        {NAV_ITEMS.map(({ id, labelKey }) => {
          const isActive = primaryActive === id;
          return (
            <button
              key={id}
              type="button"
              className={`dp-rail-item${isActive ? ' is-active' : ''}`}
              aria-current={isActive ? 'page' : undefined}
              onClick={() => onSelectTab(id)}
            >
              {t(labelKey)}
            </button>
          );
        })}
      </nav>

      <div className="dp-rail-footer">
        <button
          type="button"
          className="dp-rail-account"
          onClick={() => onSelectTab('profile')}
          aria-label={t('nav.profile')}
        >
          <span className="dp-rail-avatar" aria-hidden="true" />
          <span className="dp-rail-account-text">
            <span className="dp-rail-name" dir="auto">{userName || 'DopaPal'}</span>
            <span className="dp-rail-sub">{accountSub || t('nav.personalAccount')}</span>
          </span>
        </button>

        <button
          type="button"
          className={`dp-rail-cog-btn${activeTab === 'settings' ? ' is-active' : ''}`}
          onClick={() => onSelectTab('settings')}
          aria-label={t('nav.settings')}
          title={t('nav.settings')}
        >
          <SettingsCogIcon />
        </button>
      </div>
    </aside>
  );
}
