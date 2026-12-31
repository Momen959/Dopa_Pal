import React, { useState, useEffect, useRef } from 'react';
import './Dashboard.css';
import api from '../../services/api';
import { connectDopaPalSocket, playOrbTtsPayload } from '../../services/wsClient';
import { useLanguage } from '../../contexts/LanguageContext';
import { THEMES, ORB_MATERIALS, ORB_PALETTES } from '../../themes';
import { useTheme } from '../../contexts/ThemeContext';
import { createAudioPlayer } from '../AudioLab/audioEngine';
import { MixSlot } from '../AudioLab/MixSlot';
import FocusOrbPanel from '../FocusOrb/FocusOrbPanel';
import DopaPalOrb from '../Orb/DopaPalOrb';
import LanguageOnboarding from '../Onboarding/LanguageOnboarding';
import DraftCard from '../DraftCard/DraftCard';
import TodayView from '../Day/TodayView';
import SyncQueueView from '../SyncQueue/SyncQueueView';
import ProposalCard from '../Assistant/ProposalCard';
import PendingProposalsView from '../Assistant/PendingProposalsView';
import SettingsView from '../Settings/SettingsView';
import TasksView from '../Tasks/TasksView';
import AppRail from '../Shell/AppRail';


/**
 * Profile Overview - UI map
 *
 * This Dashboard component renders the Profile Overview page (see project
 * screenshot). The UI is organized into three main areas reflected in this
 * file and the surrounding components:
 *
 * 1) Left Sidebar Navigation
 *    - Primary navigation icons and the bottom action icons are defined as
 *      inline SVG components above (e.g. `IconHome`, `IconTask`, `IconUser`,
 *      `IconShop`, `IconSettings`). The bottom circular brain icon represents
 *      the active Profile tab shown in the screenshot.
 *
 * 2) User Hero Card
 *    - The `USER` mock object below models the hero card contents: `name`,
 *      `email`, `avatar`, `streak`, `level`, and `xp`. In production these
 *      values come from the user API (`api`) and are rendered in the hero
 *      component at the top of the profile view.
 *
 * 3) Gamification & Task Stats Grid
 *    - The grid of stat cards (Day Streak, XP, Completed Tasks, Remaining
 *      Tasks, Themes Unlocked, Sync Connections) is represented by derived
 *      values in this file and by helper UI blocks in the JSX. These cards
 *      consume user & task state (streak, xp, completed counts, integrations)
 *      and are the authoritative source for the profile metrics shown.
 *
 * Use this block as a guide when updating the profile layout or wiring real
 * backend fields. The following sections of this file contain the mock data
 * and the icons referenced above to make it easy to find each area.
 */

/* ─── Helpers ───────────────────────────────────────────── */
const IS_ELECTRON = typeof window !== 'undefined' && !!window.electronAPI;

/* ─── API base URL for direct fetch calls (voice upload) ── */
const API_BASE_URL = typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
  ? import.meta.env.VITE_API_BASE_URL : 'http://localhost:8000/api/v1';

/* ─── Duration parser utility ────────────────────────────── */
function parseDuration(durationInput) {
  if (!durationInput || !durationInput.trim()) return 2.0;

  const input = durationInput.trim().toLowerCase();

  // Common duration patterns and their hour equivalents
  const durationPatterns = {
    '15m': 0.25,
    '15 minutes': 0.25,
    '30m': 0.5,
    '30 minutes': 0.5,
    '45m': 0.75,
    '45 minutes': 0.75,
    '1h': 1.0,
    '1 hour': 1.0,
    '2h': 2.0,
    '2 hours': 2.0,
    'half day': 4.0,
    'half-day': 4.0,
    'half a day': 4.0,
    'full day': 8.0,
    'full-day': 8.0,
    'full a day': 8.0,
    'quick': 0.5,
    'short': 1.0,
    'small': 1.0,
    'big': 6.0,
    'huge': 10.0,
    'massive': 12.0,
    'q': 0.5,
    's': 1.0,
    'b': 6.0,
    'h': 10.0,
  };

  // Check for exact matches first
  if (input in durationPatterns) {
    return durationPatterns[input];
  }

  // Parse hours pattern (e.g., "1.5 hours", "2 hours")
  const hoursMatch = input.match(/(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)/);
  if (hoursMatch) {
    return parseFloat(hoursMatch[1]);
  }

  // Parse minutes pattern (e.g., "90 minutes", "45 mins")
  const minutesMatch = input.match(/(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)/);
  if (minutesMatch) {
    return parseFloat(minutesMatch[1]) / 60.0;
  }

  // Parse number with unit (e.g., "1.5h", "90m")
  const numberMatch = input.match(/^(\d+(?:\.\d+)?)(h|m|hour|min)?$/);
  if (numberMatch) {
    const val = parseFloat(numberMatch[1]);
    const unit = numberMatch[2];
    if (unit && unit.startsWith('m')) {
      return val / 60.0;
    } else if (unit && unit.startsWith('h')) {
      return val;
    } else {
      // No unit: assume minutes if > 10, else hours
      return val > 10 ? val / 60.0 : val;
    }
  }

  // Check for fractional durations (e.g., "half hour", "quarter day")
  const fractionalPatterns = [
    { regex: /half hour/i, value: 0.5 },
    { regex: /quarter hour/i, value: 0.25 },
    { regex: /half day/i, value: 4.0 },
    { regex: /quarter day/i, value: 1.0 },
    { regex: /third day/i, value: 8.0 / 3 },
    { regex: /tenth day/i, value: 0.8 },
  ];

  for (const pattern of fractionalPatterns) {
    if (pattern.regex.test(input)) {
      return pattern.value;
    }
  }

  // If all parsing attempts fail, return default
  return 2.0;
}

/* ─── Mock data (replace with real API later) ───────────── */
const USER = {
  name: 'Anchor User',
  email: 'user@anchor.app',
  avatar: '🧠',
  streak: 7,
  level: 'Focus Apprentice',
  xp: 340,
  xpMax: 500,
};

const TASKS = [
  { id: 1, title: 'Review project proposal', due: 'Today', priority: 'high', done: false },
  { id: 2, title: 'Reply to team emails', due: 'Today', priority: 'medium', done: false },
  { id: 3, title: 'Read chapter 3 of book', due: 'Tomorrow', priority: 'low', done: false },
  { id: 4, title: 'Weekly planning session', due: 'Today', priority: 'high', done: true },
  { id: 5, title: 'Update progress tracker', due: 'This week', priority: 'medium', done: true },
];

const RECOMMEND = {
  title: 'Reply to team emails',
  reason: 'You tend to work best on communication tasks in the evening. This has been waiting 2 days.',
  energy: 'Low',
  time: '15 min',
};

/* ─── Icons ─────────────────────────────────────────────── */
const Svg = ({ children, size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    {children}
  </svg>
);
const IconHome = () => <Svg><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><polyline points="9 22 9 12 15 12 15 22" /></Svg>;
const IconMenu = () => <Svg><line x1="3" y1="12" x2="21" y2="12" /><line x1="3" y1="6" x2="21" y2="6" /><line x1="3" y1="18" x2="21" y2="18" /></Svg>;
const IconTask = () => <Svg><rect x="3" y="4" width="18" height="18" rx="2" ry="2" /><line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" /><line x1="3" y1="10" x2="21" y2="10" /></Svg>;
const IconUser = () => <Svg><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></Svg>;
const IconSparkle = () => <Svg><path d="M12 3l1.5 5.5L19 10l-5.5 1.5L12 17l-1.5-5.5L5 10l5.5-1.5z" /></Svg>;
const IconMaximize = () => <Svg><rect x="3" y="3" width="18" height="18" rx="2" ry="2" /></Svg>;
const IconClose = () => <Svg><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></Svg>;
const IconCheck = () => <Svg size={16}><polyline points="20 6 9 17 4 12" /></Svg>;
const IconEdit = () => <Svg size={16}><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" /><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" /></Svg>;
const IconTrash = () => <Svg size={16}><polyline points="3 6 5 6 21 6" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /><line x1="10" y1="11" x2="10" y2="17" /><line x1="14" y1="11" x2="14" y2="17" /></Svg>;
const IconPlus = () => <Svg><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="16" /><line x1="8" y1="12" x2="16" y2="12" /></Svg>;
const IconMinus = () => <Svg><line x1="5" y1="12" x2="19" y2="12" /></Svg>;
const IconMic = () => <Svg><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" /><path d="M19 10v2a7 7 0 0 1-14 0v-2" /><line x1="12" y1="19" x2="12" y2="22" /><line x1="8" y1="22" x2="16" y2="22" /></Svg>;
const IconBrain = () => <Svg><path d="M12 2C9.2 2 7 4.2 7 7c0 1 .2 1.9.6 2.7C5.3 10.2 3 12.6 3 15.5 3 18.5 5.5 21 8.5 21h7c3 0 5.5-2.5 5.5-5.5 0-2.9-2.3-5.3-4.6-5.8.4-.8.6-1.7.6-2.7 0-2.8-2.2-5-5-5z" /><path d="M12 7c-1.1 0-2 .9-2 2v3c0 1.1.9 2 2 2s2-.9 2-2V9c0-1.1-.9-2-2-2z" /></Svg>;
const IconKeyboard = () => <Svg><rect width="20" height="16" x="2" y="4" rx="2" ry="2" /><line x1="6" x2="6.01" y1="8" y2="8" /><line x1="10" x2="10.01" y1="8" y2="8" /><line x1="14" x2="14.01" y1="8" y2="8" /><line x1="18" x2="18.01" y1="8" y2="8" /><line x1="8" x2="16" y1="12" y2="12" /><line x1="6" x2="6.01" y1="16" y2="16" /><line x1="10" x2="10.01" y1="16" y2="16" /><line x1="14" x2="14.01" y1="16" y2="16" /><line x1="18" x2="18.01" y1="16" y2="16" /></Svg>;
const IconFire = () => <Svg><path d="M12 2c0 0-5 5-5 10a5 5 0 0 0 10 0C17 7 12 2 12 2z" /></Svg>;
const IconSettings = () => <Svg><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" /></Svg>;
const IconLink = () => <Svg><path d="M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" /><path d="M14 11a5 5 0 0 0-7.07 0l-3 3A5 5 0 0 0 11 21.07l1.71-1.71" /></Svg>;
const IconShop = () => <Svg><path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" /><path d="M3 6h18" /><path d="M16 10a4 4 0 0 1-8 0" /></Svg>;
const IconSync = () => <Svg><path d="M21 12a9 9 0 0 1-15.5 6.3L3 16" /><path d="M3 21v-5h5" /><path d="M3 12A9 9 0 0 1 18.5 5.7L21 8" /><path d="M21 3v5h-5" /></Svg>;
const IconMusic = () => <Svg><path d="M9 18V5l12-2v13" /><circle cx="6" cy="18" r="3" /><circle cx="18" cy="16" r="3" /></Svg>;
const IconOrb = () => <Svg><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="4" /></Svg>;
const IconPlay = ({ size = 16 }) => <Svg size={size}><polygon points="5 3 19 12 5 21 5 3" /></Svg>;
const IconStop = ({ size = 16 }) => <Svg size={size}><rect x="4" y="4" width="16" height="16" /></Svg>;
const IconEqualizer = ({ size = 16 }) => (
  <Svg size={size}>
    <rect x="4" y="12" width="2" height="8" rx="1" />
    <rect x="8" y="9" width="2" height="11" rx="1" />
    <rect x="12" y="6" width="2" height="14" rx="1" />
    <rect x="16" y="11" width="2" height="9" rx="1" />
    <rect x="20" y="8" width="2" height="12" rx="1" />
  </Svg>
);
const IconLock = ({ size = 16 }) => <Svg size={size}><path d="M6 11V8a6 6 0 0 1 12 0v3" /><rect x="6" y="11" width="12" height="10" rx="2" ry="2" /></Svg>;
const IconSend = () => <Svg size={18}><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></Svg>;
const IconBell = () => <Svg><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.73 21a2 2 0 0 1-3.46 0" /></Svg>;
const IconShield = () => <Svg><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></Svg>;
const IconGlobe = () => <Svg><circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" /><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" /></Svg>;
const IconMail = () => <Svg size={14}><rect x="2" y="4" width="20" height="16" rx="2" /><path d="M22 4L12 13 2 4" /></Svg>;
const IconChecklist = () => <Svg size={14}><rect x="3" y="3" width="18" height="18" rx="2" /><line x1="9" y1="9" x2="15" y2="9" /><line x1="9" y1="13" x2="15" y2="13" /><line x1="9" y1="17" x2="13" y2="17" /></Svg>;
const IconSun = () => <Svg size={16}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" /></Svg>;
const IconMoon = () => <Svg size={16}><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" /></Svg>;

/* ── Brand icons (inline SVGs using tokens.css custom properties) ── */
const GoogleLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24">
    <path fill="var(--brand-google-blue)" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.1z" />
    <path fill="var(--brand-google-green)" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
    <path fill="var(--brand-google-yellow)" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" />
    <path fill="var(--brand-google-red)" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" />
  </svg>
);
const GmailLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24">
    <path fill="var(--brand-google-red)" d="M24 5.457v13.909c0 .904-.732 1.636-1.636 1.636h-3.819V11.73L12 16.64l-6.545-4.91v9.273H1.636A1.636 1.636 0 0 1 0 19.366V5.457c0-2.023 2.309-3.178 3.927-1.964L5.455 4.9 12 9.548 18.545 4.9l1.528-1.407C21.691 2.28 24 3.434 24 5.457z" />
  </svg>
);
const CalendarLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24">
    <path fill="var(--brand-google-blue)" d="M3 3h18v18H3z" />
    <path fill="var(--brand-white)" d="M3 3h18v4H3z" />
    <path fill="var(--brand-white)" d="M3 7h18v4H3z" opacity="0" />
    <rect x="7" y="2" width="2" height="5" rx="1" fill="var(--brand-white)" />
    <rect x="15" y="2" width="2" height="5" rx="1" fill="var(--brand-white)" />
    <text x="12" y="18" textAnchor="middle" fill="var(--brand-white)" fontSize="10" fontWeight="bold" fontFamily="Arial">1</text>
  </svg>
);
const NotionLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24">
    <rect width="24" height="24" rx="4" fill="var(--brand-white)" />
    <path fill="var(--brand-black)" d="M4 5.5c0-.8.6-1.2 1.6-1.3l12.4-1c.9 0 1.4.3 1.4 1v13.6c0 .8-.6 1.3-1.5 1.4l-12.5 1c-.8 0-1.4-.3-1.4-1V5.5z" opacity="0.9" />
    <path fill="var(--brand-white)" d="M6.7 6.3l7.5-.6v11.7l-7.5.6V6.3z" />
    <path fill="var(--brand-black)" d="M10.5 7.3l4.5-.4v9.9l-4.5.4V7.3z" opacity="0.2" />
    <path fill="var(--brand-white)" d="M7.8 6.6l2.7-.2v10.5l-2.7.2V6.6z" />
  </svg>
);
const JiraLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24">
    <rect width="24" height="24" rx="4" fill="var(--brand-jira-blue)" />
    <path d="M12 4C7.58 4 4 7.58 4 12s3.58 8 8 8 8-3.58 8-8-3.58-8-8-8zm3.5 10.5l-3.5 3.5-3.5-3.5L12 11l3.5 3.5z" fill="var(--brand-white)" />
    <path d="M12 8l3.5 3.5L12 15l-3.5-3.5L12 8z" fill="var(--brand-jira-tint)" />
  </svg>
);

const TaskListLogo = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="var(--color-success-fg)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="3" width="18" height="18" rx="2" />
    <path d="M9 8h6" />
    <path d="M9 12h6" />
    <path d="M9 16h4" />
    <path d="M7 8l1 1 2-2" strokeWidth="2.5" opacity="0.7" />
  </svg>
);

const SchemaSelect = ({ label, schema, types, value, onChange, placeholder, help }) => {
  const filtered = (schema || []).filter(p => types.includes(p.type));
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      <span style={{ fontSize: 13, color: 'var(--text2)' }}>{label}</span>
      {help && <p className="d-field-help" style={{ margin: 0 }}>{help}</p>}
      {filtered.length > 0 ? (
        <select className="d-input" style={{ appearance: 'auto' }} value={value} onChange={e => onChange(e.target.value)}>
          <option value="">{placeholder || '— Select —'}</option>
          {filtered.map(p => (
            <option key={p.name} value={p.name}>{p.name} ({p.type})</option>
          ))}
        </select>
      ) : (
        <input className="d-input" value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder || 'Type column name'} />
      )}
    </label>
  );
};

/* ─── Themes Store (imported from themes.js) ─────────────── */

const SHOP_ITEMS = [
  { id: 'music-brown-noise', type: 'Music', name: 'Deep Brown Noise', cost: 0, accent: 'var(--shop-brown-noise)', description: 'Free audio: Endless, calming brown noise for deep focus.' },

  { id: 'music-lofi', type: 'Music', name: 'Lo-fi Focus Loop', cost: 800, accent: 'var(--shop-lofi)', description: 'Soft study ambience for deep work sessions.' },
  { id: 'music-rain', type: 'Music', name: 'Rain Desk', cost: 1200, accent: 'var(--shop-rain)', description: 'Gentle rain bed for the bubble and dashboard.' },
  { id: 'visual-glass', type: 'Visual', name: 'Frosted Panels', cost: 900, accent: 'var(--shop-glass)', description: 'Adds a brighter glass treatment to panels.' },
  { id: 'visual-compact', type: 'Visual', name: 'Compact Mode', cost: 600, accent: 'var(--shop-compact)', description: 'Tighter spacing for dense planning days.' },
];

const CORE_THEMES = THEMES.filter(t => t.id === 'default' || t.id === 'calmed-light');
const SHOP_THEME_SWATCHES = THEMES;
const THEME_UNLOCK_NOTES = {
  ocean: 'Unlocks at 800 XP',
  sunset: 'Unlocks at 1,500 XP',
  cyber: 'Unlocks at 3,000 XP',
  gold: 'Unlocks at 10,000 XP',
};

const INTEGRATION_PROVIDERS = [
  { id: 'google', name: 'Google', accent: 'var(--brand-google-blue)', apps: ['Tasks', 'Calendar', 'Gmail'], tokenLabel: 'OAuth access token', settingLabel: 'Account email', settingKey: 'email' },
  { id: 'notion', name: 'Notion', accent: 'var(--color-ink)', apps: ['Databases', 'Tasks'], tokenLabel: 'Integration token', settingLabel: 'Database ID', settingKey: 'database_id' },
  { id: 'jira', name: 'Jira', accent: 'var(--brand-jira-blue)', apps: ['Issues', 'Projects'], tokenLabel: 'API token', settingLabel: 'Project key', settingKey: 'project_key' },
];

/* ─── PINCH categories — single source of truth (no emojis) ── */
const PINCH_CATEGORIES = [
  { id: 'passion', label: 'Passion', color: 'var(--pinch-passion)' },
  { id: 'interest', label: 'Interest', color: 'var(--pinch-interest)' },
  { id: 'novelty', label: 'Novelty', color: 'var(--pinch-novelty)' },
  { id: 'challenge', label: 'Challenge', color: 'var(--pinch-challenge)' },
  { id: 'hurry', label: 'Hurry', color: 'var(--pinch-hurry)' },
];
const PINCH_BY_ID = Object.fromEntries(PINCH_CATEGORIES.map(c => [c.id, c]));

const getThemeLockNote = (theme) => THEME_UNLOCK_NOTES[theme.id] || `Unlocks at ${theme.cost} XP`;
const getInterestDotColor = (task) => {
  if (task.interestTag && PINCH_BY_ID[task.interestTag]) return PINCH_BY_ID[task.interestTag].color;
  if (task.priority === 'high') return 'var(--pinch-hurry)';
  if (task.priority === 'medium') return 'var(--pinch-interest)';
  if (task.priority === 'low') return 'var(--color-action)';
  return 'var(--text3)';
};
const formatVaultCaption = (task) => {
  const when = task.due ? task.due.toLowerCase() : 'recently';
  return `From ${when}: You completed ${task.title}.`;
};

const _daysUntil = (deadlineRaw) => {
  if (!deadlineRaw) return Infinity;
  const ms = new Date(deadlineRaw).getTime() - Date.now();
  return ms / 86400000;
};

