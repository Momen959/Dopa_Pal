import React, { useState, useEffect, useCallback } from 'react';
import './Auth.css';
import api, { getAuthToken, clearAuthToken } from '../../services/api';
import { useTheme } from '../../contexts/ThemeContext';
import { detectSystemLanguage } from '../../contexts/LanguageContext';
import DopaPalOrb from '../Orb/DopaPalOrb';
import StorageChoiceScreen from '../Storage/StorageChoiceScreen';
import OnboardingFlow from '../Onboarding/OnboardingFlow';

/**
 * Flow 7a — Warm-paper Email + Password Authentication Gate
 * (SRS v1.4 FR-ACC-01, 02, 04, 10, 14; locked owner decision TBD-07).
 *
 * Email + Argon2id password is the base credential. Google attaches later as an
 * optional linked service inside Settings and is never the only way in.
 * Storage-mode choice and voice onboarding remain deferred to Flow 7b.
 */
export default function AuthGate({ children }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [checking, setChecking] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [accountInfo, setAccountInfo] = useState(null);
  const [secondDeviceNoticeAck, setSecondDeviceNoticeAck] = useState(false);
  const [mode, setMode] = useState('login'); // 'login' | 'register' | 'claim'
  const [migrationInfo, setMigrationInfo] = useState(null);

  const [email, setEmail] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [claimToken, setClaimToken] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const verifySession = useCallback(async () => {
    const token = getAuthToken();
    if (!token) {
      setAuthenticated(false);
      try {
        const status = await api.authMigrationStatus();
        setMigrationInfo(status);
        if (status?.has_unclaimed_migrated_account) {
          setMode('claim');
        }
      } catch {
        setMigrationInfo(null);
      } finally {
        setChecking(false);
      }
      return;
    }

    try {
      const me = await api.authMe();
      setAccountInfo(me?.account || null);
      setAuthenticated(true);
    } catch {
      clearAuthToken();
      setAccountInfo(null);
      setAuthenticated(false);
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    verifySession();

    const handleExpired = () => {
      setAuthenticated(false);
      setError('Your session expired or was signed out. Please sign in again.');
    };
    const handleChanged = (evt) => {
      const isAuthed = !!evt?.detail?.authenticated;
      setAuthenticated(isAuthed);
      if (!isAuthed) {
        setChecking(false);
      }
    };
    const handleStorage = (evt) => {
      if (evt.key === 'dopapal_auth_token_v1') {
        verifySession();
      }
    };

    window.addEventListener('dopapal-auth-expired', handleExpired);
    window.addEventListener('dopapal-auth-changed', handleChanged);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener('dopapal-auth-expired', handleExpired);
      window.removeEventListener('dopapal-auth-changed', handleChanged);
      window.removeEventListener('storage', handleStorage);
    };
  }, [verifySession]);

  const handleSubmit = async (evt) => {
    evt.preventDefault();
    setError('');

    if (mode !== 'login' && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    if (mode !== 'login' && (password.length < 10 || !/[A-Za-z\u0600-\u06FF]/.test(password) || !/\d/.test(password))) {
      setError('Password must be at least 10 characters and include at least one letter and one number.');
      return;
    }

    setBusy(true);
    try {
      let authRes;
      if (mode === 'login') {
        authRes = await api.authLogin({ email: email.trim(), password });
      } else if (mode === 'register') {
        authRes = await api.authRegister({
          email: email.trim(),
          password,
          name: name.trim() || email.split('@')[0],
          detectedLocale: detectSystemLanguage(),
        });
      } else {
        authRes = await api.authClaimMigrated({
          email: email.trim(),
          password,
          newEmail: newEmail.trim() || null,
          name: name.trim() || null,
          claimToken: claimToken.trim() || null,
        });
      }
      setPassword('');
      setConfirmPassword('');
      setAccountInfo(authRes?.account || null);
      setSecondDeviceNoticeAck(false);
      setAuthenticated(true);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Could not sign in. Please check your details.');
    } finally {
      setBusy(false);
    }
  };

  if (checking) {
    return (
      <div className="dp-auth-shell">
        <div className="dp-auth-card" style={{ textAlign: 'center' }}>
          <DopaPalOrb
            state="thinking"
            material={orbMaterial}
            paletteId={orbPalette}
            size={76}
            reducedMotion={reducedMotion}
          />
          <p className="dp-auth-sub" style={{ marginTop: 14 }}>Checking your session…</p>
        </div>
      </div>
    );
  }

  if (authenticated) {
    // FR-ACC-05 / AC-ACC-03: ask storage choice with consequences before writing work on a new account
    if (accountInfo && accountInfo.storage_mode_chosen === false) {
      return (
        <StorageChoiceScreen
          account={accountInfo}
          onChosen={(overview) => {
            setAccountInfo((prev) => ({
              ...(prev || {}),
              storage_mode: overview?.storage_mode || 'server',
              storage_mode_chosen: true,
            }));
          }}
        />
      );
    }

    // FR-ACC-03 / FR-ONB-01..18: voice-first onboarding conversation (language asked first!)
    if (accountInfo && accountInfo.onboarding_completed === false) {
      return (
        <OnboardingFlow
          account={accountInfo}
          onComplete={({ language } = {}) => {
            setAccountInfo((prev) => ({
              ...(prev || {}),
              language: language || prev?.language,
              onboarding_completed: true,
            }));
          }}
        />
      );
    }

    // FR-ACC-12: when signing in to a local-mode account on a device without a local store, state it before entering
    if (
      accountInfo?.storage_mode === 'device' &&
      accountInfo?.second_device_local_notice &&
      !secondDeviceNoticeAck &&
      typeof window !== 'undefined' &&
      !window.electronAPI?.localStoreStatus
    ) {
      return (
        <div className="dp-auth-shell">
          <div className="dp-auth-card">
            <div className="dp-auth-hero">
              <h1 className="dp-auth-title">Your data is on another device</h1>
              <p className="dp-auth-sub">{accountInfo.second_device_local_notice}</p>
            </div>
            <button
              type="button"
              className="dp-auth-submit"
              style={{ width: '100%' }}
              onClick={() => setSecondDeviceNoticeAck(true)}
            >
              Continue (import export or manage storage in Settings)
            </button>
          </div>
        </div>
      );
    }

    return children;
  }

  return (
    <div className="dp-auth-shell">
      <div className="dp-auth-card">
        <div className="dp-auth-hero">
          <DopaPalOrb
            state="idle"
            material={orbMaterial}
            paletteId={orbPalette}
            size={74}
            reducedMotion={reducedMotion}
          />
          <h1 className="dp-auth-title">Welcome to DopaPal</h1>
          <p className="dp-auth-sub">
            Sign in with your email and password so your tasks, blocks, drafts, and energy history stay strictly yours.
          </p>
        </div>

        <div className="dp-auth-tabs" role="tablist">
          {migrationInfo?.has_unclaimed_migrated_account && (
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'claim'}
              className={`dp-auth-tab${mode === 'claim' ? ' active' : ''}`}
              onClick={() => { setMode('claim'); setError(''); }}
            >
              Finish setup
            </button>
          )}
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`dp-auth-tab${mode === 'login' ? ' active' : ''}`}
            onClick={() => { setMode('login'); setError(''); }}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            className={`dp-auth-tab${mode === 'register' ? ' active' : ''}`}
            onClick={() => { setMode('register'); setError(''); }}
          >
            Create account
          </button>
        </div>

        {mode === 'claim' && migrationInfo?.has_unclaimed_migrated_account && (
          <div className="dp-auth-banner">
            Your existing tasks, sub-blocks, and drafts were preserved. Enter your migrated account email and choose a password once to lock and claim it.
          </div>
        )}

        <form className="dp-auth-form" onSubmit={handleSubmit}>
          {(mode === 'register' || mode === 'claim') && (
            <label className="dp-auth-field">
              <span className="dp-auth-label">Display name</span>
              <input
                className="dp-auth-input"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your name"
                required={mode === 'register'}
              />
            </label>
          )}

          <label className="dp-auth-field">
            <span className="dp-auth-label">
              {mode === 'claim' ? 'Existing migrated account email' : 'Email'}
            </span>
            <input
              className="dp-auth-input"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              required
              autoComplete="email"
            />
          </label>

          {mode === 'claim' && (
            <label className="dp-auth-field">
              <span className="dp-auth-label">New email (optional)</span>
              <input
                className="dp-auth-input"
                type="email"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="Keep existing or switch to your email"
              />
            </label>
          )}

          {mode === 'claim' && (
            <label className="dp-auth-field">
              <span className="dp-auth-label">One-time startup claim token (if not on localhost)</span>
              <input
                className="dp-auth-input"
                type="text"
                value={claimToken}
                onChange={(e) => setClaimToken(e.target.value)}
                placeholder="Optional on localhost; required from remote hosts"
              />
            </label>
          )}

          <label className="dp-auth-field">
            <span className="dp-auth-label">Password</span>
            <input
              className="dp-auth-input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === 'login' ? 'Your password' : 'At least 10 characters (letter + number)'}
              required
              minLength={mode === 'login' ? 1 : 10}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            />
          </label>

          {(mode === 'register' || mode === 'claim') && (
            <label className="dp-auth-field">
              <span className="dp-auth-label">Confirm password</span>
              <input
                className="dp-auth-input"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Re-enter password"
                required
                minLength={10}
                autoComplete="new-password"
              />
            </label>
          )}

          {error && <div className="dp-auth-error" role="alert">{error}</div>}

          <button type="submit" className="dp-auth-submit" disabled={busy}>
            {busy
              ? 'Please wait…'
              : mode === 'login'
                ? 'Sign in'
                : mode === 'register'
                  ? 'Create account'
                  : 'Set password & continue'}
          </button>
        </form>

        <div className="dp-auth-note">
          Email and password are always your base sign-in. Google, Notion, and Jira link optionally inside Settings after sign-in.
        </div>
      </div>
    </div>
  );
}
