import React, { useState, useEffect, useCallback } from 'react';
import './Auth.css';
import api, { getAuthToken, clearAuthToken } from '../../services/api';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage, detectSystemLanguage } from '../../contexts/LanguageContext';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import StorageChoiceScreen from '../Storage/StorageChoiceScreen';
import OnboardingFlow from '../Onboarding/OnboardingFlow';

/**
 * Pure presentational surfaces for 1-first-run Batch 1 screens (01..05):
 *   - 01-session-check-b (SessionCheckSurface)
 *   - 02-sign-in-b / 03-create-account-b / 04-claim-b (AuthCardSurface)
 *   - 05-other-device-b (OtherDeviceSurface)
 */
export function SessionCheckSurface({ dir, t, orbMaterial, orbPalette, reducedMotion }) {
  return (
    <div className="dp-auth-shell" dir={dir} data-screen="01-session-check">
      <div className="dp-fr-wordmark">DopaPal</div>
      <div className="dp-fr-session-wrap">
        <DopaPalBubble
          state="thinking"
          material={orbMaterial}
          paletteId={orbPalette}
          size={76}
          reducedMotion={reducedMotion}
        />
        <div className="dp-fr-session-dots" aria-hidden="true">
          <span className="dp-fr-session-dot" />
          <span className="dp-fr-session-dot" />
          <span className="dp-fr-session-dot" />
        </div>
        <p className="dp-fr-session-line">{t('auth.checkingSession')}</p>
      </div>
    </div>
  );
}

export function OtherDeviceSurface({ dir, t, noticeText, onContinue }) {
  return (
    <div className="dp-auth-shell" dir={dir} data-screen="05-other-device">
      <div className="dp-fr-wordmark">DopaPal</div>
      <div className="dp-auth-stage">
        <div className="dp-auth-card dp-auth-card--other-device">
          <div className="dp-auth-hero">
            <h1 className="dp-auth-title">{t('auth.otherDeviceTitle')}</h1>
            <p className="dp-auth-sub">{noticeText}</p>
            <p className="dp-auth-sub dp-auth-sub--spaced">{t('auth.otherDeviceSettingsHint')}</p>
          </div>
          <button
            type="button"
            className="dp-auth-soft-btn"
            onClick={onContinue}
          >
            {t('auth.otherDeviceContinueShort')}
          </button>
        </div>
      </div>
    </div>
  );
}