/**
 * Deterministic, single-category mapping used for BOTH coloring and
 * filtering, so the two never disagree. Precedence: time pressure first,
 * then heavy lifts, then engagement, then novelty as the default.
 */
function getPinchCategory(task) {
  const score = task.pinchScore ?? 50;
  const hours = task.estimatedHours ?? 0;
  if (_daysUntil(task.deadlineRaw) <= 1) return 'hurry';
  if (hours >= 4 && score >= 60) return 'challenge';
  if (task.interestTag && score >= 70) return 'passion';
  if (task.interestTag) return 'interest';
  return 'novelty';
}

const matchesPinch = (task, filter) => filter === 'all' || getPinchCategory(task) === filter;

/* ─── PINCH category tag (colored chip, no emoji) ───────────── */
const PinchTag = ({ category }) => {
  const cat = PINCH_BY_ID[category];
  if (!cat) return null;
  return (
    <span
      className="d-pinch-tag"
      style={{
        color: cat.color,
        borderColor: `color-mix(in srgb, ${cat.color} 40%, transparent)`,
        background: `color-mix(in srgb, ${cat.color} 12%, transparent)`,
      }}
    >
      {cat.label}
    </span>
  );
};

/* ─── PINCH filter bar (data-driven, colored, no emoji) ─────── */
const PinchFilterBar = ({ value, onChange }) => (
  <div className="d-pinch-filter">
    <span className="d-pinch-filter-label">Filter by PINCH</span>
    <button
      className={`d-pinch-pill${value === 'all' ? ' active' : ''}`}
      onClick={() => onChange('all')}
    >
      All
    </button>
    {PINCH_CATEGORIES.map(cat => (
      <button
        key={cat.id}
        className={`d-pinch-pill${value === cat.id ? ' active' : ''}`}
        onClick={() => onChange(cat.id)}
        style={value === cat.id
          ? { background: `color-mix(in srgb, ${cat.color} 20%, transparent)`, borderColor: cat.color, color: 'var(--ink-primary, var(--text))' }
          : { borderColor: `color-mix(in srgb, ${cat.color} 50%, transparent)`, color: cat.color }}
      >
        {cat.label}
      </button>
    ))}
  </div>
);

/* ─── Priority badge ────────────────────────────────────── */
const PriorityBadge = ({ level }) => (
  <span className={`d-badge d-badge--${level}`}>{level.toUpperCase()}</span>
);

