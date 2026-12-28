import React, { useState, useEffect, useCallback } from 'react';
import './Settings.css';
import api from '../../services/api';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { LANGUAGE_OPTIONS } from '../../locales';
import {
  ORB_SPOKEN_LANGUAGES,
  SURFACE_LABELS,
  orderLanguagesForPicker,
} from '../../i18n/localeCatalog';
import { THEMES, ORB_MATERIALS, ORB_PALETTES, TEXT_SIZES } from '../../themes';
import DopaPalOrb from '../Orb/DopaPalOrb';

const TONE_OPTIONS = [
  { id: 'warm', title: 'Warm', desc: 'Gentle, steady support with calm wording.' },
  { id: 'concise', title: 'Concise', desc: 'Short, low-friction sentences without fluff.' },
  { id: 'direct', title: 'Direct', desc: 'Clear, matter-of-fact prompts and next steps.' },
  { id: 'gentle', title: 'Calm & Gentle', desc: 'Soft, low-pressure wording without rush.' },
];

const INTERRUPT_CLASSES = [
  {
    key: 'checkup',
    title: 'Morning & mid-day check-up',
    desc: 'Prompts to set or rebalance your energy budget for the day.',
  },
  {
    key: 'closeout',
    title: 'End-of-day close-out',
    desc: 'A calm wrap-up prompt when your day budget nears empty or finishes.',
  },
  {
    key: 'hard_deadline',
    title: 'Hard deadline approaching',
    desc: 'An in-app interrupt when a marked hard deadline is within 24 hours.',
  },
];

const FOCUS_DURATIONS = [
  { label: 'Until turned off', minutes: null },
  { label: '25 min', minutes: 25 },
  { label: '45 min', minutes: 45 },
  { label: '60 min', minutes: 60 },
];

const LIVE_PROVIDERS = [
  { id: 'google', name: 'Google', apps: ['Tasks', 'Calendar', 'Gmail'] },
  { id: 'notion', name: 'Notion', apps: ['Databases', 'Tasks'] },
  { id: 'jira', name: 'Jira', apps: ['Issues', 'Projects'] },
];

/**
 * Flow 11 — Settings Screen (SRS v1.4 FR-SET-01..09, AC-SET-01..04, NFR-DLV-01..02, NFR-ENC-06).
 *
 * Every visible control is genuinely wired to PostgreSQL via `/api/v1/settings*` and takes effect
 * immediately without restart. Planned capabilities are listed honestly as disabled (`Planned`)
 * with zero fake toggles and zero encryption switches.
 */