export function AuthCardSurface({
  dir,
  t,
  mode,
  setMode,
  hasClaimableAccount,
  orbMaterial,
  orbPalette,
  reducedMotion,
  name,
  setName,
  email,
  setEmail,
  newEmail,
  setNewEmail,
  claimToken,
  setClaimToken,
  password,
  setPassword,
  confirmPassword,
  setConfirmPassword,
  busy,
  error,
  setError,
  onSubmit,
}) {
  const screenId =
    mode === 'claim'
      ? '04-claim'
      : mode === 'register'
        ? '03-create-account'
        : '02-sign-in';

  const cardClass = mode === 'claim' ? 'dp-auth-card dp-auth-card--claim' : 'dp-auth-card';

  return (
    <div className="dp-auth-shell" dir={dir} data-screen={screenId}>
      <div className="dp-fr-wordmark">DopaPal</div>

      <div className="dp-auth-stage">
        <div className={cardClass}>
          {mode === 'claim' ? (
            <>
              <div className="dp-auth-hero" style={{ marginBottom: 0 }}>
                <h1 className="dp-auth-title">{t('auth.tabClaim')}</h1>
              </div>
              <div className="dp-auth-banner">{t('auth.claimBanner')}</div>
            </>
          ) : (
            <>
              <div className="dp-auth-hero">
                <div className="dp-auth-bubble-slot">
                  <DopaPalBubble
                    state="idle"
                    material={orbMaterial}
                    paletteId={orbPalette}
                    size={74}
                    reducedMotion={reducedMotion}
                  />
                </div>
                <h1 className="dp-auth-title">
                  {mode === 'register' ? t('auth.createAccountTitle') : t('auth.welcomeTitle')}
                </h1>
                <p className="dp-auth-sub">
                  {mode === 'register' ? t('auth.createAccountSub') : t('auth.welcomeSub')}
                </p>
              </div>

              <div className="dp-auth-tabs" role="tablist">
                {hasClaimableAccount && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'claim'}
                    className={`dp-auth-tab${mode === 'claim' ? ' active' : ''}`}
                    onClick={() => { setMode('claim'); setError?.(''); }}
                  >
                    {t('auth.tabClaim')}
                  </button>
                )}
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'login'}
                  className={`dp-auth-tab${mode === 'login' ? ' active' : ''}`}
                  onClick={() => { setMode('login'); setError?.(''); }}
                >
                  {t('auth.tabLogin')}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === 'register'}
                  className={`dp-auth-tab${mode === 'register' ? ' active' : ''}`}
                  onClick={() => { setMode('register'); setError?.(''); }}
                >
                  {t('auth.tabRegister')}
                </button>
              </div>
            </>
          )}

          <form className="dp-auth-form" onSubmit={onSubmit}>
            {mode === 'register' && (
              <label className="dp-auth-field">
                <span className="dp-auth-label">{t('settings.displayName')}</span>
                <input
                  className="dp-auth-input"
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={t('settings.namePlaceholder')}
                  required
                />
              </label>
            )}

            <label className="dp-auth-field">
              <span className={`dp-auth-label${mode === 'claim' ? ' dp-auth-label--caps' : ''}`}>
                {mode === 'claim' ? t('auth.existingEmail') : t('auth.email')}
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
                <span className="dp-auth-label dp-auth-label--caps">{t('auth.newEmail')}</span>
                <input
                  className="dp-auth-input"
                  type="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder={t('auth.newEmailPlaceholder')}
                />
              </label>
            )}

            {mode === 'claim' && (
              <label className="dp-auth-field">
                <span className="dp-auth-label dp-auth-label--caps">{t('auth.claimToken')}</span>
                <input
                  className="dp-auth-input"
                  type="text"
                  value={claimToken}
                  onChange={(e) => setClaimToken(e.target.value)}
                  placeholder={t('auth.claimTokenPlaceholder')}
                />
              </label>
            )}

            <label className="dp-auth-field">
              <span className={`dp-auth-label${mode === 'claim' ? ' dp-auth-label--caps' : ''}`}>
                {t('auth.password')}
              </span>
              <input
                className={`dp-auth-input${error ? ' is-error' : ''}`}
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={
                  mode === 'register'
                    ? t('auth.passwordRulePlaceholder')
                    : '••••••••'
                }
                required
                minLength={mode === 'login' ? 1 : 10}
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
            </label>

            {(mode === 'register' || mode === 'claim') && (
              <label className="dp-auth-field">
                <span className={`dp-auth-label${mode === 'claim' ? ' dp-auth-label--caps' : ''}`}>
                  {t('auth.confirmPassword')}
                </span>
                <input
                  className={`dp-auth-input${error ? ' is-error' : ''}`}
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={
                    mode === 'register'
                      ? t('auth.confirmPlaceholder')
                      : '••••••••'
                  }
                  required
                  minLength={10}
                  autoComplete="new-password"
                />
              </label>
            )}

            {error && <div className="dp-auth-error" role="alert">{error}</div>}

            <button type="submit" className="dp-auth-submit" disabled={busy}>
              {busy
                ? t('auth.pleaseWait')
                : mode === 'login'
                  ? t('auth.tabLogin')
                  : mode === 'register'
                    ? t('auth.tabRegister')
                    : t('auth.setPasswordContinue')}
            </button>
          </form>
        </div>

        {mode === 'login' && (
          <div className="dp-auth-note">{t('auth.baseSigninNote')}</div>
        )}

        {mode === 'claim' && setMode && (
          <div className="dp-auth-switch-row">
            <button
              type="button"
              className="dp-auth-switch-link"
              onClick={() => { setMode('login'); setError?.(''); }}
            >
              {t('auth.tabLogin')}
            </button>
            <button
              type="button"
              className="dp-auth-switch-link"
              onClick={() => { setMode('register'); setError?.(''); }}
            >
              {t('auth.tabRegister')}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Flow 7a / Flow 8 Phase 3 (1-first-run 01..05) — Email + Password Authentication Gate
 * (SRS v1.4 FR-ACC-01, 02, 04, 10, 12, 14; locked owner decision TBD-07).
 *
 * Presentation only in Flow 8: keeps all existing auth, migration-claim, storage-choice,
 * onboarding, and second-device behaviors and API endpoints unchanged.
 */
export default function AuthGate({ children }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, dir } = useLanguage();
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
      setError(t('auth.errSessionExpired'));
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
  }, [verifySession, t]);

  const handleSubmit = async (evt) => {
    evt.preventDefault();
    setError('');

    if (mode !== 'login' && password !== confirmPassword) {
      setError(t('auth.errPasswordMismatch'));
      return;
    }
    if (mode !== 'login' && (password.length < 10 || !/[A-Za-z\u0600-\u06FF]/.test(password) || !/\d/.test(password))) {
      setError(t('auth.errPasswordPolicy'));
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
      setError(typeof detail === 'string' ? detail : t('auth.errInvalidDetails'));
    } finally {
      setBusy(false);
    }
  };

  if (checking) {
    return (
      <SessionCheckSurface
        dir={dir}
        t={t}
        orbMaterial={orbMaterial}
        orbPalette={orbPalette}
        reducedMotion={reducedMotion}
      />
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
        <OtherDeviceSurface
          dir={dir}
          t={t}
          noticeText={accountInfo.second_device_local_notice}
          onContinue={() => setSecondDeviceNoticeAck(true)}
        />
      );
    }

    return children;
  }

  return (
    <AuthCardSurface
      dir={dir}
      t={t}
      mode={mode}
      setMode={setMode}
      hasClaimableAccount={Boolean(migrationInfo?.has_unclaimed_migrated_account)}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      name={name}
      setName={setName}
      email={email}
      setEmail={setEmail}
      newEmail={newEmail}
      setNewEmail={setNewEmail}
      claimToken={claimToken}
      setClaimToken={setClaimToken}
      password={password}
      setPassword={setPassword}
      confirmPassword={confirmPassword}
      setConfirmPassword={setConfirmPassword}
      busy={busy}
      error={error}
      setError={setError}
      onSubmit={handleSubmit}
    />
  );
}