/* ─── Task row ──────────────────────────────────────────── */
const TaskRow = ({ task, onToggle, onDelete, onUpdateTask, onToggleSub, onUndoSub, onUpdateSub, isDeleting }) => {
  const category = getPinchCategory(task);
  const catColor = PINCH_BY_ID[category].color;
  const [isEditing, setIsEditing] = useState(false);
  const [editingSubId, setEditingSubId] = useState(null);
  const [editSubTitle, setEditSubTitle] = useState('');
  const [editTitle, setEditTitle] = useState(task.title);
  const [editPriority, setEditPriority] = useState(task.priority);
  const [editDeadline, setEditDeadline] = useState(
    task.deadlineRaw ? new Date(task.deadlineRaw).toISOString().slice(0, 16) : ''
  );
  const [editDuration, setEditDuration] = useState(task.estimatedHours ?? '');

  const handleSave = () => {
    onUpdateTask(task.id, {
      title: editTitle,
      priority: editPriority,
      deadline: editDeadline ? new Date(editDeadline).toISOString() : undefined,
      estimatedHours: editDuration !== '' ? parseFloat(editDuration) : undefined,
    });
    setIsEditing(false);
  };

  const handleCancel = () => {
    setEditTitle(task.title);
    setEditPriority(task.priority);
    setEditDeadline(task.deadlineRaw ? new Date(task.deadlineRaw).toISOString().slice(0, 16) : '');
    setEditDuration(task.estimatedHours ?? '');
    setIsEditing(false);
  };

  if (isEditing) {
    return (
      <div className="d-task d-task--editing" style={{ flexDirection: 'column', alignItems: 'stretch', gap: '10px', background: 'var(--accent-dim)', borderColor: 'var(--accent)', padding: '14px 16px' }}>
        {/* Row 1: Title + Priority */}
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <input
            type="text"
            value={editTitle}
            onChange={e => setEditTitle(e.target.value)}
            className="d-input"
            placeholder="Task title"
            style={{ flex: 1, padding: '6px 10px', fontSize: '14px', margin: 0, height: 'auto' }}
            autoFocus
            onKeyDown={(e) => { if (e.key === 'Enter') handleSave(); if (e.key === 'Escape') handleCancel(); }}
          />
          <select
            value={editPriority}
            onChange={e => setEditPriority(e.target.value)}
            className={`d-badge d-badge--${editPriority}`}
            style={{ cursor: 'pointer', outline: 'none', border: '1px solid var(--border)', padding: '4px 10px', flexShrink: 0 }}
          >
            <option style={{ color: 'black' }} value="high">HIGH</option>
            <option style={{ color: 'black' }} value="medium">MEDIUM</option>
            <option style={{ color: 'black' }} value="low">LOW</option>
          </select>
        </div>
        {/* Row 2: Deadline + Duration */}
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '3px' }}>
            <label style={{ fontSize: '11px', color: 'var(--text3)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em' }}>📅 Deadline</label>
            <input
              type="datetime-local"
              value={editDeadline}
              onChange={e => setEditDeadline(e.target.value)}
              className="d-input"
              style={{ padding: '6px 10px', fontSize: '13px', margin: 0, height: 'auto', colorScheme: 'dark' }}
            />
          </div>
          <div style={{ width: '130px', display: 'flex', flexDirection: 'column', gap: '3px' }}>
            <label style={{ fontSize: '11px', color: 'var(--text3)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em' }}>⏱️ Duration (hrs)</label>
            <input
              type="number"
              min="0.25"
              max="200"
              step="0.25"
              value={editDuration}
              onChange={e => setEditDuration(e.target.value)}
              className="d-input"
              placeholder="e.g. 2.5"
              style={{ padding: '6px 10px', fontSize: '13px', margin: 0, height: 'auto' }}
            />
          </div>
        </div>
        {/* Row 3: Actions */}
        <div style={{ display: 'flex', gap: '6px', justifyContent: 'flex-end' }}>
          <button onClick={handleSave} className="d-btn d-btn--primary" style={{ padding: '6px 16px', minWidth: 'auto', fontSize: '13px', gap: 0 }}>✓ Save</button>
          <button onClick={handleCancel} className="d-btn d-btn--secondary" style={{ padding: '6px 16px', minWidth: 'auto', fontSize: '13px', gap: 0 }}>✕ Cancel</button>
        </div>
      </div>
    );
  }

  const subs = task.subBlocks || [];
  const doneSubs = subs.filter(b => b.status === 'completed').length;

  return (
    <div
      className={`d-task d-task--card${task.done ? ' d-task--done' : ''}${isDeleting ? ' d-task--deleting' : ''}`}
      style={{ '--cat': catColor }}
    >
      <span className="d-task-cat-bar" />
      <div className="d-task-head">
        <button className={`d-task-check${task.done ? ' checked' : ''}`} onClick={() => onToggle(task.id)}>
          {task.done && <IconCheck />}


        </button>
        <div className="d-task-body">
          <div className="d-task-title-row">
            <span className="d-task-title">{task.title}</span>
            <PinchTag category={category} />
          </div>
          <div className="d-task-meta">
            <span className="d-task-meta-item">{task.due}</span>
            {task.estimatedHours != null && (
              <span className="d-task-meta-item">{task.estimatedHours}h</span>
            )}
            {task.interestTag && (
              <span className="d-task-meta-item d-task-meta-tag">{task.interestTag}</span>
            )}
            {subs.length > 0 && (
              <span className="d-task-meta-item">{doneSubs}/{subs.length} steps</span>
            )}
          </div>
        </div>
        <div className="d-task-actions">
          <PriorityBadge level={task.priority} />
          {!task.done && (
            <button className="d-task-icon-btn" onClick={() => setIsEditing(true)} title="Edit task">
              <IconEdit />
            </button>
          )}
          <button className="d-task-icon-btn d-task-icon-btn--danger" onClick={() => onDelete(task.id)} title="Delete task">
            <IconTrash />
          </button>
        </div>
      </div>

      {/* Sub-tasks as interactive mini-modules */}
      {subs.length > 0 && (
        <div className="d-submods">
          {subs.map((block) => {
            const done = block.status === 'completed';
            const isSubEditing = editingSubId === block.id;
            return (
              <div
                key={block.id ?? block.sequence}
                className={`d-submod${done ? ' d-submod--done' : ''}`}
                style={{ cursor: done ? 'default' : 'pointer' }}
              >
                <button
                  className="d-submod-check"
                  onClick={() => done
                    ? onUndoSub && onUndoSub(task.id, block)
                    : onToggleSub && onToggleSub(task.id, block)
                  }
                  title={done ? 'Undo completion' : 'Mark step complete'}
                >
                  {done ? <IconCheck /> : block.sequence}
                </button>
                <span className="d-submod-body" onDoubleClick={() => {
                  if (!done) {
                    setEditingSubId(block.id);
                    setEditSubTitle(block.title || '');
                  }
                }}>
                  {isSubEditing ? (
                    <input
                      className="d-submod-edit"
                      value={editSubTitle}
                      onChange={e => setEditSubTitle(e.target.value)}
                      onBlur={() => {
                        if (editSubTitle.trim() && editSubTitle !== block.title) {
                          onUpdateSub && onUpdateSub(block.id, { title: editSubTitle.trim() });
                        }
                        setEditingSubId(null);
                      }}
                      onKeyDown={e => {
                        if (e.key === 'Enter') e.target.blur();
                        if (e.key === 'Escape') { setEditingSubId(null); }
                      }}
                      autoFocus
                    />
                  ) : (
                    <span className="d-submod-title">{block.title || `Step ${block.sequence}`}</span>
                  )}
                  <span className="d-submod-meta">
                    {block.duration_minutes}m · {new Date(block.scheduled_date).toLocaleDateString()}
                  </span>
                </span>
                {done && (
                  <button
                    className="d-submod-undo"
                    onClick={() => onUndoSub && onUndoSub(task.id, block)}
                    title="Undo completion"
                  >
                    Undo
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* ── Source badge ── */}
      {task.sourceType && (
        <div className="d-task-source" title={task.rawSourceText ? task.rawSourceText : task.sourceType}>
          {task.sourceType === 'manual' && <IconKeyboard />}
          {task.sourceType === 'voice' && <IconMic />}
          {task.sourceType === 'ai' && <IconSparkle />}
          {task.sourceType === 'calendar' && <CalendarLogo size={13} />}
          {task.sourceType === 'google_tasks' && <IconChecklist />}
          {task.sourceType === 'gmail' && <IconMail />}
          {task.sourceType === 'notion' && <NotionLogo size={13} />}
          {task.sourceType === 'jira' && <JiraLogo size={13} />}
          {task.sourceType === 'highlight' && <IconSparkle />}
        </div>
      )}
    </div>
  );
};

const MarkdownRenderer = ({ content }) => {
  if (!content) return null;
  const blocks = content.split('\n');

  return (
    <div className="d-chat-msg-text">
      {blocks.map((line, idx) => {
        // Headers
        if (line.startsWith('### ')) {
          return <h4 key={idx} style={{ color: 'var(--accent)', marginTop: '8px', marginBottom: '4px', fontSize: '15px' }}>{line.replace('### ', '')}</h4>;
        }
        if (line.startsWith('## ')) {
          return <h3 key={idx} style={{ color: 'var(--med)', marginTop: '12px', marginBottom: '6px', fontSize: '16px' }}>{line.replace('## ', '')}</h3>;
        }
        if (line.startsWith('# ')) {
          return <h2 key={idx} style={{ color: 'var(--success)', marginTop: '16px', marginBottom: '8px', fontSize: '18px' }}>{line.replace('# ', '')}</h2>;
        }

        // Render bold text
        const renderInline = (text) => {
          const parts = text.split(/(\*\*.*?\*\*)/g);
          return parts.map((part, i) => {
            if (part.startsWith('**') && part.endsWith('**')) {
              return <strong key={i} style={{ color: 'var(--ink-primary, var(--text))' }}>{part.slice(2, -2)}</strong>;
            }
            return <span key={i} style={{ color: 'var(--text)' }}>{part}</span>;
          });
        };

        // Bullet points
        if (line.trim().startsWith('- ') || line.trim().startsWith('* ')) {
          return (
            <div key={idx} style={{ display: 'flex', gap: '8px', marginBottom: '4px', paddingLeft: '8px' }}>
              <span style={{ color: 'var(--accent)' }}>•</span>
              <span>{renderInline(line.replace(/^[-*]\s/, ''))}</span>
            </div>
          );
        }

        // Numbered lists
        const numMatch = line.trim().match(/^(\d+\.)\s(.*)/);
        if (numMatch) {
          return (
            <div key={idx} style={{ display: 'flex', gap: '8px', marginBottom: '4px', paddingLeft: '8px' }}>
              <strong style={{ color: 'var(--accent)' }}>{numMatch[1]}</strong>
              <span>{renderInline(numMatch[2])}</span>
            </div>
          );
        }

        if (line.trim() === '') return <div key={idx} style={{ height: '8px' }} />;

        return <div key={idx} style={{ marginBottom: '4px' }}>{renderInline(line)}</div>;
      })}
    </div>
  );
};

/* ── ChipInput ─────────────────────────────────────────── */
const ChipInput = ({ values = [], onChange, placeholder }) => {
  const [input, setInput] = useState('');
  const inputRef = useRef(null);

  const add = (val) => {
    const v = val.trim().toLowerCase();
    if (v && !values.includes(v)) {
      onChange([...values, v]);
    }
  };

  const remove = (idx) => {
    const copy = [...values];
    copy.splice(idx, 1);
    onChange(copy);
  };

  const handleKey = (e) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      add(input);
      setInput('');
    }
    if (e.key === 'Backspace' && !input && values.length) {
      remove(values.length - 1);
    }
  };

  const handlePaste = (e) => {
    const text = e.clipboardData.getData('text');
    if (text.includes(',') || text.includes('\n')) {
      e.preventDefault();
      const parts = text.split(/[,;\n]+/).map(s => s.trim()).filter(Boolean);
      const combined = [...values, ...parts.map(v => v.toLowerCase())];
      onChange([...new Set(combined)]);
    }
  };

  return (
    <div className="d-chip-input" onClick={() => inputRef.current?.focus()}>
      {values.map((v, i) => (
        <span key={i} className="d-chip-item">
          <span>{v}</span>
          <button className="d-chip-remove" onClick={() => remove(i)}>×</button>
        </span>
      ))}
      <input
        ref={inputRef}
        className="d-chip-field"
        value={input}
        onChange={e => setInput(e.target.value)}
        onKeyDown={handleKey}
        onPaste={handlePaste}
        placeholder={values.length ? '' : placeholder}
      />
    </div>
  );
};

/* ══════════════════════════════════════════════════════════
   DASHBOARD COMPONENT
   ══════════════════════════════════════════════════════════ */
export default function Dashboard() {
  const { t, tp, lang, changeLanguage, isRTL } = useLanguage();
  const {
    theme,
    changeTheme,
    toggleTheme: toggleSharedTheme,
    orbMaterial,
    orbPalette,
    reducedMotion,
    setOrbMaterial,
    setOrbPalette,
    setReducedMotion,
    hydrateAppearance,
  } = useTheme();
  const [showLanguageOnboarding, setShowLanguageOnboarding] = useState(() => {
    try { return !localStorage.getItem('dopapal_lang_chosen'); } catch { return false; }
  });
  const overlayRgb = theme['overlay-rgb'] || '255,255,255';
  const overlayColor = (opacity) => `rgba(${overlayRgb}, ${opacity})`;
  const chatEndRef = useRef(null);
  const [tab, setTab] = useState('home');
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [tasks, setTasks] = useState([]);
  const [bubbleTask, setBubbleTask] = useState(null);
  const [pinchFilter, setPinchFilter] = useState('all'); // 'all', 'passion', 'interest', 'novelty', 'challenge', 'hurry'
  const stateTier = bubbleTask?.mode === 'focused' ? 'high' : bubbleTask?.mode === 'chill' ? 'low' : 'medium';
  const stateLabel = bubbleTask?.mode === 'focused' ? 'High energy' : bubbleTask?.mode === 'chill' ? 'Low energy' : 'Balanced energy';

  // Delete flow (confirm prompt + exit animation) and background toasts
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [deletingIds, setDeletingIds] = useState(() => new Set());
  const [toasts, setToasts] = useState([]);
  const toastSeq = useRef(0);
  const lastSyncAtRef = useRef(null);

  const pushToast = (text, kind = 'info', ttl = 2600) => {
    const id = ++toastSeq.current;
    setToasts(ts => [...ts, { id, text, kind }]);
    if (ttl) setTimeout(() => setToasts(ts => ts.filter(t => t.id !== id)), ttl);
    return id;
  };
  const updateToast = (id, text, kind) =>
    setToasts(ts => ts.map(t => (t.id === id ? { ...t, text, kind } : t)));
  const dismissToast = (id, delay = 2200) =>
    setTimeout(() => setToasts(ts => ts.filter(t => t.id !== id)), delay);

  // Chat state (NFR-AVAIL-04: persist typed input across restarts)
  const [chatMessages, setChatMessages] = useState([
    { sender: 'ai', text: 'Hello! I am DopaPal. Talk anything through here — nothing becomes a task unless you ask.' }
  ]);
  const [chatInput, setChatInput] = useState(() => {
    try { return localStorage.getItem('dopapal_chat_input_v1') || ''; } catch { return ''; }
  });
  const [isTyping, setIsTyping] = useState(false);
  const [openDrafts, setOpenDrafts] = useState([]);
  const [assistantView, setAssistantView] = useState('chat'); // 'chat' | 'proposals'
  const [pendingProposalCount, setPendingProposalCount] = useState(0);

  // Profile state
  const [userName, setUserName] = useState('Anchor User');
  const [isEditingName, setIsEditingName] = useState(false);

  // Add Task Modal State (FR-CAP-16: always flows through TaskDraft before creating a task)
  const [showAddTaskModal, setShowAddTaskModal] = useState(false);
  const [addTaskView, setAddTaskView] = useState('options'); // 'options', 'manual', 'ai', 'draft'
  const [modalDraft, setModalDraft] = useState(null);
  const [taskData, setTaskData] = useState({ title: '', duration: '', due: '', notes: '' });
  const [aiText, setAiText] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  const [isVoiceTask, setIsVoiceTask] = useState(false);
  const [isSubmittingTask, setIsSubmittingTask] = useState(false);
  const mediaRecorder = useRef(null);
  const audioChunks = useRef([]);

  // Theme state
  const [userXp, setUserXp] = useState(0);
  const [unlockedThemes, setUnlockedThemes] = useState(['purple-white', 'default', 'calmed-light']);
  const [unlockedShopItems, setUnlockedShopItems] = useState([]);
  const [activeMusic, setActiveMusic] = useState('none');
  const [audioVolume, setAudioVolume] = useState(0.55);
  const [audioMode, setAudioMode] = useState('Forever');
  const [audioLoopDuration, setAudioLoopDuration] = useState(15);
  const [isPlayerDismissed, setIsPlayerDismissed] = useState(false);
  const [lastActiveMusic, setLastActiveMusic] = useState(null);
  const [showFloatingPlayer, setShowFloatingPlayer] = useState(false);
  const [isAudioPlaying, setIsAudioPlaying] = useState(false);
  const audioCtxRef = useRef(null);
  const audioPlayerRef = useRef(null);
  const [customMixes, setCustomMixes] = useState([]);
  const [mixBuilderSounds, setMixBuilderSounds] = useState(['', '']);
  const [mixBuilderName, setMixBuilderName] = useState('');
  const [mixBuilderError, setMixBuilderError] = useState('');
  const [deleteConfirmId, setDeleteConfirmId] = useState(null);

  const getMusicName = (musicId) => SHOP_ITEMS.find(item => item.id === musicId)?.name || musicId;
  const getSlotLabel = (index) => (typeof index === 'number' ? String.fromCharCode(65 + index) : '');
  const getMusicLabel = (musicKey) => {
    if (typeof musicKey === 'string' && musicKey.startsWith('mix:')) {
      const mixId = musicKey.slice(4);
      const mix = customMixes.find(m => m.id === mixId);
      return mix?.name || musicKey;
    }
    return getMusicName(musicKey);
  };
  const getAudioSpec = (musicKey) => {
    if (typeof musicKey === 'string' && musicKey.startsWith('mix:')) {
      const mixId = musicKey.slice(4);
      const mix = customMixes.find(m => m.id === mixId);
      if (!mix) return 'none';
      return { type: 'mix', sounds: mix.sounds || [mix.sound_a, mix.sound_b].filter(Boolean) };
    }
    return musicKey;
  };
  const ownedMusicItems = SHOP_ITEMS.filter(item => item.type === 'Music' && unlockedShopItems.includes(item.id));

  const saveCustomMix = () => {
    const name = mixBuilderName.trim();
    const soundIds = mixBuilderSounds.filter(Boolean);
    const uniqueSoundIds = [...new Set(soundIds)];
    if (!name || soundIds.length < 2) {
      setMixBuilderError('Pick at least two different sounds and name your mix.');
      return;
    }
    if (soundIds.length !== uniqueSoundIds.length) {
      setMixBuilderError('Please choose different sounds for your mix.');
      return;
    }
    if (customMixes.some(mix => mix.name.trim().toLowerCase() === name.toLowerCase())) {
      setMixBuilderError('You already have a mix called that — pick a different name.');
      return;
    }
    const nextMix = {
      id: `mix_${Date.now()}_${Math.random().toString(36).slice(2, 5)}`,
      name,
      sounds: soundIds,
      created_at: new Date().toISOString(),
    };
    const nextMixes = [...customMixes, nextMix];
    setCustomMixes(nextMixes);
    setMixBuilderName('');
    setMixBuilderSounds(['', '']);
    setMixBuilderError('');
    const activeId = `mix:${nextMix.id}`;
    setActiveMusic(activeId);
    localStorage.setItem('dopapal_active_music_v1', activeId);
  };

  const deleteCustomMix = (mixId) => {
    const nextMixes = customMixes.filter(mix => mix.id !== mixId);
    setCustomMixes(nextMixes);
    setDeleteConfirmId(null);
    if (activeMusic === `mix:${mixId}`) {
      setActiveMusic('none');
      localStorage.setItem('dopapal_active_music_v1', 'none');
    }
  };

  const handleOwnedItemSelection = (item) => {
    if (activeMusic === item.id) {
      setActiveMusic('none');
      localStorage.setItem('dopapal_active_music_v1', 'none');
    } else {
      equipShopItem(item);
    }
  };

  const handleMixToggle = (mixId) => {
    const nextId = `mix:${mixId}`;
    if (activeMusic === nextId) {
      setActiveMusic('none');
      localStorage.setItem('dopapal_active_music_v1', 'none');
    } else {
      setActiveMusic(nextId);
      localStorage.setItem('dopapal_active_music_v1', nextId);
    }
  };

  const assignMixSlot = (index, soundId) => {
    setMixBuilderSounds(sounds => sounds.map((value, idx) => idx === index ? soundId : value));
  };

  const clearMixSlot = (index) => {
    setMixBuilderSounds(sounds => sounds.map((value, idx) => idx === index ? '' : value));
  };

  const addMixSlot = () => {
    setMixBuilderSounds(sounds => [...sounds, '']);
  };

  const removeMixSlot = (index) => {
    setMixBuilderSounds(sounds => {
      const next = sounds.filter((_, idx) => idx !== index);
      return next.length > 0 ? next : [''];
    });
  };

  useEffect(() => {
    if (!audioCtxRef.current && activeMusic !== 'none') {
      audioCtxRef.current = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioCtxRef.current && audioCtxRef.current.state === 'suspended') {
      audioCtxRef.current.resume();
    }

    if (activeMusic !== 'none') {
      const spec = getAudioSpec(activeMusic);

      if (audioPlayerRef.current?.soundId !== activeMusic) {
        audioPlayerRef.current?.stop();
        audioPlayerRef.current = createAudioPlayer(audioCtxRef.current, spec, audioVolume);
        if (audioPlayerRef.current) audioPlayerRef.current.soundId = activeMusic;
        setIsAudioPlaying(true);
      } else if (audioPlayerRef.current) {
        audioPlayerRef.current.setVolume(audioVolume);
      }
    } else {
      audioPlayerRef.current?.stop();
      audioPlayerRef.current = null;
      setIsAudioPlaying(false);
    }

    return () => {
      audioPlayerRef.current?.stop();
      audioPlayerRef.current = null;
      setIsAudioPlaying(false);
    };
  }, [activeMusic, audioVolume, customMixes]);

  // Update lastActiveMusic and show player when activeMusic changes to non-'none'
  useEffect(() => {
    if (activeMusic && activeMusic !== 'none') {
      setLastActiveMusic(activeMusic);
      setShowFloatingPlayer(true);
      setIsPlayerDismissed(false);
    }
  }, [activeMusic]);

  useEffect(() => {
    localStorage.setItem('dopaPal_customMixes', JSON.stringify(customMixes));
  }, [customMixes]);

  useEffect(() => {
    if (audioMode !== 'Timed loop' || activeMusic === 'none') return undefined;
    const durationMs = Math.max(1, audioLoopDuration) * 60000;
    const timer = setTimeout(() => {
      setActiveMusic('none');
      localStorage.setItem('dopapal_active_music_v1', 'none');
    }, durationMs);
    return () => clearTimeout(timer);
  }, [audioMode, activeMusic, audioLoopDuration]);

  const [activeVisual, setActiveVisual] = useState('default');
  const [purchaseError, setPurchaseError] = useState(null);

  // Integration state
  const [integrationStatuses, setIntegrationStatuses] = useState([]);
  const [selectedProvider, setSelectedProvider] = useState('google');
  const [integrationForm, setIntegrationForm] = useState({
    accessToken: '',
    refreshToken: '',
    expiresInSeconds: 3600,
    settingValue: '',
  });
  const [integrationSaving, setIntegrationSaving] = useState(false);
  const [integrationMessage, setIntegrationMessage] = useState('');
  const [syncSettingsModal, setSyncSettingsModal] = useState(null);
  const [syncSettingsClosing, setSyncSettingsClosing] = useState(false);
  const [syncSettingsData, setSyncSettingsData] = useState({});
  const [syncSettingsDraft, setSyncSettingsDraft] = useState({});
  const [syncSettingsLoading, setSyncSettingsLoading] = useState(false);
  const [syncSettingsSaving, setSyncSettingsSaving] = useState(false);
  const [availableDatabases, setAvailableDatabases] = useState([]);
  const [notionDatabasesLoading, setNotionDatabasesLoading] = useState(false);
  const [notionSchema, setNotionSchema] = useState(null);
  const [notionSchemaLoading, setNotionSchemaLoading] = useState(false);

  // Streak & gamification state
  const [streak, setStreak] = useState(0);
  const [streakEmoji, setStreakEmoji] = useState('🔥');
  const [streakAnim, setStreakAnim] = useState('');
  const [floatingEmojis, setFloatingEmojis] = useState([]);

  useEffect(() => {
    const savedXp = localStorage.getItem('dopapal_xp_v3');
    if (savedXp) setUserXp(parseInt(savedXp, 10));
    else localStorage.setItem('dopapal_xp_v3', 0);

    const savedUnlocked = localStorage.getItem('dopapal_themes_v3');
    if (savedUnlocked) {
      const merged = [...new Set([...JSON.parse(savedUnlocked), 'purple-white', 'default', 'calmed-light'])];
      setUnlockedThemes(merged);
      localStorage.setItem('dopapal_themes_v3', JSON.stringify(merged));
    } else {
      const seededThemes = ['purple-white', 'default', 'calmed-light'];
      setUnlockedThemes(seededThemes);
      localStorage.setItem('dopapal_themes_v3', JSON.stringify(seededThemes));
    }

    const savedShopItems = localStorage.getItem('dopapal_shop_items_v1');
    if (savedShopItems) setUnlockedShopItems(JSON.parse(savedShopItems));

    // Sync unlocked rewards from backend, merging with localStorage
    api.getUnlockedRewards().then(rewards => {
      const themeIds = rewards
        .filter(r => r.type === 'theme' && r.metadata_json?.item_id)
        .map(r => r.metadata_json.item_id);
      const shopIds = rewards
        .filter(r => r.type === 'shop_item' && r.metadata_json?.item_id)
        .map(r => r.metadata_json.item_id);
      if (themeIds.length > 0) {
        setUnlockedThemes(prev => {
          const merged = [...new Set([...prev, ...themeIds])];
          localStorage.setItem('dopapal_themes_v3', JSON.stringify(merged));
          return merged;
        });
      }
      if (shopIds.length > 0) {
        setUnlockedShopItems(prev => {
          const merged = [...new Set([...prev, ...shopIds])];
          localStorage.setItem('dopapal_shop_items_v1', JSON.stringify(merged));
          return merged;
        });
      }
    }).catch(() => { });

    const savedMusic = localStorage.getItem('dopapal_active_music_v1');
    if (savedMusic) setActiveMusic(savedMusic);

    const savedVolume = localStorage.getItem('dopapal_audio_volume_v1');
    if (savedVolume) setAudioVolume(parseFloat(savedVolume));

    const savedMode = localStorage.getItem('dopapal_audio_mode_v1');
    if (savedMode) {
      if (savedMode === 'Manual') setAudioMode('Forever');
      else if (savedMode === 'Loop one' || savedMode === 'Auto cycle') setAudioMode('Timed loop');
      else setAudioMode(savedMode);
    }
    const savedLoopDuration = localStorage.getItem('dopapal_audio_loop_duration_v1');
    if (savedLoopDuration) setAudioLoopDuration(parseInt(savedLoopDuration, 10));

    const savedVisual = localStorage.getItem('dopapal_active_visual_v1');
    if (savedVisual) setActiveVisual(savedVisual);

    const savedStreak = localStorage.getItem('dopapal_streak_v3');
    if (savedStreak) setStreak(parseInt(savedStreak, 10));

    const savedMixes = localStorage.getItem('dopaPal_customMixes');
    if (savedMixes) {
      try {
        setCustomMixes(JSON.parse(savedMixes));
      } catch {
        localStorage.removeItem('dopaPal_customMixes');
      }
    }

    const savedName = localStorage.getItem('dopapal_username');
    if (savedName) setUserName(savedName);
  }, []);

  const activeTheme = theme.id;
  const equipTheme = changeTheme;
  const toggleTheme = toggleSharedTheme;

  const equipShopItem = (item) => {
    if (item.type === 'Music') {
      setActiveMusic(item.id);
      localStorage.setItem('dopapal_active_music_v1', item.id);
    } else {
      setActiveVisual(item.id);
      localStorage.setItem('dopapal_active_visual_v1', item.id);
    }
  };

  const fetchIntegrations = async () => {
    try {
      const statuses = await api.getIntegrationsStatus();
      setIntegrationStatuses(statuses);
    } catch (err) {
      console.error('Error fetching integrations:', err);
      setIntegrationMessage('Could not load integration status. Check that the backend is running.');
    }
  };

  useEffect(() => {
    if (tab === 'settings') {
      fetchIntegrations();
    }
  }, [tab]);

  const getIntegrationStatus = (providerId) => (
    integrationStatuses.find(status => status.provider === providerId) || { provider: providerId, connected: false }
  );

  const submitIntegration = async (e) => {
    e.preventDefault();
    const provider = INTEGRATION_PROVIDERS.find(p => p.id === selectedProvider);
    if (!provider || !integrationForm.accessToken.trim()) return;

    setIntegrationSaving(true);
    setIntegrationMessage('');
    try {
      await api.configureIntegration({
        provider: provider.id,
        accessToken: integrationForm.accessToken.trim(),
        refreshToken: integrationForm.refreshToken.trim(),
        expiresInSeconds: Number(integrationForm.expiresInSeconds) || 3600,
        settings: integrationForm.settingValue.trim()
          ? { [provider.settingKey]: integrationForm.settingValue.trim() }
          : {},
      });
      setIntegrationForm({ accessToken: '', refreshToken: '', expiresInSeconds: 3600, settingValue: '' });
      setIntegrationMessage(`${provider.name} connected.`);
      await fetchIntegrations();
    } catch (err) {
      console.error('Error saving integration:', err);
      setIntegrationMessage('Could not save integration. Check the token fields and backend logs.');
    } finally {
      setIntegrationSaving(false);
    }
  };

  const connectGoogle = async () => {
    if (IS_ELECTRON && window.electronAPI.startGoogleOAuth) {
      setIntegrationSaving('google');
      setIntegrationMessage('');
      try {
        const result = await window.electronAPI.startGoogleOAuth();
        if (result.success) {
          setIntegrationMessage('Google connected successfully!');
          await fetchIntegrations();
        } else {
          setIntegrationMessage(result.error || 'Connection failed.');
        }
      } catch (err) {
        console.error('Google OAuth error:', err);
        setIntegrationMessage('Could not connect Google. Check the backend logs.');
      } finally {
        setIntegrationSaving(false);
      }
    } else {
      setIntegrationMessage('Google OAuth is only available in the desktop app.');
    }
  };

  const disconnectGoogle = async () => {
    setIntegrationSaving('google');
    try {
      await api.delete('/integrations/config/google');
      pushToast('Google disconnected', 'success');
      await fetchIntegrations();
    } catch (err) {
      console.error('Disconnect error:', err);
      pushToast('Failed to disconnect', 'error');
    } finally {
      setIntegrationSaving(false);
    }
  };

  const connectNotion = async () => {
    if (IS_ELECTRON && window.electronAPI.startNotionOAuth) {
      setIntegrationSaving('notion');
      setIntegrationMessage('');
      try {
        const result = await window.electronAPI.startNotionOAuth();
        if (result.success) {
          pushToast('Notion connected!', 'success');
          await fetchIntegrations();
          openSyncSettings('notion');
        } else {
          setIntegrationMessage(result.error || 'Connection failed.');
        }
      } catch (err) {
        console.error('Notion OAuth error:', err);
        setIntegrationMessage('Could not connect Notion. Check the backend logs.');
      } finally {
        setIntegrationSaving(false);
      }
    } else {
      try {
        const { url } = await api.get('/auth/notion/url');
        if (url) {
          window.open(url, '_blank', 'width=600,height=700');
          setIntegrationMessage('Complete authorization in the opened tab, then refresh.');
        } else {
          setIntegrationMessage('Notion OAuth is not configured on the server.');
        }
      } catch (err) {
        console.error('Notion OAuth error:', err);
        setIntegrationMessage('Could not start Notion authorization.');
      }
    }
  };

  const disconnectNotion = async () => {
    setIntegrationSaving('notion');
    try {
      await api.delete('/integrations/config/notion');
      pushToast('Notion disconnected', 'success');
      setSyncSettingsData({});
      await fetchIntegrations();
    } catch (err) {
      console.error('Disconnect error:', err);
      pushToast('Failed to disconnect', 'error');
    } finally {
      setIntegrationSaving(false);
    }
  };

  const connectJira = async () => {
    if (IS_ELECTRON && window.electronAPI.startJiraOAuth) {
      setIntegrationSaving('jira');
      setIntegrationMessage('');
      try {
        const result = await window.electronAPI.startJiraOAuth();
        if (result.success) {
          pushToast('Jira connected!', 'success');
          await fetchIntegrations();
        } else {
          setIntegrationMessage(result.error || 'Connection failed.');
        }
      } catch (err) {
        console.error('Jira OAuth error:', err);
        setIntegrationMessage('Could not connect Jira. Check the backend logs.');
      } finally {
        setIntegrationSaving(false);
      }
    } else {
      try {
        const { url } = await api.get('/auth/jira/url');
        if (url) {
          window.open(url, '_blank', 'width=600,height=700');
          setIntegrationMessage('Complete authorization in the opened tab, then refresh.');
        } else {
          setIntegrationMessage('Jira OAuth is not configured on the server.');
        }
      } catch (err) {
        console.error('Jira OAuth error:', err);
        setIntegrationMessage('Could not start Jira authorization.');
      }
    }
  };

  const disconnectJira = async () => {
    setIntegrationSaving('jira');
    try {
      await api.delete('/integrations/config/jira');
      pushToast('Jira disconnected', 'success');
      await fetchIntegrations();
    } catch (err) {
      console.error('Disconnect error:', err);
      pushToast('Failed to disconnect', 'error');
    } finally {
      setIntegrationSaving(false);
    }
  };

  const loadSyncSettings = async (provider) => {
    setSyncSettingsLoading(true);
    try {
      if (provider === 'notion') {
        const res = await api.get('/sync/notion/settings');
        const s = res.settings || {};
        setSyncSettingsData(s);
        setSyncSettingsDraft(JSON.parse(JSON.stringify(s)));
        setNotionDatabasesLoading(true);
        try {
          const dbRes = await api.get('/sync/notion/databases');
          setAvailableDatabases(dbRes.databases || []);
        } catch (e) {
          console.warn('Could not fetch Notion databases', e);
          setAvailableDatabases([]);
        } finally {
          setNotionDatabasesLoading(false);
        }
        if (s.notion_database_id) {
          setNotionSchemaLoading(true);
          try {
            const schemaRes = await api.get(`/sync/notion/database-schema?database_id=${s.notion_database_id}`);
            setNotionSchema(schemaRes.properties || []);
          } catch (e) {
            console.warn('Could not fetch Notion database schema', e);
            setNotionSchema(null);
          } finally {
            setNotionSchemaLoading(false);
          }
        }
      } else if (provider === 'jira') {
        const res = await api.get('/sync/jira/settings');
        const s = res.settings || {};
        setSyncSettingsData(s);
        setSyncSettingsDraft(JSON.parse(JSON.stringify(s)));
      } else {
        const res = await api.get('/sync/google/settings');
        const s = res.settings || {};
        setSyncSettingsData(s);
        setSyncSettingsDraft(JSON.parse(JSON.stringify(s)));
      }
    } catch (e) {
      console.error('Failed to load sync settings', e);
    } finally {
      setSyncSettingsLoading(false);
    }
  };

  const saveSyncSettings = async () => {
    setSyncSettingsSaving(true);
    try {
      const provider = syncSettingsModal;
      if (provider === 'notion') {
        await api.put('/sync/notion/settings', { settings: syncSettingsDraft });
      } else if (provider === 'jira') {
        await api.put('/sync/jira/settings', { settings: syncSettingsDraft });
      } else {
        await api.put('/sync/google/settings', { settings: syncSettingsDraft });
      }
      setSyncSettingsData(JSON.parse(JSON.stringify(syncSettingsDraft)));
      await fetchIntegrations();
      closeSyncSettings();
    } catch (e) {
      console.error('Failed to save sync settings', e);
    } finally {
      setSyncSettingsSaving(false);
    }
  };

  const closeSyncSettings = () => {
    setSyncSettingsClosing(true);
    setTimeout(() => {
      setSyncSettingsModal(null);
      setSyncSettingsClosing(false);
      setAvailableDatabases([]);
      setNotionSchema(null);
    }, 180);
  };

  const openSyncSettings = (provider) => {
    loadSyncSettings(provider);
    setSyncSettingsModal(provider);
  };

  const fetchTasksAndBubble = async () => {
    try {
      const data = await api.getTasks();
      const mapped = data.map(t => ({
        id: t.id,
        title: t.title,
        due: t.deadline ? new Date(t.deadline).toLocaleString() : 'No date',
        deadlineRaw: t.deadline,
        estimatedHours: t.estimated_hours ?? null,
        priority: t.pinch_score >= 80 ? 'high' : (t.pinch_score < 40 ? 'low' : 'medium'),
        done: t.status === 'completed',
        interestTag: t.interest_tag,
        pinchScore: t.pinch_score,
        subBlocks: t.sub_blocks || [],
        sourceType: t.source_type || null,
        rawSourceText: t.raw_source_text || null
      }));
      setTasks(mapped);

      const nextBubble = await api.getNextBubbleTask();
      setBubbleTask(nextBubble && nextBubble.primary_block ? nextBubble : null);
    } catch (err) {
      console.error('Error fetching data:', err);
    }
  };

  useEffect(() => {
    fetchTasksAndBubble();
    api.getDrafts('draft').then(res => {
      if (Array.isArray(res?.drafts)) setOpenDrafts(res.drafts);
    }).catch(() => {});

    // Optional: listen for IPC reload events
    if (IS_ELECTRON && window.electronAPI.onDashboardRefresh) {
      return window.electronAPI.onDashboardRefresh(() => fetchTasksAndBubble());
    }
  }, [tab]); // Refresh when tab changes

  useEffect(() => {
    try {
      if (chatInput) localStorage.setItem('dopapal_chat_input_v1', chatInput);
      else localStorage.removeItem('dopapal_chat_input_v1');
    } catch { }
  }, [chatInput]);

  // Poll background sync status + live WebSocket mirror with Bubble & Focus Orb
  useEffect(() => {
    const check = async () => {
      try {
        const status = await api.get('/sync/google/status');
        if (status.connected && status.last_synced_at) {
          const prev = lastSyncAtRef.current;
          lastSyncAtRef.current = status.last_synced_at;
          if (prev && prev !== status.last_synced_at) {
            pushToast('Google data synced', 'success');
            fetchTasksAndBubble();
          }
        }
      } catch {
        // not connected or offline — ignore
      }
    };
    check();
    const interval = setInterval(check, 20000);

    const socket = connectDopaPalSocket({
      path: '/ws/1',
      onEvent: (eventName, data) => {
        if ([
          'task_ingested',
          'task_updated',
          'task_deleted',
          'block_completed',
          'block_undone',
          'schedule_recalculated',
          'state_updated',
          'focus_mode_updated',
          'orb_stuck_rerouted',
          'orb_voice_processed',
          'external_synced',
        ].includes(eventName)) {
          fetchTasksAndBubble();
          if (eventName === 'orb_stuck_rerouted') {
            pushToast("Orb 'I'm Stuck': split stalled step into 3 calm steps", 'info', 4000);
            if (data?.tts) playOrbTtsPayload(data.tts);
          } else if (eventName === 'orb_voice_processed' && data?.task?.title) {
            pushToast(`Orb voice task added: ${data.task.title}`, 'success', 3500);
            if (data?.tts) playOrbTtsPayload(data.tts);
          }
        } else if (eventName === 'settings_updated') {
          if (data?.appearance) hydrateAppearance(data.appearance);
        } else if (eventName === 'orb_tts') {
          playOrbTtsPayload(data);
        } else if (eventName === 'door_alert') {
          pushToast(data?.message || 'Leave-home alert: unscanned essentials detected!', 'error', 6500);
          if (data?.tts) playOrbTtsPayload(data.tts);
        } else if (eventName === 'door_clear') {
          pushToast(data?.message || 'All leave-home essentials scanned.', 'success', 3500);
          if (data?.tts) playOrbTtsPayload(data.tts);
        }
      },
    });

    return () => {
      clearInterval(interval);
      socket.close();
    };
  }, []);

  // Auto-scroll chat
  useEffect(() => {
    if (chatEndRef.current) {
      chatEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [chatMessages, isTyping, tab]);

  const triggerFloatingEmoji = (emoji, type = 'good', e) => {
    // try to get mouse position, otherwise default to center
    const x = e ? e.clientX : window.innerWidth / 2;
    const y = e ? e.clientY : window.innerHeight / 2;
    const id = Date.now() + Math.random();
    setFloatingEmojis(prev => [...prev, { id, emoji, type, x, y }]);
    setTimeout(() => {
      setFloatingEmojis(prev => prev.filter(f => f.id !== id));
    }, 2000);
  };

  /* ── Single-gate Add Task capture → always creates a TaskDraft first (FR-CAP-03..16) ── */
  const submitNewTask = async (source) => {
    setIsSubmittingTask(true);
    try {
      let res = null;
      if (source === 'manual') {
        // Rule #5: never invent effort (no default 2.0h) and never invent a +7d deadline.
        let hours = null;
        if (taskData.duration && taskData.duration.trim()) {
          try {
            const response = await fetch(`${API_BASE_URL}/parse-duration`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ duration: taskData.duration }),
            });
            if (response.ok) {
              const result = await response.json();
              hours = result.hours;
            } else {
              hours = parseDuration(taskData.duration);
            }
          } catch {
            hours = parseDuration(taskData.duration);
          }
        }
        const rawText = taskData.notes?.trim()
          ? `${taskData.title.trim()}. ${taskData.notes.trim()}`
          : taskData.title.trim();
        res = await api.createDraft({
          rawText,
          title: taskData.title.trim(),
          deadline: taskData.due?.trim() ? taskData.due.trim() : null,
          estimatedHours: hours,
          sourceType: 'manual',
        });
      } else if (source === 'ai') {
        res = await api.createDraft({
          rawText: aiText.trim(),
          sourceType: isVoiceTask ? 'voice' : 'highlight',
        });
      }

      if (res?.draft) {
        setModalDraft(res.draft);
        setOpenDrafts(prev => [res.draft, ...prev.filter(d => d.id !== res.draft.id)]);
        setAddTaskView('draft');
        setTaskData({ title: '', duration: '', due: '', notes: '' });
        setAiText('');
        setIsVoiceTask(false);
      }
    } catch (e) {
      console.error("Failed to create draft:", e);
      pushToast('Could not create draft — ' + (e?.response?.data?.detail || e?.message || 'try again'), 'error', 3600);
    } finally {
      setIsSubmittingTask(false);
    }
  };

  const recordingStartTime = useRef(0);

  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      mediaRecorder.current = recorder;
      audioChunks.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunks.current.push(event.data);
        }
      };

      recordingStartTime.current = Date.now();
      recorder.start();
      setIsRecording(true);
      // Keep showing the options menu, the button will change to a warm recording dot
      setAddTaskView('options');
      console.log('[Voice] Recording started at', recordingStartTime.current);
    } catch (err) {
      console.error("Error accessing microphone:", err);
      pushToast('Microphone access denied or error occurred.', 'error');
    }
  };

  const stopRecording = () => {
    if (mediaRecorder.current && isRecording) {
      mediaRecorder.current.onstop = async () => {
        const stream = mediaRecorder.current?.stream;
        const stopTracks = () => stream?.getTracks().forEach(track => track.stop());
        const duration = Date.now() - recordingStartTime.current;
        const totalBytes = audioChunks.current.reduce((sum, c) => sum + c.size, 0);
        console.log('[Voice] Recording stopped. Duration:', duration, 'ms | Chunks:', audioChunks.current.length, '| Total bytes:', totalBytes);

        if (audioChunks.current.length === 0) {
          console.warn('[Voice] No audio chunks recorded');
          stopTracks();
          audioChunks.current = [];
          setIsRecording(false);
          setIsSubmittingTask(false);
          return;
        }
        if (duration < 500) {
          console.warn('[Voice] Recording too short:', duration, 'ms');
          stopTracks();
          audioChunks.current = [];
          setIsRecording(false);
          setIsSubmittingTask(false);
          pushToast('Recording too short — please hold the button longer.', 'error');
          return;
        }
        const audioBlob = new Blob(audioChunks.current, { type: 'audio/webm' });

        // Show loading state while processing voice
        setIsSubmittingTask(true);
        const toastId = pushToast('Analyzing voice with AI...', 'loading', 0);

        // Stop all tracks to release the mic
        stopTracks();
        // Submit the audio blob
        try {
          await submitVoiceTask(audioBlob);
          dismissToast(toastId);
        } catch (error) {
          console.error("Voice task failed:", error);
          updateToast(toastId, 'Failed to analyze voice', 'error');
          dismissToast(toastId, 3000);
        } finally {
          setIsSubmittingTask(false);
          audioChunks.current = [];
        }
      };

      mediaRecorder.current.stop();
      setIsRecording(false);
    }
  };

  const submitVoiceTask = async (audioBlob) => {
    try {
      // FR-CAP-16: Voice capture always opens a TaskDraft first, never writes directly to tasks.
      const result = await api.createVoiceDraft(audioBlob, 'voice');
      if (result?.draft) {
        setModalDraft(result.draft);
        setOpenDrafts(prev => [result.draft, ...prev.filter(d => d.id !== result.draft.id)]);
        setAddTaskView('draft');
        setTaskData({ title: '', duration: '', due: '', notes: '' });
        setAiText('');
        setIsVoiceTask(false);
      }
    } catch (e) {
      console.error("Failed to create voice draft:", e);
      throw e;
    }
  };

  const toggleTask = async (id, e) => {
    const task = tasks.find(t => t.id === id);
    if (!task) return;
    const isNowDone = !task.done;

    setTasks(ts => ts.map(t => t.id === id ? { ...t, done: isNowDone } : t));

    if (isNowDone) {
      // Task Completed
      setStreak(s => {
        const ns = s + 1;
        localStorage.setItem('dopapal_streak_v3', ns);
        return ns;
      });
      setUserXp(x => {
        const nx = x + 50;
        localStorage.setItem('dopapal_xp_v3', nx);
        return nx;
      });
      const emojis = ['🚀', '🎉', '🔥', '⭐', '🤩', '🎯'];
      const em = emojis[Math.floor(Math.random() * emojis.length)];
      setStreakEmoji(em);
      setStreakAnim('bump');
      setTimeout(() => setStreakAnim(''), 300);
      triggerFloatingEmoji(em, 'good', e);

      try {
        await api.completeTask(id);
      } catch (err) {
        console.error("Failed to complete task:", err);
        setTasks(ts => ts.map(t => t.id === id ? { ...t, done: false } : t));
      }
    } else {
      // Task Missed / Un-checked
      setStreak(s => {
        const ns = Math.max(0, s - 1);
        localStorage.setItem('dopapal_streak_v3', ns);
        return ns;
      });
      const sadEmojis = ['🧊', '🥶', '🥺', '🌧️', '📉'];
      const em = sadEmojis[Math.floor(Math.random() * sadEmojis.length)];
      setStreakEmoji(em);
      setStreakAnim('shake');
      setTimeout(() => setStreakAnim(''), 400);
      triggerFloatingEmoji(em, 'bad', e);
      // Note: Demo uncheck logic mocked.
    }
  };

  // Delete is a two-step flow: ask for confirmation, then play an exit
  // animation before the row actually leaves and is persisted.
  const requestDelete = (id) => setConfirmDeleteId(id);

  const performDelete = async () => {
    const id = confirmDeleteId;
    if (id == null) return;
    setConfirmDeleteId(null);
    setDeletingIds(prev => new Set(prev).add(id));
    setTimeout(async () => {
      setTasks(ts => ts.filter(t => t.id !== id));
      setDeletingIds(prev => { const n = new Set(prev); n.delete(id); return n; });
      try {
        await api.deleteTask(id);
        pushToast('Task deleted', 'info');
      } catch (e) {
        console.error("Failed to delete task:", e);
        pushToast('Could not delete task', 'error', 3200);
      }
      fetchTasksAndBubble();
    }, 380); // keep in sync with the d-task--deleting animation
  };

  const toggleSubBlock = async (taskId, block) => {
    if (!block || block.status === 'completed') return;
    const key = block.id ?? block.sequence;
    const setStatus = (status) => setTasks(ts => ts.map(t => {
      if (t.id !== taskId) return t;
      return {
        ...t,
        subBlocks: (t.subBlocks || []).map(b =>
          (b.id ?? b.sequence) === key ? { ...b, status } : b),
      };
    }));

    setStatus('completed'); // optimistic — CSS plays the completion pop
    try {
      if (block.id != null) await api.completeSubBlock(block.id);
    } catch (e) {
      console.error('Failed to complete sub-block:', e);
      setStatus(block.status); // revert
      pushToast('Could not update step', 'error', 3000);
    }
  };

  const undoSubBlock = async (taskId, block) => {
    if (!block || block.status !== 'completed') return;
    const key = block.id ?? block.sequence;
    const revert = (status) => setTasks(ts => ts.map(t => {
      if (t.id !== taskId) return t;
      return {
        ...t,
        done: false,
        subBlocks: (t.subBlocks || []).map(b =>
          (b.id ?? b.sequence) === key ? { ...b, status, completedAt: null } : b),
      };
    }));

    revert('pending');
    try {
      if (block.id != null) await api.undoSubBlock(block.id);
    } catch (e) {
      console.error('Failed to undo sub-block:', e);
      revert('completed');
      pushToast('Could not undo step', 'error', 3000);
    }
  };

  const updateSubBlockTitle = async (subBlockId, updates) => {
    setTasks(ts => ts.map(t => ({
      ...t,
      subBlocks: (t.subBlocks || []).map(b =>
        b.id === subBlockId ? { ...b, ...updates } : b),
    })));

    try {
      await api.updateSubBlock(subBlockId, updates);
    } catch (e) {
      console.error('Failed to update sub-block:', e);
      pushToast('Could not update step', 'error', 3000);
    }
  };

  const updateTaskDetails = async (id, updates) => {
    const current = tasks.find(t => t.id === id);
    const payload = {};
    if (updates.title !== undefined) payload.title = updates.title;
    if (updates.deadline !== undefined) payload.deadline = updates.deadline;
    if (updates.estimatedHours !== undefined) payload.estimated_hours = updates.estimatedHours;
    // Only rewrite the PINCH score when the priority bucket actually changed,
    // so editing a title/deadline doesn't silently reset the score.
    if (updates.priority !== undefined && updates.priority !== current?.priority) {
      payload.pinch_score = updates.priority === 'high' ? 90.0
        : updates.priority === 'low' ? 20.0 : 50.0;
    }

    // Optimistic update so the row reflects the edit immediately.
    setTasks(ts => ts.map(t => t.id === id ? {
      ...t,
      title: updates.title ?? t.title,
      priority: updates.priority ?? t.priority,
      due: updates.deadline ? new Date(updates.deadline).toLocaleString() : t.due,
      deadlineRaw: updates.deadline ?? t.deadlineRaw,
      estimatedHours: updates.estimatedHours ?? t.estimatedHours,
    } : t));

    try {
      const saved = await api.updateTask(id, payload);
      // Trust the server's persisted row as the source of truth, so the UI
      // always shows the value the backend actually stored (fixes stale edits).
      if (saved && saved.id != null) {
        setTasks(ts => ts.map(t => t.id === id ? {
          ...t,
          title: saved.title ?? t.title,
          due: saved.deadline ? new Date(saved.deadline).toLocaleString() : t.due,
          deadlineRaw: saved.deadline ?? t.deadlineRaw,
          estimatedHours: saved.estimated_hours ?? t.estimatedHours,
          pinchScore: saved.pinch_score ?? t.pinchScore,
          priority: saved.pinch_score != null
            ? (saved.pinch_score >= 80 ? 'high' : saved.pinch_score < 40 ? 'low' : 'medium')
            : t.priority,
          interestTag: saved.interest_tag ?? t.interestTag,
        } : t));
      }
      pushToast('Task updated', 'success');
    } catch (e) {
      console.error("Failed to update task:", e);
      pushToast('Could not save changes', 'error', 3200);
      fetchTasksAndBubble(); // resync from server on failure
    }
  };

  const pending = tasks.filter(t => !t.done);
  const done = tasks.filter(t => t.done);

  const interestVaultEntries = [...done]
    .sort((a, b) => (new Date(b.deadlineRaw || 0).getTime() || b.id) - (new Date(a.deadlineRaw || 0).getTime() || a.id))
    .slice(0, 6);

  const activeThemeLabel = activeTheme.replace(/-/g, ' ').toUpperCase();

  // One filter, applied consistently everywhere (color + filter agree).
  const matchesFilter = (t) => matchesPinch(t, pinchFilter);
  const visibleAll = tasks.filter(matchesFilter);
  const visiblePending = pending.filter(matchesFilter);
  const visibleDone = done.filter(matchesFilter);

  const close = () => {
    if (IS_ELECTRON) window.electronAPI.closeDashboard();
    else window.history.back();
  };

  const maximize = () => {
    if (IS_ELECTRON) window.electronAPI.maximizeDashboard();
  };

  const minimize = () => {
    if (IS_ELECTRON) window.electronAPI.minimizeDashboard();
  };

  const handleSendChat = async () => {
    if (!chatInput.trim()) return;
    const userMsg = chatInput.trim();
    setChatInput('');
    setChatMessages(prev => [...prev, { sender: 'user', text: userMsg }]);
    setIsTyping(true);

    try {
      const apiMessages = [...chatMessages, { sender: 'user', text: userMsg }].map(m => ({
        role: m.sender === 'ai' ? 'assistant' : 'user',
        content: m.text
      }));

      const response = await api.sendChatMessage(apiMessages);
      let aiText = '';
      if (typeof response === 'string') {
        aiText = response;
      } else if (response && response.text) {
        aiText = response.text;
      } else if (response && response.message) {
        aiText = response.message;
      } else if (response && response.reply) {
        aiText = response.reply;
      } else {
        aiText = JSON.stringify(response);
      }

      setChatMessages(prev => [
        ...prev,
        {
          sender: 'ai',
          text: aiText,
          pendingActions: Array.isArray(response?.pending_actions) ? response.pending_actions : [],
          pendingDrafts: Array.isArray(response?.pending_drafts) ? response.pending_drafts : [],
          toolsExecuted: Array.isArray(response?.tools_executed) ? response.tools_executed : [],
        },
      ]);
      fetchTasksAndBubble();
      api.getAssistantProposals(false).then(r => setPendingProposalCount(Number(r?.count || 0))).catch(() => {});
    } catch (err) {
      console.error('Chat error:', err);
      setChatMessages(prev => [...prev, { sender: 'ai', text: 'Sorry, I am having trouble connecting to the brain.' }]);
    } finally {
      setIsTyping(false);
    }
  };

  const handleProposalReplacedInChat = (msgIndex, oldId, newProposal, res) => {
    setChatMessages(prev => {
      const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
        ...msg,
        pendingActions: (msg.pendingActions || []).map(a =>
          (a.proposal_id || a.id) === oldId ? { ...a, state: 'cancelled', status: 'cancelled' } : a
        ),
      });
      return [
        ...updated,
        {
          sender: 'ai',
          text: res?.reply || `Updated proposal ready for confirmation: **${newProposal.summary}**.`,
          pendingActions: [newProposal],
          pendingDrafts: [],
          toolsExecuted: [],
        },
      ];
    });
    api.getAssistantProposals(false).then(r => setPendingProposalCount(Number(r?.count || 0))).catch(() => {});
  };

  const handleProposalUpdatedInChat = (msgIndex, updatedProposal, res, replyFallback) => {
    const pid = updatedProposal?.proposal_id || updatedProposal?.id;
    setChatMessages(prev => {
      const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
        ...msg,
        pendingActions: (msg.pendingActions || []).map(a =>
          (a.proposal_id || a.id) === pid ? updatedProposal : a
        ),
      });
      return [...updated, { sender: 'ai', text: res?.reply || res?.error || replyFallback }];
    });
    fetchTasksAndBubble();
    api.getAssistantProposals(false).then(r => setPendingProposalCount(Number(r?.count || 0))).catch(() => {});
  };

  const handleConfirmPendingAction = async (msgIndex, actionId) => {
    setIsTyping(true);
    try {
      const res = await api.confirmAgentAction(actionId);
      setChatMessages(prev => {
        const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
          ...msg,
          pendingActions: (msg.pendingActions || []).map(a => a.id === actionId ? (res.action || { ...a, status: 'executed' }) : a),
        });
        return [...updated, { sender: 'ai', text: res.reply || 'Confirmed and executed.' }];
      });
      fetchTasksAndBubble();
    } catch (err) {
      pushToast('Failed executing action', 'error');
    } finally {
      setIsTyping(false);
    }
  };

  const handleCancelPendingAction = async (msgIndex, actionId) => {
    setIsTyping(true);
    try {
      const res = await api.cancelAgentAction(actionId);
      setChatMessages(prev => {
        const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
          ...msg,
          pendingActions: (msg.pendingActions || []).map(a => a.id === actionId ? (res.action || { ...a, status: 'cancelled' }) : a),
        });
        return [...updated, { sender: 'ai', text: res.reply || 'Cancelled.' }];
      });
    } catch {
      pushToast('Failed cancelling action', 'error');
    } finally {
      setIsTyping(false);
    }
  };

  const handleSyncChatDraft = async (msgIndex, draftId, patch) => {
    const res = await api.updateDraft(draftId, patch);
    const updatedDraft = res?.draft;
    if (updatedDraft) {
      if (msgIndex != null) {
        setChatMessages(prev => prev.map((msg, idx) => idx !== msgIndex ? msg : {
          ...msg,
          pendingDrafts: (msg.pendingDrafts || []).map(d => d.id === draftId ? updatedDraft : d),
        }));
      }
      setOpenDrafts(prev => prev.map(d => (d.id === draftId ? updatedDraft : d)));
    }
    return updatedDraft;
  };

  const handleMakeDraftFromMessage = async (msgIndex, rawText) => {
    const clean = String(rawText || '').trim();
    if (!clean) return;
    setIsTyping(true);
    try {
      const res = await api.createDraft({ rawText: clean, sourceType: 'assistant' });
      const draft = res?.draft;
      if (draft) {
        setOpenDrafts(prev => [draft, ...prev.filter(d => d.id !== draft.id)]);
        setChatMessages(prev => [
          ...prev,
          {
            sender: 'ai',
            text: `Draft ready — review and confirm when it looks right.`,
            pendingDrafts: [draft],
            pendingActions: [],
            toolsExecuted: ['create_task'],
          },
        ]);
      }
    } catch {
      pushToast('Could not create draft from message', 'error');
    } finally {
      setIsTyping(false);
    }
  };

  const handleConfirmDraft = async (msgIndex, draft, patch = {}, allowNoDeadline = false) => {
    setIsTyping(true);
    try {
      const updatedRes = await api.updateDraft(draft.id, patch);
      const latest = updatedRes?.draft || draft;
      const res = await api.confirmDraft(latest.id, Boolean(allowNoDeadline || latest.no_deadline_confirmed));
      if (msgIndex != null) {
        setChatMessages(prev => {
          const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
            ...msg,
            pendingDrafts: (msg.pendingDrafts || []).map(d => d.id === draft.id ? (res.draft || { ...latest, status: 'confirmed' }) : d),
          });
          return [...updated, { sender: 'ai', text: `Confirmed — created **${res.draft?.title || latest.title}**.` }];
        });
      }
      setOpenDrafts(prev => prev.filter(d => d.id !== draft.id));
      fetchTasksAndBubble();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Please check the deadline and effort before confirming.';
      pushToast(msg, 'error');
      throw err;
    } finally {
      setIsTyping(false);
    }
  };

  const handleDiscardDraft = async (msgIndex, draftId) => {
    setIsTyping(true);
    try {
      const res = await api.discardDraft(draftId);
      if (msgIndex != null) {
        setChatMessages(prev => {
          const updated = prev.map((msg, idx) => idx !== msgIndex ? msg : {
            ...msg,
            pendingDrafts: (msg.pendingDrafts || []).map(d => d.id === draftId ? (res.draft || { ...d, status: 'discarded' }) : d),
          });
          return [...updated, { sender: 'ai', text: `Discarded draft **${res.draft?.title || ''}**. Nothing was saved.` }];
        });
      }
      setOpenDrafts(prev => prev.filter(d => d.id !== draftId));
    } catch {
      pushToast('Failed discarding draft', 'error');
    } finally {
      setIsTyping(false);
    }
  };

  const handleModalSyncDraft = async (draftId, patch) => {
    const res = await api.updateDraft(draftId, patch);
    if (res?.draft) {
      setModalDraft(res.draft);
      setOpenDrafts(prev => prev.map(d => (d.id === draftId ? res.draft : d)));
    }
    return res?.draft || null;
  };

  const handleModalConfirmDraft = async (draft, patch, allowNoDeadline) => {
    const upd = await api.updateDraft(draft.id, patch);
    const latest = upd?.draft || draft;
    const res = await api.confirmDraft(latest.id, Boolean(allowNoDeadline || latest.no_deadline_confirmed));
    setModalDraft(res?.draft || { ...latest, status: 'confirmed' });
    setOpenDrafts(prev => prev.filter(d => d.id !== draft.id));
    await fetchTasksAndBubble();
    pushToast(`Created "${res?.draft?.title || latest.title}"`, 'success');
    setTimeout(() => {
      setShowAddTaskModal(false);
      setAddTaskView('options');
      setModalDraft(null);
    }, 450);
  };

  const handleModalDiscardDraft = async (draftId) => {
    await api.discardDraft(draftId);
    setOpenDrafts(prev => prev.filter(d => d.id !== draftId));
    pushToast('Draft discarded', 'info');
    setShowAddTaskModal(false);
    setAddTaskView('options');
    setModalDraft(null);
  };

  return (
    <div className="dp-shell d-root">
      {showLanguageOnboarding && (
        <LanguageOnboarding onComplete={() => setShowLanguageOnboarding(false)} />
      )}

      {IS_ELECTRON && (
        <>
          <div className="dp-electron-drag-strip" aria-hidden="true" />
          <div className="dp-electron-controls">
            <button type="button" className="dp-win-btn" onClick={minimize} aria-label="Minimize"><IconMinus /></button>
            <button type="button" className="dp-win-btn" onClick={maximize} aria-label="Maximize"><IconMaximize /></button>
            <button type="button" className="dp-win-btn dp-win-btn--close" onClick={close} aria-label="Close"><IconClose /></button>
          </div>
        </>
      )}

      {/* ── Unified Interface System v1.1 Purple Rail (232px) ── */}
      <AppRail
        activeTab={tab}
        onSelectTab={setTab}
        userName={userName}
        accountSub={t('nav.personalAccount')}
      />

      {showFloatingPlayer && !isPlayerDismissed && (
        <div className="d-floating-player">
          {(() => {
            const ownedSounds = SHOP_ITEMS.filter(item => item.type === 'Music' && unlockedShopItems.includes(item.id));
            const mixIds = customMixes.map(mix => `mix:${mix.id}`);
            const ordered = [...ownedSounds.map(s => s.id), ...mixIds];
            const displayMusic = activeMusic && activeMusic !== 'none' ? activeMusic : lastActiveMusic;
            const idx = displayMusic ? ordered.indexOf(displayMusic) : -1;
            const currentLabel = displayMusic ? getMusicLabel(displayMusic) : t('audioLab.noAudio');
            return (
              <div className="d-floating-player-inner">
                <button
                  className={`d-floating-player-icon${audioPlayerRef.current ? ' playing' : ''}`}
                  onClick={() => {
                    if (audioPlayerRef.current) {
                      setActiveMusic('none');
                      localStorage.setItem('dopapal_active_music_v1', 'none');
                    } else {
                      setIsPlayerDismissed(false);
                      setActiveMusic(activeMusic);
                      localStorage.setItem('dopapal_active_music_v1', activeMusic);
                    }
                  }}
                  title="Toggle Play"
                >
                  <IconMusic />
                </button>

                <div className="d-floating-track-meta">
                  <button
                    className="d-floating-player-name"
                    onClick={() => setTab('audio-lab')}
                    title={currentLabel}
                  >
                    {currentLabel}
                  </button>
                  <span className="d-floating-player-status">{
                    isAudioPlaying ? t('audioLab.nowPlaying') :
                      activeMusic && activeMusic !== 'none' ? t('audioLab.readyToPlay') :
                        t('audioLab.stopped')
                  }</span>
                </div>

                <button
                  className="d-floating-player-close"
                  onClick={() => {
                    setShowFloatingPlayer(false);
                    setIsPlayerDismissed(true);
                    setLastActiveMusic(null);
                  }}
                  title="Close player"
                >
                  ✕
                </button>

                <div className="d-floating-player-controls">
                  <button
                    className="d-player-prev"
                    onClick={() => {
                      if (ordered.length === 0) return;
                      const nextIdx = idx > 0 ? idx - 1 : ordered.length - 1;
                      setActiveMusic(ordered[nextIdx]);
                      localStorage.setItem('dopapal_active_music_v1', ordered[nextIdx]);
                    }}
                    title="Previous"
                  >
                    ⏮
                  </button>
                  <button
                    className="d-player-play"
                    onClick={() => {
                      if (!audioPlayerRef.current) {
                        setIsPlayerDismissed(false);
                        const toPlay = displayMusic || activeMusic || (ordered[0] || 'none');
                        setActiveMusic(toPlay);
                        localStorage.setItem('dopapal_active_music_v1', toPlay);
                      } else {
                        setActiveMusic('none');
                        localStorage.setItem('dopapal_active_music_v1', 'none');
                      }
                    }}
                    title={audioPlayerRef.current ? 'Pause' : 'Play'}
                  >
                    {audioPlayerRef.current ? '⏸' : '▶'}
                  </button>
                  <button
                    className="d-player-next"
                    onClick={() => {
                      if (ordered.length === 0) return;
                      const nextIdx = idx < ordered.length - 1 ? idx + 1 : 0;
                      setActiveMusic(ordered[nextIdx]);
                      localStorage.setItem('dopapal_active_music_v1', ordered[nextIdx]);
                    }}
                    title="Next"
                  >
                    ⏭
                  </button>
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {/* ── Main content scroll viewport ──────────────────────────────── */}
      <main className="dp-shell-main">

        {/* ══ TODAY TAB (Flow 8 Phase 1 reference screen 4-today/37-today-b.svg) ══ */}
        {tab === 'home' && (
          <TodayView
            onTasksChanged={fetchTasksAndBubble}
            onOpenSyncQueue={() => setTab('sync-queue')}
            onOpenAssistant={() => setTab('assistant')}
            onOpenAddModal={() => {
              setShowAddTaskModal(true);
              setAddTaskView('options');
            }}
          />
        )}

        {/* ══ WEEK / HABITS / VAULT RAIL SURFACES (Phase 3 folders 10, 11, 12) ══ */}
        {tab === 'week' && (
          <div className="dp-phase3-placeholder">
            <span className="dp-phase3-kicker">{t('nav.week')}</span>
            <h1 className="dp-phase3-title">{t('nav.week')}</h1>
            <div className="dp-phase3-card">
              <p className="dp-phase3-note">{t('shell.phase3Soon')}</p>
              <div className="dp-phase3-links">
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('home')}>{t('nav.today')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('tasks')}>{t('nav.tasks')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('sync-queue')}>{t('nav.syncQueue')}</button>
              </div>
            </div>
          </div>
        )}

        {tab === 'habits' && (
          <div className="dp-phase3-placeholder">
            <span className="dp-phase3-kicker">{t('nav.habits')}</span>
            <h1 className="dp-phase3-title">{t('nav.habits')}</h1>
            <div className="dp-phase3-card">
              <p className="dp-phase3-note">{t('shell.phase3Soon')}</p>
              <div className="dp-phase3-links">
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('home')}>{t('nav.today')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('focus-orb')}>{t('nav.focusOrb')}</button>
              </div>
            </div>
          </div>
        )}

        {tab === 'vault' && (
          <div className="dp-phase3-placeholder">
            <span className="dp-phase3-kicker">{t('nav.vault')}</span>
            <h1 className="dp-phase3-title">{t('nav.vault')}</h1>
            <div className="dp-phase3-card">
              {interestVaultEntries.length === 0 ? (
                <p className="dp-phase3-note">{t('shell.phase3Soon')}</p>
              ) : (
                <div className="d-shop-vault">
                  {interestVaultEntries.map(task => (
                    <div key={task.id} className="d-shop-vault-item">
                      <span className="d-shop-vault-dot" style={{ background: getInterestDotColor(task) }} />
                      <div>
                        <div className="d-shop-vault-label">{formatVaultCaption(task)}</div>
                        <div className="d-shop-vault-meta">{task.priority ? `${task.priority.charAt(0).toUpperCase() + task.priority.slice(1)}` : ''}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="dp-phase3-links">
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('assistant')}>{t('nav.assistant')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('proposals')}>{t('nav.proposals')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('focus-orb')}>{t('nav.focusOrb')}</button>
              </div>
            </div>
          </div>
        )}

        {/* ══ SYNC QUEUE TAB (Flow 4: Screen 7 of 13 — SRS v1.4 FR-SYN-01..13) ══ */}
        {tab === 'sync-queue' && (
          <SyncQueueView onTasksChanged={fetchTasksAndBubble} />
        )}

        {/* ══ TASKS TAB (Flow 8 — SRS v1.4 FR-TSK-01..16, protected 5-tasks) ══ */}
        {tab === 'tasks' && (
          <TasksView
            onOpenAddTask={() => {
              setShowAddTaskModal(true);
              setAddTaskView('options');
            }}
            onTasksChanged={fetchTasksAndBubble}
          />
        )}

        {/* ══ ACCOUNT / PROFILE TAB ══ */}
        {tab === 'profile' && (
          <div className="d-section fade-in" style={{ padding: 'var(--content-pad-top) var(--content-pad-inline-end) var(--content-pad-bottom) var(--content-pad-inline-start)' }}>
            <div className="d-card">
              <div className="d-card-header"><IconUser /><span>{t('nav.profile')}</span></div>
              <div className="dp-phase3-links" style={{ marginBottom: 8 }}>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('assistant')}>{t('nav.assistant')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('proposals')}>{t('nav.proposals')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('sync-queue')}>{t('nav.syncQueue')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('focus-orb')}>{t('nav.focusOrb')}</button>
                <button type="button" className="dp-phase3-link-btn" onClick={() => setTab('settings')}>{t('nav.settings')}</button>
              </div>
              <p className="d-field-help">This is your personal summary page. Use Account in Settings to edit the profile details that appear here.</p>

                <div className="d-profile-hero">
                  <div className="d-profile-hero-avatar">{USER.avatar}</div>
                  <div className="d-profile-hero-copy">
                    <h2 className="d-card-title">{userName}</h2>
                    <p className="d-card-reason">{USER.email}</p>
                    <div className="d-profile-tags">
                      <span className="d-badge d-badge--accent">{USER.level.toUpperCase()}</span>
                      <span className="d-badge">LANGUAGE: {String(lang || 'en').toUpperCase()}</span>
                      <span className="d-badge">THEME: {activeThemeLabel}</span>
                    </div>
                  </div>
                </div>

                <div className="d-profile-stats">
                  <div className="d-profile-stat">
                    <span className="d-field-label">Day streak</span>
                    <strong>{streak}</strong>
                    <p className="d-field-help">Consecutive days with completed progress.</p>
                  </div>
                  <div className="d-profile-stat">
                    <span className="d-field-label">XP</span>
                    <strong>{userXp}</strong>
                    <p className="d-field-help">Your accumulated progress currency for themes and customization.</p>
                  </div>
                  <div className="d-profile-stat">
                    <span className="d-field-label">Completed tasks</span>
                    <strong>{done.length}</strong>
                    <p className="d-field-help">Tasks you have already finished and archived.</p>
                  </div>
                  <div className="d-profile-stat">
                    <span className="d-field-label">Remaining tasks</span>
                    <strong>{pending.length}</strong>
                    <p className="d-field-help">Tasks still waiting for your attention.</p>
                  </div>
                  <div className="d-profile-stat">
                    <span className="d-field-label">Themes unlocked</span>
                    <strong>{unlockedThemes.length}</strong>
                    <p className="d-field-help">How many visual themes you have already earned.</p>
                  </div>
                  <div className="d-profile-stat">
                    <span className="d-field-label">Sync connections</span>
                    <strong>{integrationStatuses.filter(status => status.connected).length}</strong>
                    <p className="d-field-help">Connected services currently available for sync.</p>
                  </div>
                </div>

                <div className="d-settings-grid">
                  <div>
                    <span className="d-field-label">Active music</span>
                    <p className="d-field-help">The currently selected background sound profile, or none if nothing is active.</p>
                    <div className="d-integration-summary">
                      <div><span className="d-integration-label">Music</span><strong>{activeMusic}</strong></div>
                    </div>
                    <div className="d-settings-pills" style={{ marginTop: 12 }}>
                      {['Manual', 'Loop one', 'Auto cycle'].map(mode => (
                        <button
                          key={mode}
                          className={`d-pill${audioMode === mode ? ' active' : ''}`}
                          onClick={() => {
                            setAudioMode(mode);
                            localStorage.setItem('dopapal_audio_mode_v1', mode);
                          }}
                        >
                          {mode}
                        </button>
                      ))}
                    </div>
                    <div style={{ marginTop: 14 }}>
                      <span className="d-field-label">Audio volume</span>
                      <input
                        type="range"
                        min="0"
                        max="1"
                        step="0.01"
                        value={audioVolume}
                        onChange={e => {
                          const next = parseFloat(e.target.value);
                          setAudioVolume(next);
                          localStorage.setItem('dopapal_audio_volume_v1', String(next));
                        }}
                        style={{ width: '100%', marginTop: 8 }}
                      />
                    </div>
                  </div>
                  <div>
                    <span className="d-field-label">Active visual</span>
                    <p className="d-field-help">The visual customization currently applied to the app shell.</p>
                    <div className="d-integration-summary">
                      <div><span className="d-integration-label">Visual</span><strong>{activeVisual}</strong></div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {tab === 'account' && (
            <div className="d-section fade-in">
              <h1 className="d-h1">Account</h1>

              {/* Profile card */}
              <div className="d-card d-profile-card">
                <div className="d-avatar">{USER.avatar}</div>
                <div className="d-profile-info">
                  {isEditingName ? (
                    <input
                      type="text"
                      value={userName}
                      onChange={(e) => setUserName(e.target.value)}
                      onBlur={() => { setIsEditingName(false); localStorage.setItem('dopapal_username', userName); }}
                      onKeyDown={(e) => { if (e.key === 'Enter') { setIsEditingName(false); localStorage.setItem('dopapal_username', userName); } }}
                      autoFocus
                      style={{ background: 'transparent', border: 'none', borderBottom: '1px solid var(--accent)', color: 'var(--ink-primary, var(--text))', fontSize: '20px', fontWeight: 'bold', outline: 'none', width: '100%', marginBottom: '4px' }}
                    />
                  ) : (
                    <h2 className="d-profile-name" onClick={() => setIsEditingName(true)} style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '8px' }} title="Click to edit">
                      {userName} <span style={{ fontSize: '12px', opacity: 0.5 }}>✎</span>
                    </h2>
                  )}
                  <p className="d-profile-email">{USER.email}</p>
                  <span className="d-badge d-badge--accent">{USER.level}</span>
                </div>
              </div>

              {/* XP bar */}
              <div className="d-card">
                <div className="d-card-header"><IconSparkle /><span>Progress</span></div>
                <div className="d-xp-row">
                  <span className="d-xp-label">XP</span>
                  <div className="d-xp-bar">
                    <div className="d-xp-fill" style={{ width: `${Math.min(100, (userXp / 5000) * 100)}%` }} />
                  </div>
                  <span className="d-xp-label">{userXp}/5000</span>
                </div>
                <div className="d-stats-row">
                  <div className="d-stat">
                    <span className="d-stat-val">{streak}</span>
                    <span className="d-stat-lbl">Day Streak</span>
                  </div>
                  <div className="d-stat">
                    <span className="d-stat-val">{done.length}</span>
                    <span className="d-stat-lbl">Completed</span>
                  </div>
                  <div className="d-stat">
                    <span className="d-stat-val">{pending.length}</span>
                    <span className="d-stat-lbl">Remaining</span>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* ══ SETTINGS TAB (Flow 11 — SRS v1.4 FR-SET-01..09, warm paper rebuild) ══ */}
          {tab === 'settings' && (
            <SettingsView
              integrationStatuses={integrationStatuses}
              integrationSaving={integrationSaving}
              integrationMessage={integrationMessage}
              unlockedThemes={unlockedThemes}
              onConnectGoogle={connectGoogle}
              onDisconnectGoogle={disconnectGoogle}
              onConnectNotion={connectNotion}
              onDisconnectNotion={disconnectNotion}
              onConnectJira={connectJira}
              onDisconnectJira={disconnectJira}
              onOpenSyncSettings={openSyncSettings}
              onOpenLanguageChooser={() => setShowLanguageOnboarding(true)}
              onAccountNameUpdated={(newName) => {
                setUserName(newName);
                try { localStorage.setItem('dopapal_username', newName); } catch {}
              }}
              onAccountDeleted={() => {
                fetchTasksAndBubble();
                fetchIntegrations();
              }}
            />
          )}

          {tab === 'proposals' && (
            <PendingProposalsView onTasksChanged={fetchTasksAndBubble} />
          )}

          {tab === 'assistant' && (
            <div className="ai-chat-root fade-in">
              {/* ── Header (UI/UX v1.4 warm paper + DopaPalOrb, zero neon/pulse) ── */}
              <div className="ai-chat-header">
                <div className="ai-chat-header-inner" style={{ justifyContent: 'space-between', width: '100%' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                    <div className="ai-avatar-orb" aria-hidden="true">
                      <DopaPalOrb
                        state={isTyping ? 'thinking' : 'idle'}
                        material={orbMaterial}
                        paletteId={orbPalette}
                        size={44}
                        reducedMotion={reducedMotion}
                      />
                    </div>
                    <div>
                      <h1 className="ai-title">{t('assistant.title')}</h1>
                      <p className="ai-subtitle">{t('assistant.subtitle')}</p>
                    </div>
                  </div>
                  <div className="dp-ast-subnav" role="tablist" aria-label={t('assistant.title')}>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={assistantView === 'chat'}
                      className={`dp-ast-subnav-btn${assistantView === 'chat' ? ' active' : ''}`}
                      onClick={() => setAssistantView('chat')}
                    >
                      {t('assistant.tabConversation')}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={assistantView === 'proposals'}
                      className={`dp-ast-subnav-btn${assistantView === 'proposals' ? ' active' : ''}`}
                      onClick={() => {
                        setAssistantView('proposals');
                        api.getAssistantProposals(false).then(r => setPendingProposalCount(Number(r?.count || 0))).catch(() => {});
                      }}
                    >
                      {t('assistant.tabPending')}{pendingProposalCount > 0 ? ` (${pendingProposalCount})` : ''}
                    </button>
                  </div>
                </div>
              </div>

              {assistantView === 'proposals' ? (
                <div style={{ flex: 1, overflowY: 'auto' }}>
                  <PendingProposalsView embedded onTasksChanged={fetchTasksAndBubble} />
                </div>
              ) : (
                <>
              {/* ── Messages ── */}
              <div className="ai-messages-area">
                {(() => {
                  const shownDraftIds = new Set(
                    chatMessages.flatMap(m => (m.pendingDrafts || []).map(d => d.id))
                  );
                  const recoveredDrafts = openDrafts.filter(d => !shownDraftIds.has(d.id));
                  if (recoveredDrafts.length === 0) return null;
                  return (
                    <div className="ai-recovered-drafts">
                      <div className="ai-recovered-label">{t('assistant.openDraftsEarlier')}</div>
                      {recoveredDrafts.map(draft => (
                        <DraftCard
                          key={draft.id}
                          draft={draft}
                          disabled={isTyping}
                          onSyncDraft={(id, patch) => handleSyncChatDraft(null, id, patch)}
                          onConfirm={(d, patch, noDl) => handleConfirmDraft(null, d, patch, noDl)}
                          onDiscard={(id) => handleDiscardDraft(null, id)}
                        />
                      ))}
                    </div>
                  );
                })()}

                {chatMessages.length === 0 && (
                  <div className="ai-empty-state">
                    <DopaPalOrb
                      state="idle"
                      material={orbMaterial}
                      paletteId={orbPalette}
                      size={88}
                      reducedMotion={reducedMotion}
                    />
                    <p className="ai-empty-title">{t('assistant.emptyTitle')}</p>
                    <p className="ai-empty-sub">{t('assistant.emptySub')}</p>
                    <div className="ai-suggestions">
                      {[t('assistant.chip1'), t('assistant.chip2'), t('assistant.chip3')].map(s => (
                        <button key={s} className="ai-suggestion-chip" onClick={() => { setChatInput(s); }}>
                          {s}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                {chatMessages.map((m, i) => (
                  <div key={i} className={`ai-message ai-message--${m.sender}`}>
                    {m.sender === 'ai' && (
                      <div className="ai-msg-avatar ai-msg-avatar--orb" aria-hidden="true">
                        <DopaPalOrb
                          state="idle"
                          material={orbMaterial}
                          paletteId={orbPalette}
                          size={28}
                          reducedMotion={reducedMotion}
                        />
                      </div>
                    )}
                    <div className="ai-msg-bubble">
                      {m.sender === 'ai' ? <MarkdownRenderer content={m.text} /> : (
                        <div className="ai-user-msg-wrap">
                          <span>{m.text}</span>
                          <button
                            type="button"
                            className="ai-make-task-btn"
                            disabled={isTyping}
                            title="Turn this message into a task draft (FR-CAP-02)"
                            onClick={() => handleMakeDraftFromMessage(i, m.text)}
                          >
                            {t('assistant.makeTask')}
                          </button>
                        </div>
                      )}
                      {Array.isArray(m.toolsExecuted) && m.toolsExecuted.length > 0 && (
                        <div className="ai-tools-row">
                          {m.toolsExecuted.map((toolName, tidx) => (
                            <span key={`${toolName}-${tidx}`} className="ai-tool-pill">{toolName}</span>
                          ))}
                        </div>
                      )}
                      {Array.isArray(m.pendingDrafts) && m.pendingDrafts.length > 0 && (
                        <div className="ai-confirm-stack">
                          {m.pendingDrafts.map((draft) => (
                            <DraftCard
                              key={draft.id}
                              draft={draft}
                              disabled={isTyping}
                              onSyncDraft={(id, patch) => handleSyncChatDraft(i, id, patch)}
                              onConfirm={(d, patch, noDl) => handleConfirmDraft(i, d, patch, noDl)}
                              onDiscard={(id) => handleDiscardDraft(i, id)}
                            />
                          ))}
                        </div>
                      )}
                      {Array.isArray(m.pendingActions) && m.pendingActions.length > 0 && (
                        <div className="ai-confirm-stack">
                          {m.pendingActions.map((act) => (
                            <ProposalCard
                              key={act.proposal_id || act.id}
                              proposal={act}
                              disabled={isTyping}
                              onAccepted={(updated, res) =>
                                handleProposalUpdatedInChat(i, updated, res, 'Proposal applied.')
                              }
                              onCancelled={(updated, res) =>
                                handleProposalUpdatedInChat(i, updated, res, 'Cancelled. Nothing was changed.')
                              }
                              onProposalReplaced={(oldId, newProp, res) =>
                                handleProposalReplacedInChat(i, oldId, newProp, res)
                              }
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                {isTyping && (
                  <div className="ai-message ai-message--ai">
                    <div className="ai-msg-avatar ai-msg-avatar--orb" aria-hidden="true">
                      <DopaPalOrb
                        state="thinking"
                        material={orbMaterial}
                        paletteId={orbPalette}
                        size={28}
                        reducedMotion={reducedMotion}
                      />
                    </div>
                    <div className="ai-msg-bubble ai-typing-bubble">
                      <span className="ai-typing-label">{t('assistant.thinking')}</span>
                    </div>
                  </div>
                )}
                <div ref={chatEndRef} />
              </div>

              {/* ── Input bar ── */}
              <div className="ai-input-bar">
                <div className="ai-input-wrap">
                  <input
                    type="text"
                    value={chatInput}
                    onChange={e => setChatInput(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && handleSendChat()}
                    placeholder={t('assistant.inputPlaceholder')}
                    className="ai-input"
                  />
                  <button
                    onClick={handleSendChat}
                    disabled={!chatInput.trim() || isTyping}
                    className={`ai-send-btn${chatInput.trim() && !isTyping ? ' active' : ''}`}
                    title={t('common.send')}
                  >
                    <IconSend />
                  </button>
                </div>
              </div>
                </>
              )}
            </div>
          )}

          {tab === 'focus-orb' && (
            <FocusOrbPanel onSyncDashboard={fetchTasksAndBubble} pushToast={pushToast} />
          )}

          {tab === 'integrations' && (
            <div className="d-section fade-in" style={{ display: 'flex', flexDirection: 'column', height: '100%', padding: '10px 0' }}>
              <div className="d-section-header" style={{ padding: '0 24px 12px 24px', borderBottom: '1px solid var(--border)', marginBottom: '0' }}>
                <h1 className="d-h1" style={{ margin: 0, fontSize: '18px' }}>Integrations</h1>
                <span className="d-badge d-badge--accent">
                  {integrationStatuses.filter(status => status.connected).length}/{INTEGRATION_PROVIDERS.length} connected
                </span>
              </div>

              <div className="d-integrations-layout">
                <div className="d-card d-integrations-list">
                  <div className="d-card-header"><IconLink /><span>Providers</span></div>
                  {INTEGRATION_PROVIDERS.map(provider => {
                    const status = getIntegrationStatus(provider.id);
                    return (
                      <button
                        key={provider.id}
                        className={`d-integration-provider${selectedProvider === provider.id ? ' active' : ''}`}
                        onClick={() => {
                          setSelectedProvider(provider.id);
                          setIntegrationMessage('');
                        }}
                      >
                        <span className="d-integration-dot" style={{ background: status.connected ? 'var(--success)' : 'var(--text3)' }} />
                        <span>{provider.name}</span>
                        <span className={`d-integration-status ${status.connected ? 'connected' : ''}`}>
                          {status.connected ? (status.is_expired ? 'Needs refresh' : 'Connected') : 'Off'}
                        </span>
                      </button>
                    );
                  })}
                </div>

                <div className="d-card d-integrations-detail">
                  {(() => {
                    const provider = INTEGRATION_PROVIDERS.find(p => p.id === selectedProvider) || INTEGRATION_PROVIDERS[0];
                    const status = getIntegrationStatus(provider.id);
                    const expiresAt = status.expires_at ? new Date(status.expires_at).toLocaleString() : 'Not connected';
                    return (
                      <>
                        <div className="d-card-header">
                          <IconLink />
                          <span>{provider.name}</span>
                          <span className={`d-chip ${status.connected ? '' : 'd-chip--muted'}`}>
                            {status.connected ? (status.is_expired ? 'Needs refresh' : 'Connected') : 'Disconnected'}
                          </span>
                        </div>

                        <div className="d-integration-summary">
                          <div>
                            <span className="d-integration-label">Expires</span>
                            <strong>{expiresAt}</strong>
                          </div>
                          <div>
                            <span className="d-integration-label">{provider.settingLabel}</span>
                            <strong>{status.settings?.[provider.settingKey] || 'None'}</strong>
                          </div>
                        </div>

                        {provider.id === 'google' ? (
                          <div className="d-modal-form">
                            <p className="d-field-help">Connect your Google account to sync Calendar events and scan Gmail for tasks.</p>
                            <button className="d-btn d-btn--primary" onClick={connectGoogle} disabled={!!integrationSaving} style={{ alignSelf: 'stretch' }}>
                              {integrationSaving === 'google' ? 'Connecting...' : (status.connected ? 'Reconnect Google' : 'Connect with Google')}
                            </button>
                          </div>
                        ) : provider.id === 'notion' ? (
                          <div className="d-modal-form">
                            <p className="d-field-help">Connect your Notion workspace to import database items as tasks.</p>
                            <button className="d-btn d-btn--primary" onClick={connectNotion} disabled={!!integrationSaving} style={{ alignSelf: 'stretch' }}>
                              {integrationSaving === 'notion' ? 'Connecting...' : (status.connected ? 'Reconnect Notion' : 'Connect with Notion')}
                            </button>
                          </div>
                        ) : provider.id === 'jira' ? (
                          <div className="d-modal-form">
                            <p className="d-field-help">Connect your Jira workspace to sync issues as tasks.</p>
                            <button className="d-btn d-btn--primary" onClick={connectJira} disabled={!!integrationSaving} style={{ alignSelf: 'stretch' }}>
                              {integrationSaving === 'jira' ? 'Connecting...' : (status.connected ? 'Reconnect Jira' : 'Connect with Jira')}
                            </button>
                          </div>
                        ) : (
                          <form className="d-modal-form" onSubmit={submitIntegration}>
                            <input
                              className="d-input"
                              type="password"
                              placeholder={provider.tokenLabel}
                              value={integrationForm.accessToken}
                              onChange={e => setIntegrationForm({ ...integrationForm, accessToken: e.target.value })}
                            />
                            <input
                              className="d-input"
                              type="password"
                              placeholder="Refresh token (optional)"
                              value={integrationForm.refreshToken}
                              onChange={e => setIntegrationForm({ ...integrationForm, refreshToken: e.target.value })}
                            />
                            <div className="d-integration-form-grid">
                              <input
                                className="d-input"
                                placeholder={provider.settingLabel}
                                value={integrationForm.settingValue}
                                onChange={e => setIntegrationForm({ ...integrationForm, settingValue: e.target.value })}
                              />
                              <input
                                className="d-input"
                                type="number"
                                min="60"
                                step="60"
                                value={integrationForm.expiresInSeconds}
                                onChange={e => setIntegrationForm({ ...integrationForm, expiresInSeconds: e.target.value })}
                                title="Token lifetime in seconds"
                              />
                            </div>
                            <button className="d-btn d-btn--primary" disabled={integrationSaving || !integrationForm.accessToken.trim()} style={{ alignSelf: 'stretch' }}>
                              {integrationSaving ? 'Saving...' : `Connect ${provider.name}`}
                            </button>
                          </form>
                        )}

                        {integrationMessage && (
                          <div className="d-integration-message">{integrationMessage}</div>
                        )}
                      </>
                    );
                  })()}
                </div>
              </div>
            </div>
          )}

          {tab === 'audio-lab' && (
            <div className="d-section fade-in" style={{ gap: '20px' }}>
              <div className="d-section-header" style={{ paddingBottom: '12px', borderBottom: '1px solid var(--border)' }}>
                <div>
                  <h1 className="d-h1" style={{ margin: 0 }}>{t('audioLab.title')}</h1>
                  <p className="d-sub">{t('audioLab.subtitle')}</p>
                </div>
              </div>

              <div className="audio-lab-top-grid">
                <div className="audio-lab-panel">
                  <div>
                    <div style={{ fontSize: '12px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.4px', color: 'var(--text3)', marginBottom: '8px' }}>{t('audioLab.currentSound')}</div>
                    <strong style={{ fontSize: '16px', color: 'var(--accent)' }}>
                      {activeMusic === 'none'
                        ? t('common.none')
                        : activeMusic === 'music-brown-noise'
                          ? t('audioLab.sound.brownNoise')
                          : activeMusic === 'music-lofi'
                            ? t('audioLab.sound.lofi')
                            : activeMusic === 'music-rain'
                              ? t('audioLab.sound.rain')
                              : (SHOP_ITEMS.find(item => item.id === activeMusic)?.name || activeMusic)}
                    </strong>
                  </div>
                  <button
                    className="d-btn d-btn--secondary"
                    onClick={() => { setActiveMusic('none'); localStorage.setItem('dopapal_active_music_v1', 'none'); }}
                    style={{ alignSelf: 'flex-start' }}
                  >
                    {t('audioLab.stopAudio')}
                  </button>
                </div>

                <div className="audio-lab-panel">
                  <div style={{ fontSize: '12px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.4px', color: 'var(--text3)', marginBottom: '12px' }}>{t('audioLab.playbackMode')}</div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '8px' }}>
                    {[
                      { id: 'Forever', label: t('audioLab.modeForever') },
                      { id: 'Timed loop', label: t('audioLab.modeTimed') },
                    ].map(modeOpt => (
                      <button
                        key={modeOpt.id}
                        className={`d-pill${audioMode === modeOpt.id ? ' active' : ''}`}
                        onClick={() => {
                          setAudioMode(modeOpt.id);
                          localStorage.setItem('dopapal_audio_mode_v1', modeOpt.id);
                        }}
                        type="button"
                        style={{ padding: '10px 12px' }}
                      >
                        {modeOpt.label}
                      </button>
                    ))}
                  </div>
                  {audioMode === 'Timed loop' && (
                    <div style={{ marginTop: 12, display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
                      <label style={{ fontSize: '12px', color: 'var(--text3)', minWidth: 120, display: 'flex', alignItems: 'center', gap: '8px' }}>
                        {t('audioLab.durationMinutes')}
                        <input
                          type="number"
                          min="1"
                          value={audioLoopDuration}
                          onChange={e => {
                            const next = Math.max(1, parseInt(e.target.value, 10) || 1);
                            setAudioLoopDuration(next);
                            localStorage.setItem('dopapal_audio_loop_duration_v1', next);
                          }}
                          style={{ width: '72px', padding: '8px 10px', borderRadius: '10px', border: `1px solid ${overlayColor(0.18)}`, background: 'var(--surface)', color: 'var(--text)' }}
                        />
                      </label>
                      <span style={{ color: 'var(--text3)', fontSize: '12px' }}>
                        {t('audioLab.willStopAfter', { duration: tp('plural.minutes', audioLoopDuration) })}
                      </span>
                    </div>
                  )}
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>

                <div>
                  <div style={{ fontSize: '12px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.4px', color: 'var(--text3)', marginBottom: '12px' }}>{t('audioLab.volume')}</div>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    value={audioVolume}
                    onChange={e => {
                      const vol = parseFloat(e.target.value);
                      setAudioVolume(vol);
                      localStorage.setItem('dopapal_audio_volume_v1', vol);
                    }}
                    style={{ width: '100%', cursor: 'pointer', accentColor: 'var(--accent)' }}
                  />
                  <div style={{ marginTop: '8px', color: 'var(--text3)', fontSize: '12px', textAlign: 'end' }}>{Math.round(audioVolume * 100)}%</div>
                </div>

                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: '14px', flexWrap: 'wrap' }}>
                    <div>
                      <div className="audio-lab-section-label">{t('audioLab.ownedSounds')}</div>
                      <div className="audio-lab-section-note">{t('audioLab.ownedSoundsSub')}</div>
                    </div>
                  </div>

                  <div className="audio-lab-grid">
                    {ownedMusicItems.map(item => {
                      const isActiveSound = activeMusic === item.id;
                      const locName = item.id === 'music-brown-noise'
                        ? t('audioLab.sound.brownNoise')
                        : item.id === 'music-lofi'
                          ? t('audioLab.sound.lofi')
                          : item.id === 'music-rain'
                            ? t('audioLab.sound.rain')
                            : item.name;
                      const locDesc = item.id === 'music-brown-noise'
                        ? t('audioLab.sound.brownNoiseDesc')
                        : item.id === 'music-lofi'
                          ? t('audioLab.sound.lofiDesc')
                          : item.id === 'music-rain'
                            ? t('audioLab.sound.rainDesc')
                            : item.description;
                      return (
                        <div
                          key={item.id}
                          className={`audio-lab-cartridge${isActiveSound ? ' active' : ''}`}
                          onClick={() => handleOwnedItemSelection(item)}
                          style={{ textAlign: 'start' }}
                        >
                          <div className="audio-lab-cartridge-head">
                            <div className="audio-lab-cartridge-left">
                              <div className="audio-lab-cartridge-icon" style={{ background: item.accent ? 'var(--color-soft-bg)' : overlayColor(0.08), color: item.accent || 'var(--accent)' }}>
                                {isActiveSound ? <IconEqualizer size={18} /> : <IconMusic size={18} />}
                              </div>
                              <div className="audio-lab-cartridge-text">
                                <div className="audio-lab-cartridge-title">{locName}</div>
                                <div className="audio-lab-cartridge-meta">{locDesc}</div>
                              </div>
                            </div>
                            <div className="audio-lab-cartridge-actions">
                              <button
                                type="button"
                                className="audio-lab-cartridge-button"
                                onClick={e => {
                                  e.stopPropagation();
                                  handleOwnedItemSelection(item);
                                }}
                                title={isActiveSound ? t('audioLab.stopAudio') : t('common.play')}
                              >
                                {isActiveSound ? <IconStop size={16} /> : <IconPlay size={16} />}
                              </button>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {ownedMusicItems.length === 0 && (
                    <div style={{ padding: '18px', background: overlayColor(0.04), border: `1px solid ${overlayColor(0.07)}`, borderRadius: '18px', color: 'var(--text3)', textAlign: 'center' }}>
                      {t('audioLab.unlockTwoHint')}
                    </div>
                  )}
                </div>

                <div className="audio-mix-builder">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: '14px', flexWrap: 'wrap' }}>
                    <div>
                      <div className="audio-lab-section-label">{t('audioLab.mixedSounds')}</div>
                      <div className="audio-lab-section-note">{t('audioLab.mixedSoundsSub')}</div>
                    </div>
                  </div>

                  <div className="audio-mix-actions">
                    <div className="audio-mix-slots">
                      {mixBuilderSounds.map((selectedId, index) => {
                        const filledCount = mixBuilderSounds.filter(id => id).length;
                        return (
                          <MixSlot
                            key={index}
                            index={index}
                            selectedSoundId={selectedId}
                            onAssign={(soundId) => assignMixSlot(index, soundId)}
                            onClear={() => clearMixSlot(index)}
                            onRemoveSlot={() => removeMixSlot(index)}
                            ownedSounds={ownedMusicItems.map(item => ({
                              ...item,
                              name: item.id === 'music-brown-noise'
                                ? t('audioLab.sound.brownNoise')
                                : item.id === 'music-lofi'
                                  ? t('audioLab.sound.lofi')
                                  : item.id === 'music-rain'
                                    ? t('audioLab.sound.rain')
                                    : item.name,
                            }))}
                            getSlotLabel={getSlotLabel}
                            getMusicName={getMusicName}
                            totalFilledSlots={filledCount}
                            totalSlots={mixBuilderSounds.length}
                          />
                        );
                      })}

                      <button type="button" className="audio-mix-slot-add" onClick={addMixSlot}>
                        {t('audioLab.addAnotherSound')}
                      </button>
                    </div>
                  </div>

                  <div className="audio-mix-builder-inputs">
                    <input
                      type="text"
                      value={mixBuilderName}
                      onChange={e => { setMixBuilderName(e.target.value.slice(0, 24)); setMixBuilderError(''); }}
                      disabled={ownedMusicItems.length < 1}
                      placeholder={t('audioLab.mixNamePlaceholder')}
                      style={{ padding: '14px 16px', borderRadius: '14px', border: `1px solid ${overlayColor(0.12)}`, background: 'var(--surface)', color: 'var(--text)', width: '100%' }}
                    />
                    {mixBuilderError && <div style={{ color: 'var(--color-due)', fontSize: '12px' }}>{mixBuilderError}</div>}
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                      <button
                        className="d-btn d-btn--primary"
                        onClick={saveCustomMix}
                        disabled={ownedMusicItems.length < 1 || !mixBuilderName.trim() || mixBuilderSounds.filter(Boolean).length < 2 || customMixes.length >= 10}
                        style={{ minWidth: '160px' }}
                      >
                        {t('audioLab.saveAndPlay')}
                      </button>
                      <div className="audio-mix-builder-note" style={{ flex: '1 1 180px' }}>
                        {ownedMusicItems.length < 1
                          ? t('audioLab.unlockOneHint')
                          : t('audioLab.pickTwoHint')}
                      </div>
                    </div>
                    {customMixes.length >= 10 && (
                      <div style={{ color: 'var(--text3)', fontSize: '12px' }}>{t('audioLab.mixLimitReached')}</div>
                    )}
                  </div>
                </div>

                <div className="audio-lab-grid">
                  {customMixes.map(mix => {
                    const isActive = activeMusic === `mix:${mix.id}`;
                    return (
                      <div key={mix.id} className={`audio-lab-cartridge${isActive ? ' active' : ''}`} onClick={() => handleMixToggle(mix.id)} style={{ textAlign: 'start' }}>
                        <div className="audio-lab-cartridge-head">
                          <div className="audio-lab-cartridge-icon">
                            <IconEqualizer size={18} />
                          </div>
                          <span className={`audio-lab-chip${isActive ? ' active' : ''}`}>
                            {isActive ? t('audioLab.playing') : t('audioLab.mixChip')}
                          </span>
                        </div>
                        <div className="audio-lab-cartridge-title" dir="auto">{mix.name}</div>
                        <div className="audio-lab-cartridge-meta">{(mix.sounds || [mix.sound_a, mix.sound_b]).filter(Boolean).map(getMusicName).join(' + ')}</div>
                        <div className="audio-lab-cartridge-actions">
                          <button
                            type="button"
                            className="audio-lab-cartridge-button"
                            onClick={e => {
                              e.stopPropagation();
                              handleMixToggle(mix.id);
                            }}
                            title={isActive ? t('common.stop') : t('common.play')}
                          >
                            {isActive ? <IconStop size={16} /> : <IconPlay size={16} />}
                          </button>
                          {deleteConfirmId === mix.id ? (
                            <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                              <span style={{ color: 'var(--text3)', fontSize: '12px' }}>{t('audioLab.removePrompt')}</span>
                              <button onClick={() => deleteCustomMix(mix.id)} style={{ background: 'transparent', border: 'none', color: 'var(--color-error-fg)', cursor: 'pointer', fontSize: '12px' }}>{t('common.yes')}</button>
                              <button onClick={() => setDeleteConfirmId(null)} style={{ background: 'transparent', border: 'none', color: 'var(--text3)', cursor: 'pointer', fontSize: '12px' }}>{t('common.no')}</button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              onClick={e => { e.stopPropagation(); setDeleteConfirmId(mix.id); }}
                              style={{ background: 'transparent', border: 'none', cursor: 'pointer', color: 'var(--text3)', padding: '8px', borderRadius: '10px', fontSize: '14px' }}
                              title={t('common.delete')}
                            >
                              🗑
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          {tab === 'shop' && (
            <div className="d-section fade-in" style={{ display: 'flex', flexDirection: 'column', height: '100%', padding: '10px 0' }}>
              <div className="d-section-header" style={{ padding: '0 24px 12px 24px', borderBottom: '1px solid var(--border)', marginBottom: '0' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
                  <div>
                    <h1 className="d-h1" style={{ margin: 0, fontSize: '18px' }}>Shop</h1>
                    <div style={{ marginTop: '8px', color: 'var(--text3)', fontSize: '13px', maxWidth: '600px' }}>
                      Spend completion points on themes, cosmetics, and Audio Lab in one consistent shelf.
                    </div>
                  </div>
                  <div className="d-streak" style={{ background: 'rgba(251,191,36,0.1)', color: 'var(--med)', border: '1px solid rgba(251,191,36,0.3)', padding: '8px 14px', borderRadius: '16px' }}>
                    <IconSparkle /> <span style={{ fontWeight: 600 }}>{userXp} XP</span>
                  </div>
                </div>
              </div>

              {purchaseError && (
                <div style={{ margin: '16px 24px 0 24px', padding: '12px', background: 'rgba(var(--high-rgb), 0.1)', border: '1px solid rgba(var(--high-rgb), 0.3)', color: 'var(--high)', borderRadius: '8px', textAlign: 'center', fontSize: '14px', fontWeight: 500 }}>
                  {purchaseError}
                </div>
              )}

              <div style={{ margin: '16px 24px', padding: '18px', borderRadius: '18px', background: 'rgba(251,191,36,.08)', border: '1px solid rgba(251,191,36,.18)', display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  <div style={{ fontSize: '32px', fontWeight: 700, color: 'var(--med)' }}>{streak}</div>
                  <div>
                    <div style={{ color: 'var(--text2)', fontSize: '13px', textTransform: 'uppercase', letterSpacing: '.5px', fontWeight: 700 }}>Streak</div>
                    <div style={{ fontSize: '13px', color: 'var(--text3)' }}>Thursday's gap didn't count against you.</div>
                  </div>
                </div>
              </div>

              <div style={{ flex: 1, overflowY: 'auto', padding: '24px', display: 'flex', flexDirection: 'column', gap: '24px' }}>
                <div className="d-shop-section-title">
                  <IconSparkle />
                  <span>Interest Vault</span>
                </div>
                <div className="d-shop-vault">
                  {interestVaultEntries.length === 0 && (
                    <div className="d-shop-vault-empty">No completed items yet. Finish a task and return to see your recent history.</div>
                  )}
                  {interestVaultEntries.map(task => (
                    <div key={task.id} className="d-shop-vault-item">
                      <span className="d-shop-vault-dot" style={{ background: getInterestDotColor(task) }} />
                      <div>
                        <div className="d-shop-vault-label">{formatVaultCaption(task)}</div>
                        <div className="d-shop-vault-meta">{task.priority ? `${task.priority.charAt(0).toUpperCase() + task.priority.slice(1)} priority` : ''}</div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="d-shop-section-title">
                  <IconSparkle />
                  <span>Orb Appearance (Material × Palette)</span>
                </div>
                <div className="d-orb-picker">
                  <div className="d-orb-picker-preview">
                    <DopaPalOrb
                      state="idle"
                      material={orbMaterial}
                      paletteId={orbPalette}
                      size={150}
                      reducedMotion={reducedMotion}
                    />
                    <div className="d-orb-picker-caption">
                      {ORB_MATERIALS.find(m => m.id === orbMaterial)?.name} · {ORB_PALETTES.find(p => p.id === orbPalette)?.name}
                    </div>
                  </div>
                  <div className="d-orb-picker-controls">
                    <div>
                      <div className="d-orb-axis-label">Material (same shape &amp; physics)</div>
                      <div className="d-orb-axis-row">
                        {ORB_MATERIALS.map(mat => (
                          <button
                            key={mat.id}
                            type="button"
                            className={`d-pill${orbMaterial === mat.id ? ' active' : ''}`}
                            onClick={() => setOrbMaterial(mat.id)}
                            title={mat.description}
                          >
                            {mat.name}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="d-orb-axis-label">Palette (1 base + 3 derived tokens)</div>
                      <div className="d-orb-axis-row">
                        {ORB_PALETTES.map(pal => (
                          <button
                            key={pal.id}
                            type="button"
                            className={`d-swatch-btn${orbPalette === pal.id ? ' active' : ''}`}
                            onClick={() => setOrbPalette(pal.id)}
                          >
                            <i style={{ background: `linear-gradient(135deg, ${pal.light}, ${pal.base}, ${pal.deep})` }} />
                            <span>{pal.name}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                    <label className="ai-draft-nodl">
                      <input
                        type="checkbox"
                        checked={Boolean(reducedMotion)}
                        onChange={e => setReducedMotion(e.target.checked)}
                      />
                      Reduced motion (stops idle breathing &amp; loops)
                    </label>
                  </div>
                </div>

                <div className="d-shop-section-title">
                  <IconSparkle />
                  <span>Themes</span>
                </div>
                <div className="d-shop-grid">
                  {SHOP_THEME_SWATCHES.map(t => {
                    const isUnlocked = unlockedThemes.includes(t.id);
                    const isActive = activeTheme === t.id;
                    return (
                      <div key={t.id} className={`d-shop-item d-theme-card${!isUnlocked ? ' locked' : ''}`} style={{ borderColor: isActive ? t.accent : 'var(--border)', opacity: isUnlocked ? 1 : 0.65 }}>
                        <div className="d-theme-swatch" style={{ background: `linear-gradient(135deg, ${t.accent}, ${t.dim})` }} />
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div className="d-shop-item-title">{t.name}</div>
                          <div className="d-shop-item-desc">{isUnlocked ? 'Available theme palette' : getThemeLockNote(t)}</div>
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '8px' }}>
                          {isUnlocked ? (
                            isActive ? (
                              <button className="d-btn d-btn--secondary" disabled style={{ background: 'transparent', border: `1px solid ${t.accent}`, color: t.accent }}>Equipped</button>
                            ) : (
                              <button className="d-btn" onClick={() => equipTheme(t.id)} style={{ background: t.accent }}>Equip</button>
                            )
                          ) : (
                            <button className="d-btn" onClick={() => buyTheme(t.id, t.cost)} style={{ background: 'var(--med)', color: 'var(--bg)' }}>
                              <IconLock size={14} /> Buy {t.cost}
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="d-shop-section-title">
                  <IconMusic />
                  <span>Audio Lab</span>
                </div>
                <div className="d-shop-grid">
                  {SHOP_ITEMS.filter(item => item.type === 'Music').map(item => {
                    const isUnlocked = unlockedShopItems.includes(item.id);
                    const isActive = activeMusic === item.id;
                    return (
                      <div key={item.id} className="d-shop-item" style={{ borderColor: isActive ? item.accent : 'var(--border)' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '16px', minWidth: 0 }}>
                          <div className="d-shop-item-icon" style={{ color: item.accent, background: 'var(--color-soft-bg)' }}>
                            <IconMusic />
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div className="d-shop-item-title">{item.name}</div>
                            <div className="d-shop-item-desc">{item.description}</div>
                            {!isUnlocked && (
                              <div className="d-shop-price">
                                <IconSparkle size={12} /> {item.cost} XP
                              </div>
                            )}
                            {isUnlocked && <div className="d-shop-owned">Unlocked</div>}
                          </div>
                        </div>
                        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                          {isActive ? (
                            <button style={{ background: 'transparent', border: 'none', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', color: item.accent, padding: '6px', borderRadius: '6px', transition: 'background 0.14s ease-out' }} onClick={() => { setActiveMusic('none'); localStorage.setItem('dopapal_active_music_v1', 'none'); }} onMouseEnter={e => e.target.style.background = 'var(--color-soft-bg)'} onMouseLeave={e => e.target.style.background = 'transparent'} title="Stop audio"><IconStop size={18} /></button>
                          ) : isUnlocked ? (
                            <button style={{ background: 'transparent', border: 'none', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', color: item.accent, padding: '6px', borderRadius: '6px', transition: 'background 0.14s ease-out' }} onClick={() => equipShopItem(item)} onMouseEnter={e => e.target.style.background = 'var(--color-soft-bg)'} onMouseLeave={e => e.target.style.background = 'transparent'} title="Play audio"><IconPlay size={18} /></button>
                          ) : (
                            <button className="d-btn" onClick={() => buyShopItem(item.id, item.cost)} style={{ background: 'var(--med)', color: 'var(--bg)' }}>
                              Buy
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="d-shop-section-title">
                  <IconSparkle />
                  <span>Visuals</span>
                </div>
                <div className="d-shop-grid">
                  {SHOP_ITEMS.filter(item => item.type === 'Visual').map(item => {
                    const isUnlocked = unlockedShopItems.includes(item.id);
                    const isActive = activeVisual === item.id;
                    return (
                      <div key={item.id} className="d-shop-item" style={{ borderColor: isActive ? item.accent : 'var(--border)' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '16px', minWidth: 0 }}>
                          <div className="d-shop-item-icon" style={{ color: item.accent, background: 'var(--color-soft-bg)' }}>
                            <IconSparkle />
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div className="d-shop-item-title">{item.name}</div>
                            <div className="d-shop-item-desc">{item.description}</div>
                            {!isUnlocked && (
                              <div className="d-shop-price">
                                <IconSparkle size={12} /> {item.cost} XP
                              </div>
                            )}
                            {isUnlocked && <div className="d-shop-owned">Unlocked</div>}
                          </div>
                        </div>
                        <div>
                          {isActive ? (
                            <button className="d-btn d-btn--secondary" onClick={() => { setActiveVisual('none'); localStorage.setItem('dopapal_active_visual_v1', 'none'); }} style={{ background: 'transparent', border: `1px solid ${item.accent}`, color: item.accent }}>Stop</button>
                          ) : isUnlocked ? (
                            <button className="d-btn" onClick={() => equipShopItem(item)} style={{ background: item.accent, color: 'var(--color-wordmark)' }}>Use</button>
                          ) : (
                            <button className="d-btn" onClick={() => buyShopItem(item.id, item.cost)} style={{ background: 'var(--med)', color: 'var(--bg)' }}>
                              Buy
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

      </main>

      {
        floatingEmojis.map(f => (
          <div key={f.id} className={`d-floating-emoji ${f.type}`} style={{ left: f.x - 16, top: f.y - 16 }}>
            {f.emoji}
          </div>
        ))
      }

      {/* ══ DELETE CONFIRMATION ══ */}
      {
        confirmDeleteId != null && (
          <div className="d-modal-overlay fade-in" onClick={() => setConfirmDeleteId(null)}>
            <div className="d-confirm" onClick={e => e.stopPropagation()}>
              <div className="d-confirm-icon"><IconTrash /></div>
              <h2 className="d-confirm-title">{t('modal.deleteTaskTitle')}</h2>
              <p className="d-confirm-text">
                {(() => {
                  const tk = tasks.find(t => t.id === confirmDeleteId);
                  return tk ? tk.title : '';
                })()}
              </p>
              <div className="d-confirm-actions">
                <button className="d-btn d-btn--secondary" onClick={() => setConfirmDeleteId(null)}>{t('common.cancel')}</button>
                <button className="d-btn d-confirm-delete" onClick={performDelete}>{t('common.delete')}</button>
              </div>
            </div>
          </div>
        )
      }

      {/* ══ TOASTS (background add / update / delete feedback) ══ */}
      {
        toasts.length > 0 && (
          <div className="d-toast-stack">
            {toasts.map(toast => (
              <div key={toast.id} className={`d-toast d-toast--${toast.kind}`}>
                {toast.kind === 'loading' && <span className="d-toast-spinner" />}
                {toast.kind === 'success' && <span className="d-toast-mark"><IconCheck /></span>}
                <span>{toast.text}</span>
              </div>
            ))}
          </div>
        )
      }

      {/* ══ ADD TASK MODAL ══ */}
      {
        showAddTaskModal && (
          <div className="d-modal-overlay fade-in" onClick={() => { setShowAddTaskModal(false); setIsVoiceTask(false); }}>
            <div className="d-modal-content" onClick={e => e.stopPropagation()}>
              <div className="d-modal-header">
                <h2 className="d-h1">
                  {addTaskView === 'options'
                    ? t('bubble.newTask')
                    : addTaskView === 'manual'
                      ? t('bubble.manualEntry')
                      : addTaskView === 'draft'
                        ? t('modal.reviewTaskDraft')
                        : t('bubble.aiSmartInput')}
                </h2>
                <button className="d-modal-close" onClick={() => { setShowAddTaskModal(false); setIsVoiceTask(false); setModalDraft(null); setAddTaskView('options'); }}>
                  <IconClose />
                </button>
              </div>

              {addTaskView === 'options' && (
                <div className="d-modal-options">
                  <button className="d-modal-btn" onClick={() => setAddTaskView('ai')}>
                    <div className="d-modal-icon" style={{ background: 'var(--accent-dim)', color: 'var(--accent)' }}><IconSparkle /></div>
                    <div className="d-modal-text">
                      <strong>{t('bubble.aiSmartInput')}</strong>
                      <span>{t('bubble.aiSmartInputDesc')}</span>
                    </div>
                  </button>
                  <button className="d-modal-btn" onClick={isRecording ? stopRecording : startRecording}>
                    <div className="d-modal-icon" style={{ background: isRecording ? 'var(--color-error-pill-bg)' : 'var(--color-soft-bg)', color: isRecording ? 'var(--color-error-fg)' : 'var(--color-action)' }}>
                      {isRecording ? <div className="b-dot" style={{ background: 'var(--color-error-fg)', width: 12, height: 12, borderRadius: '50%' }} /> : <IconMic />}
                    </div>
                    <div className="d-modal-text">
                      <strong>{isRecording ? t('modal.recordingStop') : t('bubble.voiceMemo')}</strong>
                      <span>{t('bubble.voiceMemoDesc')}</span>
                    </div>
                  </button>
                  <button className="d-modal-btn" onClick={() => setAddTaskView('manual')}>
                    <div className="d-modal-icon" style={{ background: 'var(--color-soft-bg)', color: 'var(--color-action)' }}><IconKeyboard /></div>
                    <div className="d-modal-text">
                      <strong>{t('bubble.manualEntry')}</strong>
                      <span>{t('bubble.manualEntryDesc')}</span>
                    </div>
                  </button>
                </div>
              )}

              {addTaskView === 'ai' && (
                <div className="d-modal-form">
                  <textarea className="d-input" style={{ minHeight: '120px', resize: 'vertical' }} placeholder={t('modal.pasteTaskPlaceholder')} value={aiText} onChange={e => setAiText(e.target.value)} autoFocus />
                  <div style={{ display: 'flex', gap: '8px', marginTop: '16px' }}>
                    <button className="d-btn d-btn--secondary" onClick={() => setAddTaskView('options')} style={{ flex: 1 }}>{t('common.back')}</button>
                    <button className="d-btn d-btn--primary" onClick={() => submitNewTask('ai')} disabled={isSubmittingTask || !aiText.trim()} style={{ flex: 2 }}>
                      {isSubmittingTask ? t('bubble.drafting') : t('bubble.reviewDraft')}
                    </button>
                  </div>
                </div>
              )}

              {addTaskView === 'manual' && (
                <div className="d-modal-form">
                  <input className="d-input" placeholder={t('bubble.taskPlaceholder')} value={taskData.title} onChange={e => setTaskData({ ...taskData, title: e.target.value })} autoFocus />
                  <div style={{ display: 'flex', gap: '8px' }}>
                    <input
                      className="d-input"
                      placeholder={t('bubble.durationPlaceholder')}
                      value={taskData.duration}
                      onChange={e => setTaskData({ ...taskData, duration: e.target.value })}
                      style={{ flex: 1 }}
                    />
                    <button
                      onClick={() => setTaskData({ ...taskData, duration: '30m' })}
                      style={{
                        padding: '8px 16px',
                        background: 'var(--accent)',
                        color: 'var(--text-white)',
                        border: 'none',
                        borderRadius: '6px',
                        cursor: 'pointer',
                        fontSize: '14px',
                        alignSelf: 'stretch'
                      }}
                    >
                      30m
                    </button>
                    <button
                      onClick={() => setTaskData({ ...taskData, duration: '1h' })}
                      style={{
                        padding: '8px 16px',
                        background: 'var(--accent)',
                        color: 'var(--text-white)',
                        border: 'none',
                        borderRadius: '6px',
                        cursor: 'pointer',
                        fontSize: '14px',
                        alignSelf: 'stretch'
                      }}
                    >
                      1h
                    </button>
                    <button
                      onClick={() => setTaskData({ ...taskData, duration: '2h' })}
                      style={{
                        padding: '8px 16px',
                        background: 'var(--accent)',
                        color: 'var(--text-white)',
                        border: 'none',
                        borderRadius: '6px',
                        cursor: 'pointer',
                        fontSize: '14px',
                        alignSelf: 'stretch'
                      }}
                    >
                      2h
                    </button>
                  </div>
                  <input className="d-input" placeholder={t('bubble.dueDatePlaceholder')} value={taskData.due} onChange={e => setTaskData({ ...taskData, due: e.target.value })} />
                  <textarea className="d-input" placeholder={t('bubble.notesPlaceholder')} value={taskData.notes} onChange={e => setTaskData({ ...taskData, notes: e.target.value })} />
                  <div style={{ display: 'flex', gap: '8px', marginTop: '16px' }}>
                    <button className="d-btn d-btn--secondary" onClick={() => setAddTaskView('options')} style={{ flex: 1 }}>{t('common.back')}</button>
                    <button className="d-btn d-btn--primary" onClick={() => submitNewTask('manual')} disabled={isSubmittingTask || !taskData.title.trim()} style={{ flex: 2 }}>
                      {isSubmittingTask ? t('bubble.drafting') : t('bubble.reviewDraft')}
                    </button>
                  </div>
                </div>
              )}

              {addTaskView === 'draft' && modalDraft && (
                <div className="d-modal-form">
                  <DraftCard
                    draft={modalDraft}
                    disabled={isSubmittingTask}
                    onSyncDraft={handleModalSyncDraft}
                    onConfirm={handleModalConfirmDraft}
                    onDiscard={handleModalDiscardDraft}
                  />
                </div>
              )}
            </div>
          </div>
        )
      }

      {/* ── Sync settings modal ── */}
      {
        (syncSettingsModal || syncSettingsClosing) && (
          <div className={`d-modal-overlay${syncSettingsClosing ? ' closing' : ''}`} onClick={closeSyncSettings}>
            <div className={`d-modal-content${syncSettingsClosing ? ' closing' : ''}`} onClick={e => e.stopPropagation()} style={{ maxWidth: 540, maxHeight: '80vh', overflow: 'hidden', display: 'flex', flexDirection: 'column', background: 'var(--bg)' }}>
              <div className="d-modal-header">
                <span style={{ fontWeight: 600, fontSize: 16 }}>
                  {syncSettingsModal === 'notion' ? 'Notion Sync Settings' : syncSettingsModal === 'jira' ? 'Jira Sync Settings' : 'Google Sync Settings'}
                </span>
                <button className="d-modal-close" onClick={closeSyncSettings}>×</button>
              </div>
              <div className="d-modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 0, padding: 0, overflowY: 'auto', flex: 1 }}>
                {syncSettingsLoading ? (
                  <div style={{ padding: '40px 24px', color: 'var(--text2)', textAlign: 'center' }}>Loading...</div>
                ) : syncSettingsModal === 'notion' ? (
                  (() => {
                    const set = (path, val) => {
                      setSyncSettingsDraft(prev => {
                        const copy = JSON.parse(JSON.stringify(prev));
                        const parts = path.split('.');
                        let cur = copy;
                        for (let i = 0; i < parts.length - 1; i++) {
                          if (!cur[parts[i]]) cur[parts[i]] = {};
                          cur = cur[parts[i]];
                        }
                        cur[parts[parts.length - 1]] = val;
                        return copy;
                      });
                    };
                    const d = syncSettingsDraft;
                    return (
                      <div style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}>
                        <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="d-field-label">Database</span>
                          <p className="d-field-help" style={{ margin: 0 }}>Select which Notion database to sync tasks from.</p>
                          {notionDatabasesLoading ? (
                            <div style={{ color: 'var(--text2)', fontSize: 13, padding: '8px 0' }}>Loading databases...</div>
                          ) : availableDatabases.length > 0 ? (
                            <select
                              className="d-input"
                              style={{ appearance: 'auto' }}
                              value={d.notion_database_id || ''}
                              onChange={async e => {
                                const dbId = e.target.value;
                                set('notion_database_id', dbId);
                                if (dbId) {
                                  const picked = availableDatabases.find(db => db.id === dbId);
                                  if (picked) pushToast(`Selected: ${picked.title}`, 'success');
                                  setNotionSchemaLoading(true);
                                  try {
                                    const res = await api.get(`/sync/notion/database-schema?database_id=${dbId}`);
                                    setNotionSchema(res.properties || []);
                                  } catch (err) {
                                    console.warn('Could not fetch schema', err);
                                    setNotionSchema(null);
                                  } finally {
                                    setNotionSchemaLoading(false);
                                  }
                                } else {
                                  setNotionSchema(null);
                                }
                              }}
                            >
                              <option value="">— Pick a database —</option>
                              {availableDatabases.map(db => (
                                <option key={db.id} value={db.id}>{db.title}</option>
                              ))}
                            </select>
                          ) : d.notion_database_id ? (
                            <input className="d-input" value={d.notion_database_id} readOnly style={{ background: 'var(--bg-dim)', cursor: 'not-allowed' }} />
                          ) : (
                            <p style={{ fontSize: 13, color: 'var(--text-warning)' }}>No databases found. Make sure you've shared them with your integration in Notion.</p>
                          )}
                        </label>

                        {notionSchemaLoading ? (
                          <div style={{ padding: '16px 0', color: 'var(--text2)', fontSize: 13 }}>Loading column schema...</div>
                        ) : notionSchema && notionSchema.length > 0 ? (
                          <>
                            <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
                              <span className="d-field-label" style={{ display: 'block', marginBottom: 8 }}>Property Mapping</span>
                              <p className="d-field-help" style={{ margin: '0 0 12px 0' }}>Map your Notion column names to dopaPal task fields.</p>
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                                <SchemaSelect label="Title column" schema={notionSchema} types={['title']} value={(d.property_mapping || {}).title || ''} onChange={v => set('property_mapping.title', v)} placeholder="Pick title column" />
                                <SchemaSelect label="Deadline column" schema={notionSchema} types={['date']} value={(d.property_mapping || {}).deadline || ''} onChange={v => set('property_mapping.deadline', v)} placeholder="Pick date column" />
                                <SchemaSelect label="Interest tag column" schema={notionSchema} types={['select', 'status', 'multi_select']} value={(d.property_mapping || {}).interest_tag || ''} onChange={v => set('property_mapping.interest_tag', v)} placeholder="Pick tag column" help="Select, status, or multi-select property." />
                              </div>
                            </div>

                            <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
                              <span className="d-field-label" style={{ display: 'block', marginBottom: 8 }}>Completion Status</span>
                              <p className="d-field-help" style={{ margin: '0 0 12px 0' }}>Select which column tracks completion and what value means "done".</p>
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                                <SchemaSelect label="Status column" schema={notionSchema} types={['status', 'select', 'checkbox']} value={d.status_field || ''} onChange={v => set('status_field', v)} placeholder="Pick status column (optional)" help="If set, only this column is checked for completion." />
                                {(() => {
                                  const statusFieldSchema = d.status_field ? notionSchema.find(p => p.name === d.status_field) : null;
                                  const statusType = statusFieldSchema?.type;
                                  const options = statusFieldSchema?.options;
                                  if (statusType === 'checkbox') {
                                    return <p style={{ fontSize: 13, color: 'var(--text2)', margin: 0 }}>When this checkbox is checked, the page is marked done.</p>;
                                  }
                                  return (
                                    <>
                                      <label className="d-toggle-row" style={{ marginBottom: 0 }}>
                                        <span style={{ fontSize: 13 }}>Skip completed pages</span>
                                        <input type="checkbox" checked={(d.sync_filters || {}).ignore_completed !== false} onChange={e => set('sync_filters.ignore_completed', e.target.checked)} />
                                      </label>
                                      <label style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                                        <span style={{ fontSize: 13, color: 'var(--text2)' }}>Completed value</span>
                                        {options && options.length > 0 ? (
                                          <select className="d-input" style={{ appearance: 'auto', width: 200 }} value={(d.sync_filters || {}).completed_status_value || 'Done'} onChange={e => set('sync_filters.completed_status_value', e.target.value)}>
                                            <option value="">— Pick value —</option>
                                            {options.map(opt => <option key={opt.name} value={opt.name}>{opt.name}</option>)}
                                          </select>
                                        ) : (
                                          <input className="d-input" value={(d.sync_filters || {}).completed_status_value || 'Done'} onChange={e => set('sync_filters.completed_status_value', e.target.value)} placeholder="Done" style={{ width: 180 }} />
                                        )}
                                      </label>
                                    </>
                                  );
                                })()}
                              </div>
                            </div>
                          </>
                        ) : d.notion_database_id && !notionSchemaLoading ? (
                          <p style={{ fontSize: 13, color: 'var(--text-warning)', padding: '8px 0' }}>Could not load database schema. Make sure the integration has access to the database.</p>
                        ) : null}
                      </div>
                    );
                  })()
                ) : syncSettingsModal === 'jira' ? (
                  (() => {
                    const set = (path, val) => {
                      setSyncSettingsDraft(prev => {
                        const copy = JSON.parse(JSON.stringify(prev));
                        const parts = path.split('.');
                        let cur = copy;
                        for (let i = 0; i < parts.length - 1; i++) {
                          if (!cur[parts[i]]) cur[parts[i]] = {};
                          cur = cur[parts[i]];
                        }
                        cur[parts[parts.length - 1]] = val;
                        return copy;
                      });
                    };
                    const d = syncSettingsDraft;
                    const parseChips = (val) => Array.isArray(val)
                      ? val.map(s => String(s).trim().toLowerCase()).filter(Boolean)
                      : (val || '').split(/[,;]+/).map(s => s.trim().toLowerCase()).filter(Boolean);
                    const setResolvedFilter = (checked) => {
                      set('sync_filters.ignore_resolved', checked);
                      set('sync_filters.resolved_filter', checked);
                    };
                    return (
                      <div style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}>
                        <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="d-field-label">Jira Instance URL</span>
                          <input className="d-input" value={d.jira_instance_url || ''} onChange={e => set('jira_instance_url', e.target.value)} placeholder="https://mycompany.atlassian.net" />
                        </label>
                        <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="d-field-label">Email</span>
                          <input className="d-input" value={d.jira_email || ''} onChange={e => set('jira_email', e.target.value)} placeholder="user@example.com" />
                        </label>
                        <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="d-field-label">Project Key</span>
                          <p className="d-field-help" style={{ margin: 0 }}>Optional — only sync issues from this project (e.g. PROJ).</p>
                          <input className="d-input" value={d.jira_project_key || ''} onChange={e => set('jira_project_key', e.target.value.toUpperCase())} placeholder="PROJ" style={{ width: 120 }} />
                        </label>
                        <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="d-field-label">JQL Filter</span>
                          <p className="d-field-help" style={{ margin: 0 }}>Custom JQL query. Default: <code>assignee = currentUser() AND resolution = Unresolved</code>.</p>
                          <input className="d-input" value={d.jql_filter || ''} onChange={e => set('jql_filter', e.target.value)} placeholder="assignee = currentUser() AND resolution = Unresolved" />
                        </label>

                        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
                          <span className="d-field-label" style={{ display: 'block', marginBottom: 8 }}>Property Mapping</span>
                          <p className="d-field-help" style={{ margin: '0 0 12px 0' }}>Map Jira field names to dopaPal task fields.</p>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                            {['summary', 'duedate', 'priority', 'status', 'labels'].map(field => (
                              <label key={field} style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                                <span style={{ fontSize: 13, color: 'var(--text2)', textTransform: 'capitalize' }}>{field} field</span>
                                <input className="d-input" value={(d.property_mapping || {})[field] || ''} onChange={e => set(`property_mapping.${field}`, e.target.value)} placeholder={field} style={{ width: 200 }} />
                              </label>
                            ))}
                          </div>
                        </div>

                        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
                          <span className="d-field-label" style={{ display: 'block', marginBottom: 8 }}>Sync Filters</span>
                          <p className="d-field-help" style={{ margin: '0 0 12px 0' }}>Control which issues are synced based on resolution and status.</p>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                            <label className="d-toggle-row" style={{ marginBottom: 0 }}>
                              <span style={{ fontSize: 13 }}>Skip resolved issues</span>
                              <input
                                type="checkbox"
                                checked={(d.sync_filters || {}).ignore_resolved !== false && (d.sync_filters || {}).resolved_filter !== false}
                                onChange={e => setResolvedFilter(e.target.checked)}
                              />
                            </label>
                            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                              <span className="d-field-label">Exclude resolutions</span>
                              <ChipInput values={parseChips((d.sync_filters || {}).exclude_resolution)} onChange={vals => set('sync_filters.exclude_resolution', vals)} placeholder="e.g. Won't Do, Duplicate" />
                            </label>
                            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                              <span className="d-field-label">Include statuses</span>
                              <ChipInput values={parseChips((d.sync_filters || {}).include_statuses)} onChange={vals => set('sync_filters.include_statuses', vals)} placeholder="e.g. In Progress, To Do" />
                            </label>
                            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                              <span className="d-field-label">Exclude statuses</span>
                              <ChipInput values={parseChips((d.sync_filters || {}).exclude_statuses)} onChange={vals => set('sync_filters.exclude_statuses', vals)} placeholder="e.g. Done, Cancelled" />
                            </label>
                          </div>
                        </div>
                      </div>
                    );
                  })()
                ) : (
                  (() => {
                    const set = (path, val) => {
                      setSyncSettingsDraft(prev => {
                        const copy = JSON.parse(JSON.stringify(prev));
                        const parts = path.split('.');
                        let cur = copy;
                        for (let i = 0; i < parts.length - 1; i++) {
                          if (!cur[parts[i]]) cur[parts[i]] = {};
                          cur = cur[parts[i]];
                        }
                        cur[parts[parts.length - 1]] = val;
                        return copy;
                      });
                    };
                    const d = syncSettingsDraft;
                    const parseChips = (val) => Array.isArray(val)
                      ? val.map(s => String(s).trim().toLowerCase()).filter(Boolean)
                      : (val || '').split(/[,;]+/).map(s => s.trim().toLowerCase()).filter(Boolean);
                    const chipsToStr = (arr) => arr.join(', ');

                    return ['tasks', 'calendar', 'gmail'].map((app, idx) => {
                      const appDraft = d[app] || {};
                      const appIconsMap = { tasks: <TaskListLogo size={16} />, calendar: <CalendarLogo size={16} />, gmail: <GmailLogo size={16} /> };
                      return (
                        <div key={app} style={{ borderBottom: idx < 2 ? '1px solid var(--border)' : 'none', padding: '20px 24px' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 }}>
                            <span style={{ display: 'inline-flex' }}>{appIconsMap[app]}</span>
                            <span style={{ fontWeight: 600, fontSize: 14 }}>{app.charAt(0).toUpperCase() + app.slice(1)}</span>
                            <label className="d-toggle-row" style={{ marginLeft: 'auto', marginBottom: 0, gap: 8 }}>
                              <span style={{ fontSize: 12, color: 'var(--text2)' }}>{appDraft.enabled !== false ? 'On' : 'Off'}</span>
                              <input type="checkbox" checked={appDraft.enabled !== false} onChange={e => set(`${app}.enabled`, e.target.checked)} />
                            </label>
                          </div>

                          {app === 'tasks' && (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                              <label className="d-toggle-row" style={{ marginBottom: 0 }}>
                                <span style={{ fontSize: 13 }}>Include completed tasks</span>
                                <input type="checkbox" checked={!!appDraft.include_completed} onChange={e => set('tasks.include_completed', e.target.checked)} />
                              </label>
                              <label className="d-toggle-row" style={{ marginBottom: 0 }}>
                                <span style={{ fontSize: 13 }}>Include tasks without a due date</span>
                                <input type="checkbox" checked={appDraft.include_no_due_date !== false} onChange={e => set('tasks.include_no_due_date', e.target.checked)} />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Task category tags</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Tasks from Google will be tagged with these labels.</p>
                                <ChipInput values={parseChips(appDraft.interest_tag)} onChange={vals => set('tasks.interest_tag', chipsToStr(vals))} placeholder="Type tag and press Enter" />
                              </label>
                            </div>
                          )}

                          {app === 'calendar' && (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Include keywords</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Events with these words will be imported.</p>
                                <ChipInput values={parseChips(appDraft.include_keywords)} onChange={vals => set('calendar.include_keywords', chipsToStr(vals))} placeholder="Type and press Enter" />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Exclude keywords</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Events with these words in the title will be skipped.</p>
                                <ChipInput values={parseChips(appDraft.exclude_keywords)} onChange={vals => set('calendar.exclude_keywords', chipsToStr(vals))} placeholder="Type and press Enter" />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Minimum duration</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Events shorter than this (minutes) are treated as meetings.</p>
                                <input className="d-input" type="number" min={0} value={appDraft.min_duration_minutes ?? 30} onChange={e => set('calendar.min_duration_minutes', parseInt(e.target.value) || 0)} style={{ width: 100 }} />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Event types to include</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Allowed: default, focusTime, outOfOffice, workingLocation.</p>
                                <ChipInput values={parseChips(appDraft.include_event_types || 'default')} onChange={vals => set('calendar.include_event_types', chipsToStr(vals) || 'default')} placeholder="Type and press Enter" />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Event category tags</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Events from Google Calendar will be tagged with these labels.</p>
                                <ChipInput values={parseChips(appDraft.interest_tag)} onChange={vals => set('calendar.interest_tag', chipsToStr(vals))} placeholder="Type tag and press Enter" />
                              </label>
                            </div>
                          )}

                          {app === 'gmail' && (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Include keywords</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Emails with these words in the subject or body will be imported.</p>
                                <ChipInput values={parseChips(appDraft.include_keywords)} onChange={vals => set('gmail.include_keywords', chipsToStr(vals))} placeholder="Type and press Enter" />
                              </label>
                              <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="d-field-label">Include senders</span>
                                <p className="d-field-help" style={{ margin: 0 }}>Only import emails from these addresses.</p>
                                <ChipInput values={parseChips(appDraft.include_senders)} onChange={vals => set('gmail.include_senders', chipsToStr(vals))} placeholder="Type and press Enter" />
                              </label>
                            </div>
                          )}
                        </div>
                      );
                    });
                  })()
                )}
              </div>
              <div className="d-modal-footer">
                <button className="d-btn" onClick={closeSyncSettings}>Cancel</button>
                <button className="d-btn d-btn--primary" onClick={saveSyncSettings} disabled={syncSettingsSaving} style={{ background: 'var(--accent)', color: 'var(--text-white)', border: 'none' }}>
                  {syncSettingsSaving ? 'Saving...' : 'Save'}
                </button>
              </div>
            </div>
          </div>
        )
      }

    </div >
  );
}