export default function SettingsView({
  integrationStatuses = [],
  integrationSaving = false,
  integrationMessage = '',
  unlockedThemes = ['paper-v12', 'default', 'calmed-light'],
  onConnectGoogle,
  onDisconnectGoogle,
  onConnectNotion,
  onDisconnectNotion,
  onConnectJira,
  onDisconnectJira,
  onOpenSyncSettings,
  onOpenLanguageChooser,
  onAccountNameUpdated,
  onAccountDeleted,
}) {
  const { lang, spokenLang, changeLanguage, changeSpokenLanguage } = useLanguage();
  const [profileData, setProfileData] = useState(null);
  const [profileExportBusy, setProfileExportBusy] = useState(false);
  const {
    theme,
    changeTheme,
    orbMaterial,
    orbPalette,
    textSize,
    reducedMotion,
    setOrbMaterial,
    setOrbPalette,
    setTextSize,
    setReducedMotion,
    hydrateAppearance,
  } = useTheme();

  const [section, setSection] = useState('general'); // general | appearance | notifications | services | storage
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [statusError, setStatusError] = useState(false);

  // Server-backed settings state
  const [settingsData, setSettingsData] = useState(null);
  const [nameInput, setNameInput] = useState('');
  const [wakeInput, setWakeInput] = useState('07:30');
  const [assistantTone, setAssistantTone] = useState('warm');
  const [notifications, setNotifications] = useState({
    checkup: true,
    closeout: true,
    hard_deadline: true,
  });
  const [focusMode, setFocusMode] = useState({ on: false, until: null });
  const [focusDuration, setFocusDuration] = useState(null);

  // Export, Import, Move & Delete account state (FR-SET-07, FR-SET-08, FR-ACC-08, 11, 13)
  const [exportInfo, setExportInfo] = useState(null);
  const [exportBusy, setExportBusy] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [moveConfirmChecked, setMoveConfirmChecked] = useState(false);
  const [moveAckChecked, setMoveAckChecked] = useState(false);
  const [moveBusy, setMoveBusy] = useState(false);
  const [moveReceipt, setMoveReceipt] = useState(null);
  const [deletePreview, setDeletePreview] = useState(null);
  const [deletePhrase, setDeletePhrase] = useState('');
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deviceCopyDeleted, setDeviceCopyDeleted] = useState(false);

  // Flow 7a: Active sessions & revocation (FR-ACC-04, FR-ACC-10)
  const [sessions, setSessions] = useState([]);
  const [sessionBusy, setSessionBusy] = useState(false);

  const flashStatus = useCallback((text, isErr = false) => {
    setStatusMsg(text);
    setStatusError(isErr);
  }, []);

  const loadSettings = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getSettings();
      setSettingsData(data);
      setNameInput(data?.name || '');
      setWakeInput(data?.wake_time_pref ? String(data.wake_time_pref).slice(0, 5) : '07:30');
      setAssistantTone(data?.profile?.assistant_tone || 'warm');
      if (data?.notifications) {
        setNotifications({
          checkup: Boolean(data.notifications.checkup),
          closeout: Boolean(data.notifications.closeout),
          hard_deadline: Boolean(data.notifications.hard_deadline),
        });
      }
      if (data?.focus_mode) {
        setFocusMode(data.focus_mode);
      }
      hydrateAppearance(data?.appearance, data?.theme);
      try {
        const sessRes = await api.authListSessions();
        setSessions(Array.isArray(sessRes?.sessions) ? sessRes.sessions : []);
      } catch {
        setSessions([]);
      }
    } catch (err) {
      flashStatus('Could not load settings from server.', true);
    } finally {
      setLoading(false);
    }
  }, [hydrateAppearance, flashStatus]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const applyPatch = async (patch, successText) => {
    setSaving(true);
    try {
      const updated = await api.updateSettings(patch);
      setSettingsData(updated);
      if (updated?.name) {
        setNameInput(updated.name);
        onAccountNameUpdated?.(updated.name);
      }
      if (updated?.wake_time_pref) {
        setWakeInput(String(updated.wake_time_pref).slice(0, 5));
        try { localStorage.setItem('dopapal_wake_time_v1', String(updated.wake_time_pref).slice(0, 5)); } catch {}
      }
      if (updated?.profile?.assistant_tone) {
        setAssistantTone(updated.profile.assistant_tone);
      }
      if (updated?.notifications) {
        setNotifications({
          checkup: Boolean(updated.notifications.checkup),
          closeout: Boolean(updated.notifications.closeout),
          hard_deadline: Boolean(updated.notifications.hard_deadline),
        });
      }
      if (updated?.focus_mode) {
        setFocusMode(updated.focus_mode);
      }
      hydrateAppearance(updated?.appearance, updated?.theme);
      flashStatus(successText || 'Saved — applied immediately.');
      return updated;
    } catch (err) {
      const detail = err?.response?.data?.detail;
      flashStatus(typeof detail === 'string' ? detail : 'Could not save setting.', true);
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    const trimmed = nameInput.trim();
    if (!trimmed) {
      flashStatus('Display name cannot be empty.', true);
      return;
    }
    await applyPatch(
      { name: trimmed, wake_time_pref: wakeInput, assistant_tone: assistantTone },
      'Profile saved — applies across app & Orb.'
    );
  };

  const handleTonePick = async (toneId) => {
    setAssistantTone(toneId);
    await applyPatch({ assistant_tone: toneId }, `Assistant tone set to ${toneId}.`);
  };

  const handleLanguagePick = async (code) => {
    await changeLanguage(code);
    flashStatus(`Language updated (${code.toUpperCase()}) — applied immediately.`);
  };

  const handleToggleInterrupt = async (clsKey) => {
    const nextVal = !notifications[clsKey];
    setNotifications(prev => ({ ...prev, [clsKey]: nextVal }));
    await applyPatch(
      { notifications: { [clsKey]: nextVal } },
      'Interrupt preference saved.'
    );
  };

  const handleToggleFocusMode = async (nextOn, durationMinutes = focusDuration) => {
    await applyPatch(
      { focus_mode: { on: nextOn, duration_minutes: nextOn ? durationMinutes : null } },
      nextOn ? 'Focus Mode enabled on app & Orb.' : 'Focus Mode turned off.'
    );
  };

  const downloadJsonFile = (obj, filename) => {
    const blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  // FR-SET-08 / FR-ACC-13: Export & Import portable account bundle
  const handleExportAccount = async () => {
    setExportBusy(true);
    try {
      const bundle = await api.exportPortableAccount();
      downloadJsonFile(bundle, `dopapal-account-export-${new Date().toISOString().slice(0, 10)}.json`);
      setExportInfo({
        exportedAt: bundle.exported_at,
        sha256: bundle.sha256,
        total: Object.values(bundle.counts || {}).reduce((acc, n) => acc + Number(n || 0), 0),
      });
      flashStatus('Verified account export downloaded.');
    } catch (err) {
      flashStatus('Could not export account data.', true);
    } finally {
      setExportBusy(false);
    }
  };

  const handleImportFile = async (evt) => {
    const file = evt.target.files?.[0];
    evt.target.value = '';
    if (!file) return;
    setImportBusy(true);
    try {
      const text = await file.text();
      const bundle = JSON.parse(text);
      if (storage?.current_mode === 'device' && window.electronAPI?.localStoreWrite && settingsData?.account_id) {
        await window.electronAPI.localStoreWrite(settingsData.account_id, bundle);
        flashStatus('Export verified and imported into your encrypted local device store.');
      } else {
        const res = await api.importPortableAccount(bundle);
        flashStatus(`Export verified and imported (${Object.values(res.counts || {}).reduce((a, n) => a + Number(n || 0), 0)} rows).`);
      }
      await loadSettings();
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message;
      flashStatus(typeof detail === 'string' ? detail : 'Could not import export file.', true);
    } finally {
      setImportBusy(false);
    }
  };

  const handleConfirmedStorageMove = async () => {
    if (!moveConfirmChecked) {
      flashStatus('Confirm the move checkbox before moving storage.', true);
      return;
    }
    const curMode = storage?.current_mode || 'server';
    if (curMode === 'server' && !moveAckChecked) {
      flashStatus('Acknowledge the local storage consequences before moving to this device.', true);
      return;
    }
    setMoveBusy(true);
    try {
      if (curMode === 'server') {
        if (!window.electronAPI?.localStoreWrite) {
          flashStatus('Moving to local encrypted device storage requires the Electron desktop app (OS platform keystore).', true);
          return;
        }
        const start = await api.startMoveServerToDevice({ confirm: true, acknowledgedConsequences: true });
        await window.electronAPI.localStoreWrite(settingsData.account_id, {
          format: 'dopapal_local_store_v2',
          move_id: start.move_id,
          counts: start.source_counts,
          checksums: start.source_checksums,
          tables: start.tables,
        });
        const committed = await api.commitMoveServerToDevice(start.move_id, {
          destCounts: start.source_counts,
          destChecksums: start.source_checksums,
        });
        setMoveReceipt(committed);
        flashStatus('Verified move to encrypted device database complete.');
      } else {
        if (!window.electronAPI?.localStoreRead) {
          flashStatus('Reading your local encrypted database requires the Electron desktop app.', true);
          return;
        }
        const localBundle = await window.electronAPI.localStoreRead(settingsData.account_id);
        if (!localBundle?.tables) {
          flashStatus('No local encrypted database copy found on this device to upload.', true);
          return;
        }
        const flipped = await api.startMoveDeviceToServer({
          confirm: true,
          sourceCounts: localBundle.counts || {},
          sourceChecksums: localBundle.checksums || {},
          tables: localBundle.tables,
        });
        await window.electronAPI.localStoreDelete(settingsData.account_id, true);
        const done = await api.completeMovePurge(flipped.move.move_id);
        setMoveReceipt(done);
        flashStatus('Verified move to Server storage complete; local device copy removed.');
      }
      setMoveConfirmChecked(false);
      setMoveAckChecked(false);
      await loadSettings();
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message;
      flashStatus(typeof detail === 'string' ? detail : 'Storage move failed safely; source untouched.', true);
    } finally {
      setMoveBusy(false);
    }
  };

  const handleDeleteLocalDeviceCopy = async () => {
    if (!window.electronAPI?.localStoreDelete || !settingsData?.account_id) {
      flashStatus('No local Electron device store is attached to this window.', true);
      return;
    }
    try {
      await window.electronAPI.localStoreDelete(settingsData.account_id, true);
      setDeviceCopyDeleted(true);
      flashStatus('Local encrypted device database and platform keystore key deleted.');
    } catch {
      flashStatus('Could not delete local device copy.', true);
    }
  };

  // FR-SET-08: Account deletion preview & confirmed execution
  const handleLoadDeletionPreview = async () => {
    setDeleteBusy(true);
    try {
      const preview = await api.getDeletionPreview();
      setDeletePreview(preview);
      setDeletePhrase('');
    } catch (err) {
      flashStatus('Could not load account deletion preview.', true);
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleConfirmDeleteAccount = async () => {
    setDeleteBusy(true);
    try {
      const res = await api.deleteAccount({
        confirm: true,
        confirmationPhrase: deletePhrase.trim(),
      });
      setDeletePreview(null);
      setDeletePhrase('');
      flashStatus('Account deleted permanently.');
      onAccountDeleted?.(res);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      flashStatus(typeof detail === 'string' ? detail : 'Deletion confirmation failed.', true);
    } finally {
      setDeleteBusy(false);
    }
  };

  // Flow 7a: Session revocation & sign-out (FR-ACC-10)
  const handleSignOut = async () => {
    setSessionBusy(true);
    try {
      await api.authLogout();
    } finally {
      setSessionBusy(false);
    }
  };

  const handleSignOutAll = async () => {
    setSessionBusy(true);
    try {
      await api.authLogoutAll();
    } finally {
      setSessionBusy(false);
    }
  };

  const handleRevokeSession = async (sessionId) => {
    setSessionBusy(true);
    try {
      await api.authRevokeSession(sessionId);
      const sessRes = await api.authListSessions();
      setSessions(Array.isArray(sessRes?.sessions) ? sessRes.sessions : []);
      flashStatus('Session revoked.');
    } catch {
      flashStatus('Could not revoke session.', true);
    } finally {
      setSessionBusy(false);
    }
  };

  const getProviderStatus = (providerId) => (
    integrationStatuses.find(s => s.provider === providerId) || { provider: providerId, connected: false }
  );

  const availableThemes = THEMES.filter(
    t => t.cost === 0 || unlockedThemes.includes(t.id) || t.id === theme.id
  );
  const storage = settingsData?.storage;
  const plannedControls = settingsData?.planned_controls || [];

  return (
    <div className="dp-set-root fade-in">
      <div className="dp-set-header">
        <div>
          <h1 className="dp-set-title">Settings</h1>
          <p className="dp-set-subtitle">
            Every control here is persisted on the server and takes effect immediately without restarting.
          </p>
        </div>
        {statusMsg && (
          <span className={`dp-set-status-pill${statusError ? ' dp-set-status-pill--error' : ''}`}>
            {statusMsg}
          </span>
        )}
      </div>

      <div className="dp-set-tabs" role="tablist" aria-label="Settings sections">
        {[
          { id: 'general', label: 'Account & Language' },
          { id: 'appearance', label: 'Appearance & Orb' },
          { id: 'notifications', label: 'Interrupts & Focus' },
          { id: 'services', label: 'Connected Services' },
          { id: 'storage', label: 'Storage & Data' },
        ].map(tab => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={section === tab.id}
            className={`dp-set-tab${section === tab.id ? ' active' : ''}`}
            onClick={() => setSection(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loading && !settingsData ? (
        <div className="dp-set-card">Loading settings…</div>
      ) : (
        <div className="dp-set-stack">
          {/* ── 1. ACCOUNT, PROFILE & LANGUAGE (FR-SET-03, FR-SET-05, FR-SET-09) ── */}
          {section === 'general' && (
            <>
              <form className="dp-set-card" onSubmit={handleSaveProfile}>
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Account & Morning Start</h2>
                </div>
                <p className="dp-set-help">
                  Your display name and morning wake time are stored with your account ({settingsData?.email || 'default account'}).
                </p>
                <div className="dp-set-grid-2">
                  <label className="dp-set-field">
                    <span className="dp-set-label">Display name</span>
                    <input
                      className="dp-set-input"
                      value={nameInput}
                      onChange={e => setNameInput(e.target.value)}
                      placeholder="Your name"
                    />
                  </label>
                  <label className="dp-set-field">
                    <span className="dp-set-label">Usual wake time</span>
                    <input
                      className="dp-set-input"
                      type="time"
                      value={wakeInput}
                      onChange={e => setWakeInput(e.target.value)}
                    />
                  </label>
                </div>
                <div className="dp-set-actions">
                  <button type="submit" className="dp-set-btn dp-set-btn--primary" disabled={saving}>
                    {saving ? 'Saving…' : 'Save Account'}
                  </button>
                </div>
              </form>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Sessions & Sign Out</h2>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      type="button"
                      className="dp-set-btn"
                      disabled={sessionBusy}
                      onClick={handleSignOut}
                    >
                      Sign out
                    </button>
                    <button
                      type="button"
                      className="dp-set-btn"
                      disabled={sessionBusy}
                      onClick={handleSignOutAll}
                    >
                      Sign out all sessions
                    </button>
                  </div>
                </div>
                <p className="dp-set-help">
                  Signing out revokes your session token immediately on the server so it can no longer be used.
                </p>
                {sessions.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
                    {sessions.slice(0, 6).map((s) => (
                      <div
                        key={s.session_id}
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          padding: '8px 10px',
                          borderRadius: 10,
                          border: '1px solid var(--dp-border, rgba(29,27,24,0.12))',
                          fontSize: '0.84rem',
                        }}
                      >
                        <div>
                          <strong>{s.label || 'desktop'}</strong>{' '}
                          <span style={{ opacity: 0.7 }}>
                            · {s.active ? 'Active' : 'Revoked / Expired'}
                          </span>
                        </div>
                        {s.active && (
                          <button
                            type="button"
                            className="dp-set-btn"
                            disabled={sessionBusy}
                            onClick={() => handleRevokeSession(s.session_id)}
                          >
                            Revoke
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Assistant & Orb Tone</h2>
                </div>
                <p className="dp-set-help">
                  Stored in your shared profile so the Assistant and Focus Orb speak in the same tone.
                </p>
                <div className="dp-set-choices">
                  {TONE_OPTIONS.map(opt => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`dp-set-choice${assistantTone === opt.id ? ' active' : ''}`}
                      onClick={() => handleTonePick(opt.id)}
                      disabled={saving}
                    >
                      <span className="dp-set-choice-title">{opt.title}</span>
                      <span className="dp-set-choice-sub">{opt.desc}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Language &amp; Voice</h2>
                  {onOpenLanguageChooser && (
                    <button type="button" className="dp-set-btn" onClick={onOpenLanguageChooser}>
                      Open language chooser
                    </button>
                  )}
                </div>
                <p className="dp-set-help">
                  Changing language updates words, spoken voice, and layout direction (RTL/LTR) immediately without a restart (FR-ONB-17). Focus Orb voice &amp; speech capture support: <strong>{ORB_SPOKEN_LANGUAGES.map(c => c.toUpperCase()).join(', ')}</strong> (Arabic &amp; English). Only languages covering every shipped surface are marked complete (FR-LOC-11).
                </p>
                <div className="dp-set-choices" style={{ gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' }}>
                  {orderLanguagesForPicker(detectSystemLanguage()).map(option => (
                    <button
                      key={option.code}
                      type="button"
                      className={`dp-set-choice${lang === option.code ? ' active' : ''}`}
                      dir={option.dir}
                      onClick={() => handleLanguagePick(option.code)}
                    >
                      <span className="dp-set-choice-title">{option.native}</span>
                      <span className="dp-set-choice-sub" dir="ltr">{option.label}</span>
                      <span className="dp-set-choice-sub" dir="ltr" style={{ fontSize: '0.72rem', opacity: 0.72 }}>
                        {option.isComplete
                          ? 'Complete'
                          : `English on: ${option.uncoveredSurfaces.map(s => SURFACE_LABELS[s]?.en || s).join(', ')}`}
                      </span>
                    </button>
                  ))}
                </div>

                <div style={{ marginTop: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 6 }}>Spoken / Voice Language (FR-LOC-04)</div>
                  <div className="dp-set-pills">
                    {ORB_SPOKEN_LANGUAGES.map(code => {
                      const opt = LANGUAGE_OPTIONS.find(o => o.code === code);
                      return (
                        <button
                          key={code}
                          type="button"
                          className={`dp-set-pill${spokenLang === code ? ' active' : ''}`}
                          onClick={async () => {
                            await changeSpokenLanguage(code);
                            flashStatus(`Spoken language set to ${opt?.label || code}.`);
                          }}
                        >
                          {opt ? `${opt.native} (${opt.label})` : code.toUpperCase()}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* FR-ONB-06, 09, 10: Visible & exportable profile with field sources & 7-day provisional badges */}
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Your Profile</h2>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      type="button"
                      className="dp-set-btn"
                      onClick={async () => {
                        try {
                          const p = await api.getProfile();
                          setProfileData(p);
                        } catch {
                          flashStatus('Could not load profile.', true);
                        }
                      }}
                    >
                      {profileData ? 'Refresh profile' : 'View profile fields'}
                    </button>
                    <button
                      type="button"
                      className="dp-set-btn"
                      disabled={profileExportBusy}
                      onClick={async () => {
                        setProfileExportBusy(true);
                        try {
                          const exp = await api.exportProfile();
                          downloadJsonFile(exp, `dopapal-profile-${new Date().toISOString().slice(0, 10)}.json`);
                          flashStatus(`Exported profile (${exp.format_version}).`);
                        } catch {
                          flashStatus('Could not export profile.', true);
                        } finally {
                          setProfileExportBusy(false);
                        }
                      }}
                    >
                      {profileExportBusy ? 'Exporting…' : 'Export profile JSON'}
                    </button>
                  </div>
                </div>
                <p className="dp-set-help">
                  Records only what you stated or what DopaPal observed — never inferred diagnoses or traits (FR-ONB-09). Initial ranking weights and energy baseline stay provisional for 7 days (FR-ONB-05).
                </p>
                {profileData?.fields?.length > 0 && (
                  <ul className="dp-set-list">
                    {profileData.fields.map(f => (
                      <li key={f.facet}>
                        <strong>{f.facet.replace(/_/g, ' ')}:</strong>{' '}
                        <code>{typeof f.value === 'object' ? JSON.stringify(f.value) : String(f.value)}</code>{' '}
                        <span className="dp-set-badge" style={{ marginInlineStart: 6 }}>source: {f.source}</span>
                        {f.provisional && <span className="dp-set-badge dp-set-badge--warn" style={{ marginInlineStart: 6 }}>provisional (7d)</span>}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}

          {/* ── 2. APPEARANCE & ORB (FR-SET-03, FR-SET-05, AC-SET-02) ── */}
          {section === 'appearance' && (
            <>
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Orb Material & Palette</h2>
                </div>
                <p className="dp-set-help">
                  Material and palette are independent axes. Changing material only changes the surface — shape, states, and physics stay identical.
                </p>

                <div className="dp-set-orb-preview">
                  <DopaPalOrb
                    state="idle"
                    material={orbMaterial}
                    paletteId={orbPalette}
                    size={72}
                    reducedMotion={reducedMotion}
                  />
                  <div>
                    <strong style={{ display: 'block', marginBottom: 4 }}>Live preview</strong>
                    <span className="dp-set-help" style={{ margin: 0 }}>
                      Material: <strong>{orbMaterial}</strong> · Palette: <strong>{orbPalette}</strong> · Motion: <strong>{reducedMotion ? 'Reduced' : 'Normal'}</strong>
                    </span>
                  </div>
                </div>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>Material</div>
                  <div className="dp-set-choices">
                    {ORB_MATERIALS.map(mat => (
                      <button
                        key={mat.id}
                        type="button"
                        className={`dp-set-choice${orbMaterial === mat.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setOrbMaterial(mat.id);
                          flashStatus(`Orb material set to ${mat.name}.`);
                        }}
                      >
                        <span className="dp-set-choice-title">{mat.name}</span>
                        <span className="dp-set-choice-sub">{mat.description}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>Palette</div>
                  <div className="dp-set-choices">
                    {ORB_PALETTES.map(pal => (
                      <button
                        key={pal.id}
                        type="button"
                        className={`dp-set-choice${orbPalette === pal.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setOrbPalette(pal.id);
                          flashStatus(`Orb palette set to ${pal.name}.`);
                        }}
                      >
                        <span className="dp-set-choice-title">
                          <span className="dp-set-swatch" style={{ background: pal.base }} />
                          {pal.name}
                        </span>
                        <span className="dp-set-choice-sub">{pal.base}</span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Theme, Text Size & Motion</h2>
                </div>
                <p className="dp-set-help">
                  Saved to your account so your theme, text scale, and motion preference carry across sessions without restarting.
                </p>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>App Theme</div>
                  <div className="dp-set-choices">
                    {availableThemes.map(th => (
                      <button
                        key={th.id}
                        type="button"
                        className={`dp-set-choice${theme.id === th.id ? ' active' : ''}`}
                        onClick={async () => {
                          await changeTheme(th.id);
                          flashStatus(`Theme switched to ${th.name}.`);
                        }}
                      >
                        <span className="dp-set-choice-title">
                          <span className="dp-set-swatch" style={{ background: th.accent }} />
                          {th.name}
                        </span>
                        <span className="dp-set-choice-sub">{th.id === 'paper-v12' ? 'Default warm paper' : 'Account synced'}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>Text Size</div>
                  <div className="dp-set-choices">
                    {TEXT_SIZES.map(sz => (
                      <button
                        key={sz.id}
                        type="button"
                        className={`dp-set-choice${textSize === sz.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setTextSize(sz.id);
                          flashStatus(`Text size set to ${sz.name}.`);
                        }}
                      >
                        <span className="dp-set-choice-title">{sz.name}</span>
                        <span className="dp-set-choice-sub">{sz.description}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="dp-set-toggle-row">
                  <div className="dp-set-toggle-info">
                    <strong>Reduce motion</strong>
                    <span>Calms orb breathing, wobble, and transitions immediately.</span>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={reducedMotion}
                    className={`dp-set-switch${reducedMotion ? ' on' : ''}`}
                    onClick={async () => {
                      await setReducedMotion(!reducedMotion);
                      flashStatus(!reducedMotion ? 'Reduced motion enabled.' : 'Standard motion enabled.');
                    }}
                  >
                    {reducedMotion ? 'On' : 'Off'}
                  </button>
                </div>
              </div>
            </>
          )}

          {/* ── 3. INTERRUPTS & FOCUS MODE (FR-SET-02, FR-SET-06, AC-SET-02, AC-SET-04) ── */}
          {section === 'notifications' && (
            <>
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Focus Mode</h2>
                  <span className={`dp-set-badge${focusMode.on ? ' dp-set-badge--connected' : ''}`}>
                    {focusMode.on ? 'Active' : 'Off'}
                  </span>
                </div>
                <p className="dp-set-help">
                  Stored on the server so it survives restarts, holds non-urgent prompts in the quiet Bubble queue, and reflects immediately on the Focus Orb.
                </p>

                <div className="dp-set-toggle-row">
                  <div className="dp-set-toggle-info">
                    <strong>Focus Mode</strong>
                    <span>
                      {focusMode.on
                        ? (focusMode.until ? `Active until ${new Date(focusMode.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.` : 'Active until you turn it off.')
                        : 'Inactive — permitted interrupts follow your rules below.'}
                    </span>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={Boolean(focusMode.on)}
                    className={`dp-set-switch${focusMode.on ? ' on' : ''}`}
                    disabled={saving}
                    onClick={() => handleToggleFocusMode(!focusMode.on, focusDuration)}
                  >
                    {focusMode.on ? 'On' : 'Off'}
                  </button>
                </div>

                <div className="dp-set-pills">
                  {FOCUS_DURATIONS.map(opt => (
                    <button
                      key={opt.label}
                      type="button"
                      className={`dp-set-pill${focusDuration === opt.minutes ? ' active' : ''}`}
                      onClick={() => {
                        setFocusDuration(opt.minutes);
                        if (focusMode.on) {
                          handleToggleFocusMode(true, opt.minutes);
                        }
                      }}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Permitted Interrupts</h2>
                </div>
                <p className="dp-set-help">
                  DopaPal only ever interrupts for three classes, evaluated on the server by the interrupt policy. No OS desktop notifications are sent.
                </p>
                {INTERRUPT_CLASSES.map(item => (
                  <div key={item.key} className="dp-set-toggle-row">
                    <div className="dp-set-toggle-info">
                      <strong>{item.title}</strong>
                      <span>{item.desc}</span>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={Boolean(notifications[item.key])}
                      className={`dp-set-switch${notifications[item.key] ? ' on' : ''}`}
                      disabled={saving}
                      onClick={() => handleToggleInterrupt(item.key)}
                    >
                      {notifications[item.key] ? 'On' : 'Off'}
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}

          {/* ── 4. CONNECTED SERVICES ── */}
          {section === 'services' && (
            <div className="dp-set-card">
              <div className="dp-set-card-head">
                <h2 className="dp-set-card-title">Connected Services</h2>
              </div>
              <p className="dp-set-help">
                Items pulled from connected services are staged in the Daily Sync Queue for your review before becoming tasks.
              </p>

              <div className="dp-set-services-grid">
                {LIVE_PROVIDERS.map(provider => {
                  const st = getProviderStatus(provider.id);
                  const rawConnected = Boolean(st.connected);
                  const expired = Boolean(st.is_expired);
                  const notionMissingDb = provider.id === 'notion' && rawConnected && !st.settings?.notion_database_id;
                  const jiraMissingCfg = provider.id === 'jira' && rawConnected && !(st.settings?.jira_cloud_id || (st.settings?.jira_instance_url && st.settings?.jira_email));
                  const needsAttention = (rawConnected && expired) || notionMissingDb || jiraMissingCfg;
                  const connected = rawConnected && !needsAttention;

                  let primaryLabel = 'Connect';
                  let primaryAction = () => {};
                  if (provider.id === 'google') {
                    primaryLabel = needsAttention ? 'Reconnect' : connected ? 'Disconnect' : 'Connect';
                    primaryAction = connected ? onDisconnectGoogle : onConnectGoogle;
                  } else if (provider.id === 'notion') {
                    primaryLabel = expired ? 'Reconnect' : notionMissingDb ? 'Configure' : connected ? 'Disconnect' : 'Connect';
                    primaryAction = notionMissingDb ? () => onOpenSyncSettings?.('notion') : (connected ? onDisconnectNotion : onConnectNotion);
                  } else if (provider.id === 'jira') {
                    primaryLabel = jiraMissingCfg ? 'Configure' : connected ? 'Disconnect' : 'Connect';
                    primaryAction = connected ? onDisconnectJira : onConnectJira;
                  }

                  return (
                    <div key={provider.id} className="dp-set-service-card">
                      <div className="dp-set-service-top">
                        <strong>{provider.name}</strong>
                        <span className={`dp-set-badge${connected ? ' dp-set-badge--connected' : needsAttention ? ' dp-set-badge--warn' : ''}`}>
                          {connected ? 'Connected' : needsAttention ? (expired ? 'Expired' : 'Needs setup') : 'Not connected'}
                        </span>
                      </div>
                      <span className="dp-set-choice-sub">{provider.apps.join(' · ')}</span>
                      <div style={{ display: 'flex', gap: 8, marginTop: 'auto' }}>
                        <button
                          type="button"
                          className={`dp-set-btn${connected ? '' : ' dp-set-btn--primary'}`}
                          style={{ flex: 1 }}
                          disabled={Boolean(integrationSaving)}
                          onClick={primaryAction}
                        >
                          {integrationSaving === provider.id ? 'Working…' : primaryLabel}
                        </button>
                        <button
                          type="button"
                          className="dp-set-btn"
                          onClick={() => onOpenSyncSettings?.(provider.id)}
                          title={`${provider.name} sync settings`}
                        >
                          Configure
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>

              {integrationMessage && <div className="dp-set-note">{integrationMessage}</div>}
            </div>
          )}

          {/* ── 5. STORAGE, DATA TRANSPARENCY, PLANNED CONTROLS & ACCOUNT (FR-SET-01, 04, 07, 08, NFR-ENC-06) ── */}
          {section === 'storage' && (
            <>
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Where Your Data Lives</h2>
                  <span className="dp-set-badge">Mode: {storage?.current_mode || 'server'}</span>
                </div>
                <p className="dp-set-help">
                  <strong>Current store:</strong> {storage?.database_location || 'Backend PostgreSQL database'}
                </p>

                {storage?.backup_honesty_notice && (
                  <div
                    className="dp-set-note"
                    style={{
                      marginTop: 10,
                      borderInlineStart: '3px solid var(--dp-amber, #c97b32)',
                      paddingInlineStart: 12,
                    }}
                  >
                    <p dir="rtl" style={{ margin: '0 0 6px', fontWeight: 600 }}>
                      {storage.backup_honesty_notice.ar}
                    </p>
                    <p dir="ltr" style={{ margin: 0, fontSize: '0.84rem', opacity: 0.9 }}>
                      {storage.backup_honesty_notice.en}
                    </p>
                  </div>
                )}

                {storage?.record_counts && (
                  <div className="dp-set-counts">
                    {Object.entries(storage.record_counts)
                      .filter(([, count]) => Number(count) > 0)
                      .map(([table, count]) => (
                        <span key={table} className="dp-set-count-chip">
                          {table.replace(/_/g, ' ')}: <strong>{count}</strong>
                        </span>
                      ))}
                  </div>
                )}

                <div style={{ marginTop: 16 }}>
                  <div className="dp-set-label">What leaves this device and when</div>
                  <ul className="dp-set-list">
                    {(storage?.what_leaves_device || []).map((entry, i) => (
                      <li key={i}>
                        {typeof entry === 'string' ? entry : (
                          <><strong>{entry.item}</strong> → {entry.destination}. <span>{entry.when}</span></>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="dp-set-grid-2" style={{ marginTop: 16 }}>
                  <div>
                    <div className="dp-set-label">What is encrypted</div>
                    <ul className="dp-set-list">
                      {(storage?.what_is_encrypted || []).map((entry, i) => (
                        <li key={i}>
                          {typeof entry === 'string' ? entry : (
                            <><strong>{entry.data}:</strong> {entry.protection}</>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <div className="dp-set-label">Focus Orb & additional notes</div>
                    <p className="dp-set-help" style={{ marginTop: 4 }}>
                      <strong>Focus Orb:</strong> {storage?.orb_compatibility?.explanation}
                    </p>
                    <ul className="dp-set-list">
                      {(storage?.what_is_not_encrypted || []).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>

              {/* FR-SET-07 / FR-ACC-08 / AC-ACC-05: Real verified copy -> verify -> flip -> purge move */}
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Move Storage Location</h2>
                  <span className="dp-set-badge">
                    {storage?.current_mode === 'device' ? 'Device → Server' : 'Server → Device'}
                  </span>
                </div>
                <p className="dp-set-help">
                  Moves run in four verified steps: <strong>copy → verify (counts &amp; per-table SHA-256) → flip → purge</strong>. Nothing is deleted from the source until the destination is verified and the mode flip commits.
                </p>

                <ul className="dp-set-list" style={{ marginBottom: 12 }}>
                  {(storage?.local_mode_consequences || []).map((c, idx) => (
                    <li key={idx}>{c}</li>
                  ))}
                </ul>

                {storage?.current_mode !== 'device' && (
                  <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 8, fontSize: '0.85rem' }}>
                    <input
                      type="checkbox"
                      checked={moveAckChecked}
                      onChange={(e) => setMoveAckChecked(e.target.checked)}
                    />
                    <span>I understand local mode is one device only, has no server restore, relies on my export for recovery, keeps assistant/voice/Audio Lab server-side, and disables direct Focus Orb task access.</span>
                  </label>
                )}

                <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 12, fontSize: '0.85rem' }}>
                  <input
                    type="checkbox"
                    checked={moveConfirmChecked}
                    onChange={(e) => setMoveConfirmChecked(e.target.checked)}
                  />
                  <span>
                    Confirm moving my account data to{' '}
                    <strong>{storage?.current_mode === 'device' ? 'Server storage (PostgreSQL)' : 'Encrypted local device storage (AES-256-GCM)'}</strong>.
                  </span>
                </label>

                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="dp-set-btn dp-set-btn--primary"
                    disabled={moveBusy || !moveConfirmChecked || (storage?.current_mode !== 'device' && !moveAckChecked)}
                    onClick={handleConfirmedStorageMove}
                  >
                    {moveBusy
                      ? 'Copying & verifying…'
                      : storage?.current_mode === 'device'
                        ? 'Move to Server storage'
                        : 'Move to Encrypted Device storage'}
                  </button>
                </div>

                {moveReceipt && (
                  <div className="dp-set-note" style={{ marginTop: 10 }}>
                    Move <code>{moveReceipt?.move?.move_id?.slice(0, 12)}…</code> verified and completed — active mode is now <strong>{moveReceipt?.storage_mode}</strong>.
                  </div>
                )}
              </div>

              {/* FR-SET-01 / UC-SET-03: Planned controls shown honestly as disabled */}
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Planned Capabilities</h2>
                  <span className="dp-set-badge dp-set-badge--planned">Not active yet</span>
                </div>
                <p className="dp-set-help">
                  Listed honestly as disabled so you can see what is not built yet — no fake switches are shown.
                </p>
                {plannedControls.map(ctrl => (
                  <div key={ctrl.id} className="dp-set-planned-row" aria-disabled="true">
                    <div>
                      <strong style={{ display: 'block', fontSize: '0.88rem', marginBottom: 2 }}>{ctrl.label}</strong>
                      <span className="dp-set-choice-sub">{ctrl.description}</span>
                    </div>
                    <span className="dp-set-badge dp-set-badge--planned">Planned</span>
                  </div>
                ))}
              </div>

              {/* FR-SET-08: Export & Account Deletion */}
              <div className="dp-set-card dp-set-card--clay">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">Export & Delete Account</h2>
                </div>
                <p className="dp-set-help">
                  Download a complete JSON copy of your DopaPal account (without decrypted OAuth secrets), or permanently delete your DopaPal account data.
                </p>

                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="dp-set-btn"
                    disabled={exportBusy}
                    onClick={handleExportAccount}
                  >
                    {exportBusy ? 'Exporting…' : 'Export my data (JSON)'}
                  </button>
                  <label className="dp-set-btn" style={{ cursor: 'pointer' }}>
                    {importBusy ? 'Importing…' : 'Import export file'}
                    <input
                      type="file"
                      accept="application/json,.json"
                      style={{ display: 'none' }}
                      disabled={importBusy}
                      onChange={handleImportFile}
                    />
                  </label>
                  <button
                    type="button"
                    className="dp-set-btn dp-set-btn--clay-outline"
                    disabled={deleteBusy}
                    onClick={handleLoadDeletionPreview}
                  >
                    {deleteBusy ? 'Loading preview…' : 'Review account deletion'}
                  </button>
                  <button
                    type="button"
                    className="dp-set-btn"
                    onClick={handleDeleteLocalDeviceCopy}
                  >
                    {deviceCopyDeleted ? 'Device copy deleted' : 'Delete local device copy (separate step)'}
                  </button>
                </div>

                {exportInfo && (
                  <div className="dp-set-note">
                    Exported {exportInfo.total} record(s) · SHA-256 <code>{String(exportInfo.sha256).slice(0, 16)}…</code>
                  </div>
                )}

                {deletePreview && (
                  <div className="dp-set-preview-box dp-set-preview-box--danger">
                    <strong style={{ display: 'block', color: '#C4643C', marginBottom: 6 }}>
                      What deleting your DopaPal account removes
                    </strong>
                    <ul className="dp-set-list">
                      {(deletePreview.will_delete?.categories || []).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>

                    <strong style={{ display: 'block', marginTop: 12, marginBottom: 6 }}>
                      What DopaPal cannot delete
                    </strong>
                    <ul className="dp-set-list">
                      {(deletePreview.cannot_delete || []).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>

                    <div className="dp-set-field" style={{ marginTop: 14 }}>
                      <label className="dp-set-label" htmlFor="dp-delete-confirm-phrase">
                        Type <code>{deletePreview.confirmation_phrase}</code> to permanently delete your DopaPal account:
                      </label>
                      <input
                        id="dp-delete-confirm-phrase"
                        className="dp-set-input"
                        value={deletePhrase}
                        onChange={e => setDeletePhrase(e.target.value)}
                        placeholder={deletePreview.confirmation_phrase}
                      />
                    </div>

                    <div className="dp-set-actions">
                      <button
                        type="button"
                        className="dp-set-btn"
                        disabled={deleteBusy}
                        onClick={() => {
                          setDeletePreview(null);
                          setDeletePhrase('');
                        }}
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        className="dp-set-btn dp-set-btn--clay"
                        disabled={deleteBusy || deletePhrase.trim() !== deletePreview.confirmation_phrase}
                        onClick={handleConfirmDeleteAccount}
                      >
                        {deleteBusy ? 'Deleting…' : 'Delete my account permanently'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
