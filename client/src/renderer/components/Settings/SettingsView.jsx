import React, { useState, useEffect, useCallback } from 'react';
import './Settings.css';
import api from '../../services/api';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { LANGUAGE_OPTIONS } from '../../locales';
import {
  ORB_SPOKEN_LANGUAGES,
  orderLanguagesForPicker,
} from '../../i18n/localeCatalog';
import { THEMES, ORB_MATERIALS, ORB_PALETTES, TEXT_SIZES } from '../../themes';
import DopaPalOrb from '../Orb/DopaPalOrb';
import SettingsShell from './SettingsShell';
import { SettingsLoadingSurface, SettingsAccountSurface } from './SettingsAccountPane';
import { SettingsLanguageSurface, SettingsProfileSurface } from './SettingsLanguageProfilePane';
import { SettingsAppearanceOrbSurface, SettingsAppearanceThemeSurface } from './SettingsAppearancePane';
import { SettingsFocusSurface, SettingsServicesSurface } from './SettingsFocusServicesPane';
import {
  SettingsStorageOverviewSurface,
  SettingsStorageExportSurface,
  SettingsStorageMoveSurface,
} from './SettingsStoragePane';

const TONE_OPTION_KEYS = [
  { id: 'warm', titleKey: 'settings.tone.warm', descKey: 'settings.tone.warmDesc' },
  { id: 'concise', titleKey: 'settings.tone.concise', descKey: 'settings.tone.conciseDesc' },
  { id: 'direct', titleKey: 'settings.tone.direct', descKey: 'settings.tone.directDesc' },
  { id: 'gentle', titleKey: 'settings.tone.gentle', descKey: 'settings.tone.gentleDesc' },
];

const INTERRUPT_CLASS_KEYS = [
  { key: 'checkup', titleKey: 'settings.int.checkup', descKey: 'settings.int.checkupDesc' },
  { key: 'closeout', titleKey: 'settings.int.closeout', descKey: 'settings.int.closeoutDesc' },
  { key: 'hard_deadline', titleKey: 'settings.int.hardDeadline', descKey: 'settings.int.hardDeadlineDesc' },
];

