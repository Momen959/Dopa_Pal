import React from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './AppShell.css';

/**
 * Scaled 20-unit brand mark from 4-today/37-today-b.svg (Section 1 & 2):
 * Eye arcs scaled to 1.00, mouth scaled to 0.95, body fill var(--color-mark-body),
 * face stroke var(--color-mark-face). Zero hex literals.
 */
export function BrandMark({ className = 'dp-rail-mark' }) {
  return (
    <svg
      className={className}
      viewBox="29 25 22 22"
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="40.00"
        cy="45.60"
        r="7.20"
        fill="var(--color-mark-shadow)"
        opacity="0.30"
      />
      <path
        d="M50.24 36.00 L50.14 37.33 L49.80 38.62 L49.26 39.84 L48.61 40.97 L47.86 42.03 L47.03 43.03 L46.09 43.93 L45.00 44.67 L43.81 45.19 L42.55 45.52 L41.28 45.69 L40.00 45.77 L38.71 45.78 L37.41 45.67 L36.11 45.39 L34.88 44.88 L33.75 44.14 L32.77 43.23 L31.94 42.18 L31.27 41.04 L30.77 39.82 L30.44 38.56 L30.27 37.28 L30.24 36.00 L30.31 34.72 L30.48 33.45 L30.79 32.18 L31.29 30.97 L32.00 29.86 L32.89 28.89 L33.91 28.07 L35.00 27.35 L36.15 26.72 L37.37 26.20 L38.66 25.86 L40.00 25.77 L41.32 25.95 L42.58 26.35 L43.77 26.91 L44.88 27.56 L45.93 28.28 L46.91 29.09 L47.81 30.01 L48.59 31.04 L49.25 32.17 L49.76 33.39 L50.10 34.67 L50.24 36.00 Z"
        fill="var(--color-mark-body)"
      />
      <ellipse
        cx="36.60"
        cy="31.80"
        rx="2.80"
        ry="1.70"
        fill="var(--color-mark-specular)"
        opacity="0.45"
        transform="rotate(-24 36.60 31.80)"
      />
      <g>
        <path
          d="M35.40 36.30 Q36.70 34.85 38.00 36.30"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="1.00"
          strokeLinecap="round"
        />
        <path
          d="M42.00 36.30 Q43.30 34.85 44.60 36.30"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="1.00"
          strokeLinecap="round"
        />
        <path
          d="M37.55 38.60 Q40.00 40.65 42.45 38.60"
          fill="none"
          stroke="var(--color-mark-face)"
          strokeWidth="0.95"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}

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
        <BrandMark />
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