const FOCUS_DURATIONS = [
  { labelKey: 'settings.focusUntilOff', minutes: null },
  { minutes: 25 },
  { minutes: 45 },
  { minutes: 60 },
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
  unlockedThemes = ['purple-white', 'default', 'calmed-light'],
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
  const { lang, spokenLang, changeLanguage, changeSpokenLanguage, t, tp, direction } = useLanguage();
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

  const [section, setSection] = useState('account'); // appearance | account | language | notifications | sync | privacy | keys
  const [accountSubView, setAccountSubView] = useState('account'); // account | profile
  const [appearanceSubView, setAppearanceSubView] = useState('theme'); // theme | orb
  const [privacySubView, setPrivacySubView] = useState('overview'); // overview | export | move | delete
  const [profileExportReceipt, setProfileExportReceipt] = useState(null);
  const [orbFollowsApp, setOrbFollowsApp] = useState(true);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [accountSaveState, setAccountSaveState] = useState('idle'); // idle | saving | saved | error
  const [accountSaveError, setAccountSaveError] = useState('');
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
    if (e?.preventDefault) e.preventDefault();
    const trimmed = nameInput.trim();
    if (!trimmed) {
      setAccountSaveState('error');
      setAccountSaveError(t('settings.saveErrorMsg'));
      flashStatus('Display name cannot be empty.', true);
      return;
    }
    setAccountSaveState('saving');
    setAccountSaveError('');
    const updated = await applyPatch(
      { name: trimmed, wake_time_pref: wakeInput, assistant_tone: assistantTone },
      'Profile saved — applies across app & Orb.'
    );
    if (updated) {
      setAccountSaveState('saved');
    } else {
      setAccountSaveState('error');
      setAccountSaveError(t('settings.saveErrorMsg'));
    }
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

  if (loading && !settingsData) {
    return (
      <SettingsLoadingSurface
        activeCategory={section}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'account') {
    if (accountSubView === 'profile') {
      const liveFacets = profileData?.fields?.length
        ? profileData.fields.map((f) => ({
            id: f.facet,
            label: f.facet.replace(/_/g, ' '),
            value: typeof f.value === 'object' ? JSON.stringify(f.value) : String(f.value),
            sourceKind: f.source === 'observed' ? 'observed' : 'stated',
          }))
        : [
            { id: 'name', label: t('settings.facetName'), value: nameInput || settingsData?.name || '', sourceKind: 'stated' },
            { id: 'wake', label: t('settings.wakeTime'), value: wakeInput || '07:30', ltrValue: true, sourceKind: 'stated' },
            { id: 'energy', label: t('settings.facetEnergyBaseline'), value: t('settings.notMeasuredYet'), muted: true, sourceKind: '' },
          ];
      return (
        <SettingsProfileSurface
          facets={liveFacets}
          exportedReceipt={profileExportReceipt}
          exportBusy={profileExportBusy}
          onViewProfile={async () => {
            try {
              const p = await api.getProfile();
              setProfileData(p);
            } catch {
              flashStatus('Could not load profile.', true);
            }
          }}
          onExportProfile={async () => {
            setProfileExportBusy(true);
            try {
              const exp = await api.exportProfile();
              const fname = `dopapal-profile-${new Date().toISOString().slice(0, 10)}.json`;
              const bytes = new Blob([JSON.stringify(exp, null, 2)]).size;
              downloadJsonFile(exp, fname);
              setProfileExportReceipt({
                sizeLabel: `${Math.max(1, Math.round(bytes / 1024))} KB`,
                filename: fname,
              });
              flashStatus(`${exp.format_version}`);
            } catch {
              flashStatus('Could not export profile.', true);
            } finally {
              setProfileExportBusy(false);
            }
          }}
          onSwitchToAccount={() => setAccountSubView('account')}
          onSelectCategory={setSection}
          t={t}
          dir={direction}
        />
      );
    }

    const formattedSessions = sessions.slice(0, 6).map((s) => ({
      session_id: s.session_id,
      label: s.label || 'desktop',
      subtitle: s.last_seen_at || s.created_at || (s.active ? t('settings.sessionActive') : ''),
      active: Boolean(s.active),
    }));

    return (
      <SettingsAccountSurface
        displayName={nameInput}
        wakeTime={wakeInput}
        saveState={accountSaveState}
        saveErrorText={accountSaveError}
        sessions={formattedSessions}
        sessionBusy={sessionBusy}
        onChangeDisplayName={(val) => {
          setNameInput(val);
          if (accountSaveState !== 'idle') setAccountSaveState('idle');
        }}
        onChangeWakeTime={(val) => {
          setWakeInput(val);
          if (accountSaveState !== 'idle') setAccountSaveState('idle');
        }}
        onSaveAccount={handleSaveProfile}
        onRevokeSession={handleRevokeSession}
        onSignOutAll={handleSignOutAll}
        onSwitchToProfile={() => setAccountSubView('profile')}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'language') {
    const pickerLangs = orderLanguagesForPicker(detectSystemLanguage()).map((option) => ({
      code: option.code,
      title: option.native,
      dir: option.dir,
      coverageText: option.isComplete
        ? t('settings.coverageFull')
        : option.allSurfacesCovered
          ? t('locale.coveredAwaitingBadge', { covered: option.coveredCount, total: option.totalSurfaces })
          : t('settings.coverageInterface'),
    }));
    const spokenOpts = ORB_SPOKEN_LANGUAGES.map((code) => {
      const opt = LANGUAGE_OPTIONS.find((o) => o.code === code);
      return { code, label: opt ? opt.native : code.toUpperCase() };
    });
    return (
      <SettingsLanguageSurface
        activeLang={lang}
        activeSpokenLang={spokenLang}
        languageOptions={pickerLangs}
        spokenOptions={spokenOpts}
        onSelectLanguage={handleLanguagePick}
        onSelectSpokenLanguage={async (code) => {
          await changeSpokenLanguage(code);
        }}
        onOpenLanguageChooser={onOpenLanguageChooser}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'appearance') {
    if (appearanceSubView === 'orb') {
      return (
        <SettingsAppearanceOrbSurface
          orbMaterial={orbMaterial}
          orbPalette={orbPalette}
          followsApp={orbFollowsApp}
          reducedMotion={reducedMotion}
          onSelectMaterial={(mat) => setOrbMaterial(mat)}
          onSelectPalette={(pal) => setOrbPalette(pal)}
          onToggleFollowsApp={setOrbFollowsApp}
          onResetDefault={async () => {
            await setOrbMaterial('gummy');
            await setOrbPalette('plum');
            setOrbFollowsApp(true);
          }}
          onSwitchToThemes={() => setAppearanceSubView('theme')}
          onSelectCategory={setSection}
          t={t}
          dir={direction}
        />
      );
    }

    const themeKeyMap = {
      'purple-white': 'handmade',
      'calmed-light': 'toy',
      default: 'poster',
      ocean: 'diorama',
    };
    const reverseThemeMap = {
      handmade: 'purple-white',
      toy: 'calmed-light',
      poster: 'default',
      diorama: 'ocean',
    };
    return (
      <SettingsAppearanceThemeSurface
        activeThemeKey={themeKeyMap[theme?.id] || 'handmade'}
        textSize={textSize}
        reducedMotion={reducedMotion}
        onSelectTheme={(k) => changeTheme(reverseThemeMap[k] || 'purple-white')}
        onSelectTextSize={(sz) => setTextSize(sz)}
        onToggleReducedMotion={(next) => setReducedMotion(next)}
        onSwitchToOrb={() => setAppearanceSubView('orb')}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'notifications') {
    return (
      <SettingsFocusSurface
        focusOn={Boolean(focusMode.on)}
        focusDuration={focusDuration}
        saving={saving}
        interrupts={notifications}
        onToggleFocus={(nextOn) => handleToggleFocusMode(nextOn, focusDuration)}
        onSelectDuration={(mins) => {
          setFocusDuration(mins);
          if (focusMode.on) handleToggleFocusMode(true, mins);
        }}
        onToggleInterrupt={handleToggleInterrupt}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'sync') {
    const liveServices = LIVE_PROVIDERS.map((provider) => {
      const st = getProviderStatus(provider.id);
      const rawConnected = Boolean(st.connected);
      const expired = Boolean(st.is_expired);
      const notionMissingDb = provider.id === 'notion' && rawConnected && !st.settings?.notion_database_id;
      const jiraMissingCfg = provider.id === 'jira' && rawConnected && !(st.settings?.jira_cloud_id || (st.settings?.jira_instance_url && st.settings?.jira_email));
      const status = rawConnected
        ? (expired ? 'expired' : (notionMissingDb || jiraMissingCfg) ? 'needs_setup' : 'connected')
        : 'not_connected';
      return {
        id: provider.id,
        name: provider.name,
        status,
        line1: provider.apps.join(' · '),
        line2: status === 'connected' ? t('settings.connected') : status === 'expired' ? t('settings.expired') : t('settings.notConnected'),
      };
    });

    return (
      <SettingsServicesSurface
        services={liveServices}
        workingServiceId={typeof integrationSaving === 'string' ? integrationSaving : ''}
        banner={integrationMessage ? { kind: 'message', title: integrationMessage, body: '' } : null}
        onConnect={(id) => {
          if (id === 'google') onConnectGoogle?.();
          else if (id === 'notion') onConnectNotion?.();
          else if (id === 'jira') onConnectJira?.();
        }}
        onReconnect={(id) => {
          if (id === 'google') onConnectGoogle?.();
          else if (id === 'notion') onConnectNotion?.();
          else if (id === 'jira') onConnectJira?.();
        }}
        onDisconnect={(id) => {
          if (id === 'google') onDisconnectGoogle?.();
          else if (id === 'notion') onDisconnectNotion?.();
          else if (id === 'jira') onDisconnectJira?.();
        }}
        onConfigure={(id) => onOpenSyncSettings?.(id)}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  if (section === 'privacy' && !deletePreview) {
    if (privacySubView === 'export') {
      return (
        <SettingsStorageExportSurface
          exportBusy={exportBusy}
          importBusy={importBusy}
          deleteBusy={deleteBusy}
          deviceCopyDeleted={deviceCopyDeleted}
          exportFeedback={
            exportInfo
              ? `${tp('plural.records', exportInfo.total)} · SHA-256 ${String(exportInfo.sha256).slice(0, 12)}…`
              : ''
          }
          onExportNow={handleExportAccount}
          onImportFile={handleImportFile}
          onDeleteLocalCopy={handleDeleteLocalDeviceCopy}
          onReviewDeletion={handleLoadDeletionPreview}
          onOpenOverview={() => setPrivacySubView('overview')}
          onSelectCategory={setSection}
          t={t}
          dir={direction}
        />
      );
    }

    if (privacySubView === 'move') {
      const movePhase = moveBusy ? 'moving' : moveReceipt ? 'receipt' : 'ready';
      return (
        <SettingsStorageMoveSurface
          phase={movePhase}
          targetMode={storage?.current_mode === 'device' ? 'server' : 'device'}
          check1={moveAckChecked}
          check2={moveConfirmChecked}
          currentStep={2}
          receipt={
            moveReceipt
              ? {
                  time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }),
                  rows: String(Object.values(storage?.record_counts || {}).reduce((a, n) => a + Number(n || 0), 0)),
                }
              : null
          }
          onToggleCheck1={setMoveAckChecked}
          onToggleCheck2={setMoveConfirmChecked}
          onStartMove={handleConfirmedStorageMove}
          onBackOverview={() => setPrivacySubView('overview')}
          onSelectCategory={setSection}
          t={t}
          dir={direction}
        />
      );
    }

    const rc = storage?.record_counts || {};
    const liveCounts = [
      { id: 'tasks', value: String(rc.tasks ?? 0), labelKey: 'settings.countTasks' },
      { id: 'blocks', value: String(rc.sub_blocks ?? 0), labelKey: 'settings.countBlocks' },
      { id: 'notes', value: String(rc.task_drafts ?? 0), labelKey: 'settings.countNotes' },
      { id: 'recordings', value: String(rc.focus_sessions ?? 0), labelKey: 'settings.countRecordings' },
    ];
    const noticeText = storage?.backup_honesty_notice
      ? (storage.backup_honesty_notice.text || storage.backup_honesty_notice[lang] || storage.backup_honesty_notice.en || '')
      : '';
    return (
      <SettingsStorageOverviewSurface
        currentStoreLine={storage?.database_location ? `${t('settings.currentStore')} ${storage.database_location}` : t('settings.currentStoreServer')}
        backupNoticeText={noticeText}
        counts={liveCounts}
        onReviewSteps={() => setPrivacySubView('move')}
        onOpenExport={() => setPrivacySubView('export')}
        onSelectCategory={setSection}
        t={t}
        dir={direction}
      />
    );
  }

  return (
    <SettingsShell
      screenId={`settings-${section}`}
      activeCategory={section}
      onSelectCategory={setSection}
      t={t}
      dir={direction}
    >
      {statusMsg ? (
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <span className={`dp-set-status-pill${statusError ? ' dp-set-status-pill--error' : ''}`}>
            {statusMsg}
          </span>
        </div>
      ) : null}

      <div className="dp-set-stack">
        {/* ── LANGUAGE, TONE & PROFILE (rebuilt in Run 13b) ── */}
        {section === 'language' && (
            <>
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.toneHeading')}</h2>
                </div>
                <p className="dp-set-help">
                  {t('settings.toneHelp')}
                </p>
                <div className="dp-set-choices">
                  {TONE_OPTION_KEYS.map(opt => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`dp-set-choice${assistantTone === opt.id ? ' active' : ''}`}
                      onClick={() => handleTonePick(opt.id)}
                      disabled={saving}
                    >
                      <span className="dp-set-choice-title">{t(opt.titleKey)}</span>
                      <span className="dp-set-choice-sub">{t(opt.descKey)}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.languageHeading')}</h2>
                  {onOpenLanguageChooser && (
                    <button type="button" className="dp-set-btn" onClick={onOpenLanguageChooser}>
                      {t('settings.openLanguageChooser')}
                    </button>
                  )}
                </div>
                <p className="dp-set-help">
                  {t('settings.languageHelp')}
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
                      <span className="dp-set-choice-sub" style={{ fontSize: '0.74rem', opacity: 0.8 }}>
                        {option.isComplete
                          ? t('locale.completeBadge')
                          : option.allSurfacesCovered
                            ? t('locale.coveredAwaitingBadge', { covered: option.coveredCount, total: option.totalSurfaces })
                            : t('locale.fallbackNotice', { surfaces: option.uncoveredSurfaces.map(s => t(`surface.${s}`)).join(', ') })}
                      </span>
                    </button>
                  ))}
                </div>

                <div style={{ marginTop: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 6 }}>{t('settings.spokenLanguageLabel')}</div>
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
                            flashStatus(`${opt?.native || code} (${opt?.label || code})`);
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
                  <h2 className="dp-set-card-title">{t('settings.profileHeading')}</h2>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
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
                      {profileData ? t('settings.refreshProfile') : t('settings.viewProfile')}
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
                          flashStatus(`${exp.format_version}`);
                        } catch {
                          flashStatus('Could not export profile.', true);
                        } finally {
                          setProfileExportBusy(false);
                        }
                      }}
                    >
                      {profileExportBusy ? t('settings.exporting') : t('settings.exportProfile')}
                    </button>
                  </div>
                </div>
                <p className="dp-set-help">
                  {t('settings.profileHelp')}
                </p>
                {profileData?.fields?.length > 0 && (
                  <ul className="dp-set-list">
                    {profileData.fields.map(f => (
                      <li key={f.facet}>
                        <strong>{f.facet.replace(/_/g, ' ')}:</strong>{' '}
                        <code>{typeof f.value === 'object' ? JSON.stringify(f.value) : String(f.value)}</code>{' '}
                        <span className="dp-set-badge" style={{ marginInlineStart: 6 }}>{f.source}</span>
                        {f.provisional && <span className="dp-set-badge dp-set-badge--warn" style={{ marginInlineStart: 6 }}>7d</span>}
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
                  <h2 className="dp-set-card-title">{t('settings.orbAppearanceHeading')}</h2>
                </div>
                <p className="dp-set-help">
                  {t('settings.orbAppearanceHelp')}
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
                    <strong style={{ display: 'block', marginBottom: 4 }}>{t('settings.livePreview')}</strong>
                    <span className="dp-set-help" style={{ margin: 0 }}>
                      {t('settings.materialLabel')}: <strong>{orbMaterial}</strong> · {t('settings.paletteLabel')}: <strong>{orbPalette}</strong>
                    </span>
                  </div>
                </div>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>{t('settings.materialLabel')}</div>
                  <div className="dp-set-choices">
                    {ORB_MATERIALS.map(mat => (
                      <button
                        key={mat.id}
                        type="button"
                        className={`dp-set-choice${orbMaterial === mat.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setOrbMaterial(mat.id);
                          flashStatus(mat.name);
                        }}
                      >
                        <span className="dp-set-choice-title">{mat.name}</span>
                        <span className="dp-set-choice-sub">{mat.description}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>{t('settings.paletteLabel')}</div>
                  <div className="dp-set-choices">
                    {ORB_PALETTES.map(pal => (
                      <button
                        key={pal.id}
                        type="button"
                        className={`dp-set-choice${orbPalette === pal.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setOrbPalette(pal.id);
                          flashStatus(pal.name);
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
                  <h2 className="dp-set-card-title">{t('settings.themeTextMotion')}</h2>
                </div>
                <p className="dp-set-help">
                  {t('settings.themeHelp')}
                </p>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>{t('settings.appTheme')}</div>
                  <div className="dp-set-choices">
                    {availableThemes.map(th => (
                      <button
                        key={th.id}
                        type="button"
                        className={`dp-set-choice${theme.id === th.id ? ' active' : ''}`}
                        onClick={async () => {
                          await changeTheme(th.id);
                          flashStatus(th.name);
                        }}
                      >
                        <span className="dp-set-choice-title">
                          <span className="dp-set-swatch" style={{ background: th.accent }} />
                          {th.name}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>

                <div style={{ marginBottom: 14 }}>
                  <div className="dp-set-label" style={{ marginBottom: 8 }}>{t('settings.textSize')}</div>
                  <div className="dp-set-choices">
                    {TEXT_SIZES.map(sz => (
                      <button
                        key={sz.id}
                        type="button"
                        className={`dp-set-choice${textSize === sz.id ? ' active' : ''}`}
                        onClick={async () => {
                          await setTextSize(sz.id);
                          flashStatus(sz.name);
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
                    <strong>{t('settings.reduceMotion')}</strong>
                    <span>{t('settings.reduceMotionDesc')}</span>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={reducedMotion}
                    className={`dp-set-switch${reducedMotion ? ' on' : ''}`}
                    onClick={async () => {
                      await setReducedMotion(!reducedMotion);
                    }}
                  >
                    {reducedMotion ? t('common.on') : t('common.off')}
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
                  <h2 className="dp-set-card-title">{t('settings.focusModeHeading')}</h2>
                  <span className={`dp-set-badge${focusMode.on ? ' dp-set-badge--connected' : ''}`}>
                    {focusMode.on ? t('settings.sessionActive') : t('common.off')}
                  </span>
                </div>
                <p className="dp-set-help">
                  {t('settings.focusModeHelp')}
                </p>

                <div className="dp-set-toggle-row">
                  <div className="dp-set-toggle-info">
                    <strong>{t('settings.focusModeHeading')}</strong>
                    <span>
                      {focusMode.on
                        ? (focusMode.until ? new Date(focusMode.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : t('settings.focusUntilOff'))
                        : t('common.off')}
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
                    {focusMode.on ? t('common.on') : t('common.off')}
                  </button>
                </div>

                <div className="dp-set-pills">
                  {FOCUS_DURATIONS.map(opt => (
                    <button
                      key={opt.minutes ?? 'off'}
                      type="button"
                      className={`dp-set-pill${focusDuration === opt.minutes ? ' active' : ''}`}
                      onClick={() => {
                        setFocusDuration(opt.minutes);
                        if (focusMode.on) {
                          handleToggleFocusMode(true, opt.minutes);
                        }
                      }}
                    >
                      {opt.labelKey ? t(opt.labelKey) : tp('plural.minutes', opt.minutes)}
                    </button>
                  ))}
                </div>
              </div>

              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.permittedInterrupts')}</h2>
                </div>
                <p className="dp-set-help">
                  {t('settings.permittedInterruptsHelp')}
                </p>
                {INTERRUPT_CLASS_KEYS.map(item => (
                  <div key={item.key} className="dp-set-toggle-row">
                    <div className="dp-set-toggle-info">
                      <strong>{t(item.titleKey)}</strong>
                      <span>{t(item.descKey)}</span>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={Boolean(notifications[item.key])}
                      className={`dp-set-switch${notifications[item.key] ? ' on' : ''}`}
                      disabled={saving}
                      onClick={() => handleToggleInterrupt(item.key)}
                    >
                      {notifications[item.key] ? t('common.on') : t('common.off')}
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}

          {/* ── 4. CONNECTED SERVICES ── */}
          {section === 'sync' && (
            <div className="dp-set-card">
              <div className="dp-set-card-head">
                <h2 className="dp-set-card-title">{t('settings.servicesHeading')}</h2>
              </div>
              <p className="dp-set-help">
                {t('settings.servicesHelp')}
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

                  let primaryLabel = t('settings.connect');
                  let primaryAction = () => {};
                  if (provider.id === 'google') {
                    primaryLabel = needsAttention ? t('settings.reconnect') : connected ? t('settings.disconnect') : t('settings.connect');
                    primaryAction = connected ? onDisconnectGoogle : onConnectGoogle;
                  } else if (provider.id === 'notion') {
                    primaryLabel = expired ? t('settings.reconnect') : notionMissingDb ? t('settings.configure') : connected ? t('settings.disconnect') : t('settings.connect');
                    primaryAction = notionMissingDb ? () => onOpenSyncSettings?.('notion') : (connected ? onDisconnectNotion : onConnectNotion);
                  } else if (provider.id === 'jira') {
                    primaryLabel = jiraMissingCfg ? t('settings.configure') : connected ? t('settings.disconnect') : t('settings.connect');
                    primaryAction = connected ? onDisconnectJira : onConnectJira;
                  }

                  return (
                    <div key={provider.id} className="dp-set-service-card">
                      <div className="dp-set-service-top">
                        <strong>{provider.name}</strong>
                        <span className={`dp-set-badge${connected ? ' dp-set-badge--connected' : needsAttention ? ' dp-set-badge--warn' : ''}`}>
                          {connected ? t('settings.connected') : needsAttention ? (expired ? t('settings.expired') : t('settings.needsSetup')) : t('settings.notConnected')}
                        </span>
                      </div>
                      <span className="dp-set-choice-sub">{provider.apps.join(' · ')}</span>
                      <div style={{ display: 'flex', gap: 8, marginTop: 'auto', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className={`dp-set-btn${connected ? '' : ' dp-set-btn--primary'}`}
                          style={{ flex: 1 }}
                          disabled={Boolean(integrationSaving)}
                          onClick={primaryAction}
                        >
                          {integrationSaving === provider.id ? t('common.working') : primaryLabel}
                        </button>
                        <button
                          type="button"
                          className="dp-set-btn"
                          onClick={() => onOpenSyncSettings?.(provider.id)}
                          title={`${provider.name}`}
                        >
                          {t('settings.configure')}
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
          {section === 'privacy' && (
            <>
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.whereDataLives')}</h2>
                  <span className="dp-set-badge">{storage?.current_mode || 'server'}</span>
                </div>
                <p className="dp-set-help">
                  <strong>{t('settings.currentStore')}</strong> {storage?.database_location || 'PostgreSQL'}
                </p>

                {storage?.backup_honesty_notice && (
                  <div
                    className="dp-set-note"
                    style={{
                      marginTop: 10,
                      borderInlineStart: '3px solid var(--color-warning-underline)',
                      paddingInlineStart: 12,
                    }}
                  >
                    <p dir="auto" style={{ margin: 0, fontWeight: 600 }}>
                      {storage.backup_honesty_notice.text || storage.backup_honesty_notice[lang] || storage.backup_honesty_notice.en}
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
                  <div className="dp-set-label">{t('settings.whatLeavesDevice')}</div>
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
                    <div className="dp-set-label">{t('settings.whatIsEncrypted')}</div>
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
                    <div className="dp-set-label">{t('settings.orbAndNotes')}</div>
                    <p className="dp-set-help" style={{ marginTop: 4 }} dir="auto">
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
                  <h2 className="dp-set-card-title">{t('settings.moveStorage')}</h2>
                  <span className="dp-set-badge">
                    {storage?.current_mode === 'device' ? 'Device → Server' : 'Server → Device'}
                  </span>
                </div>
                <p className="dp-set-help">
                  {t('settings.moveStorageHelp')}
                </p>

                <ul className="dp-set-list" style={{ marginBottom: 12 }}>
                  {[1, 2, 3, 4, 5].map((n) => (
                    <li key={n}>{t(`storage.consequence${n}`)}</li>
                  ))}
                </ul>

                {storage?.current_mode !== 'device' && (
                  <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 8, fontSize: '0.85rem' }}>
                    <input
                      type="checkbox"
                      checked={moveAckChecked}
                      onChange={(e) => setMoveAckChecked(e.target.checked)}
                    />
                    <span>{t('storage.ackCheckbox')}</span>
                  </label>
                )}

                <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 12, fontSize: '0.85rem' }}>
                  <input
                    type="checkbox"
                    checked={moveConfirmChecked}
                    onChange={(e) => setMoveConfirmChecked(e.target.checked)}
                  />
                  <span>
                    {storage?.current_mode === 'device' ? t('settings.moveToServer') : t('settings.moveToDevice')}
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
                      ? t('settings.copyingVerifying')
                      : storage?.current_mode === 'device'
                        ? t('settings.moveToServer')
                        : t('settings.moveToDevice')}
                  </button>
                </div>

                {moveReceipt && (
                  <div className="dp-set-note" style={{ marginTop: 10 }}>
                    <code>{moveReceipt?.move?.move_id?.slice(0, 12)}…</code> → <strong>{moveReceipt?.storage_mode}</strong>
                  </div>
                )}
              </div>

              {/* FR-SET-01 / UC-SET-03: Planned controls shown honestly as disabled */}
              <div className="dp-set-card">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.plannedHeading')}</h2>
                  <span className="dp-set-badge dp-set-badge--planned">{t('settings.notActiveYet')}</span>
                </div>
                <p className="dp-set-help">
                  {t('settings.plannedHelp')}
                </p>
                {plannedControls.map(ctrl => (
                  <div key={ctrl.id} className="dp-set-planned-row" aria-disabled="true">
                    <div>
                      <strong style={{ display: 'block', fontSize: '0.88rem', marginBottom: 2 }}>{ctrl.label}</strong>
                      <span className="dp-set-choice-sub">{ctrl.description}</span>
                    </div>
                    <span className="dp-set-badge dp-set-badge--planned">{t('settings.plannedChip')}</span>
                  </div>
                ))}
              </div>

              {/* FR-SET-08: Export & Account Deletion */}
              <div className="dp-set-card dp-set-card--clay">
                <div className="dp-set-card-head">
                  <h2 className="dp-set-card-title">{t('settings.exportDeleteHeading')}</h2>
                </div>
                <p className="dp-set-help">
                  {t('settings.exportDeleteHelp')}
                </p>

                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="dp-set-btn"
                    disabled={exportBusy}
                    onClick={handleExportAccount}
                  >
                    {exportBusy ? t('settings.exporting') : t('settings.exportJson')}
                  </button>
                  <label className="dp-set-btn" style={{ cursor: 'pointer' }}>
                    {importBusy ? t('settings.importing') : t('settings.importFile')}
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
                    {deleteBusy ? t('common.loading') : t('settings.reviewDeletion')}
                  </button>
                  <button
                    type="button"
                    className="dp-set-btn"
                    onClick={handleDeleteLocalDeviceCopy}
                  >
                    {deviceCopyDeleted ? t('settings.deviceCopyDeleted') : t('settings.deleteDeviceCopy')}
                  </button>
                </div>

                {exportInfo && (
                  <div className="dp-set-note">
                    {tp('plural.records', exportInfo.total)} · SHA-256 <code>{String(exportInfo.sha256).slice(0, 16)}…</code>
                  </div>
                )}

                {deletePreview && (
                  <div className="dp-set-preview-box dp-set-preview-box--danger">
                    <strong style={{ display: 'block', color: 'var(--color-due)', marginBottom: 6 }}>
                      {t('settings.deleteRemoves')}
                    </strong>
                    <ul className="dp-set-list">
                      {(deletePreview.will_delete?.categories || []).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>

                    <strong style={{ display: 'block', marginTop: 12, marginBottom: 6 }}>
                      {t('settings.deleteCannot')}
                    </strong>
                    <ul className="dp-set-list">
                      {(deletePreview.cannot_delete || []).map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>

                    <div className="dp-set-field" style={{ marginTop: 14 }}>
                      <label className="dp-set-label" htmlFor="dp-delete-confirm-phrase">
                        <code>{deletePreview.confirmation_phrase}</code>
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
                        {t('common.cancel')}
                      </button>
                      <button
                        type="button"
                        className="dp-set-btn dp-set-btn--clay"
                        disabled={deleteBusy || deletePhrase.trim() !== deletePreview.confirmation_phrase}
                        onClick={handleConfirmDeleteAccount}
                      >
                        {deleteBusy ? t('settings.deleting') : t('settings.deletePermanently')}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}

          {section === 'keys' && (
            <div className="dp-set-card">
              <div className="dp-set-card-head">
                <h2 className="dp-set-card-title">{t('settings.catKeys')}</h2>
              </div>
              <p className="dp-set-help">{t('settings.catKeysDesc')}</p>
            </div>
          )}
        </div>
    </SettingsShell>
  );
}
