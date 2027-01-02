import React from 'react';
import SettingsShell, { isolateLtr } from './SettingsShell';

/**
 * 107-settings-loading-b
 */
export function SettingsLoadingSurface({
  activeCategory = 'appearance',
  onSelectCategory,
  t,
  dir,
}) {
  return (
    <SettingsShell
      screenId="107-settings-loading"
      activeCategory={activeCategory}
      subOverride={t('settings.loadingSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('settings.loadingEyebrow')}</span>
        <p className="dp-set-pane-sub">{t('settings.catAppearanceDesc')}</p>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.loadingSection')}</span>
        <div className="dp-set-hairline" />
        <div className="dp-set-loading-box" role="status">
          <span className="dp-set-loading-text">{t('settings.loading')}</span>
        </div>
        <p className="dp-set-pane-caption">{t('settings.loadingCaption')}</p>
      </div>
    </SettingsShell>
  );
}

/**
 * 108-settings-account-{b,error-b,no-sessions-b,saved-b,saving-b}
 * Pure presentation surface for Account details and Sessions & Sign Out.
 */
export function SettingsAccountSurface({
  screenId,
  displayName = '',
  wakeTime = '07:30',
  saveState = 'idle', // 'idle' | 'saving' | 'saved' | 'error'
  saveErrorText = '',
  sessions = [], // [{ session_id, label, subtitle, active }]
  sessionBusy = false,
  onChangeDisplayName,
  onChangeWakeTime,
  onSaveAccount,
  onRevokeSession,
  onSignOutAll,
  onSwitchToProfile,
  onSelectCategory,
  t,
  dir,
}) {
  const isSaving = saveState === 'saving';
  const isSaved = saveState === 'saved';
  const isError = saveState === 'error';
  const hasSessions = Array.isArray(sessions) && sessions.length > 0;

  const resolvedScreenId =
    screenId ||
    (isSaving
      ? '108-settings-account-saving'
      : isSaved
        ? '108-settings-account-saved'
        : isError
          ? '108-settings-account-error'
          : !hasSessions
            ? '108-settings-account-no-sessions'
            : '108-settings-account');

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!isSaving && onSaveAccount) onSaveAccount();
  };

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
          <span className="dp-set-eyebrow">{t('settings.yourAccountEyebrow')}</span>
          <p className="dp-set-pane-sub">{t('settings.yourAccountSub')}</p>
        </div>
        {onSwitchToProfile ? (
          <button type="button" className="dp-set-sub-link" onClick={onSwitchToProfile}>
            {t('settings.subTabProfile')}
          </button>
        ) : null}
      </div>

      <form className="dp-set-sec-group" onSubmit={handleSubmit}>
        <span className="dp-set-eyebrow">{t('settings.nameWakeSection')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-account-fields">
          <label className="dp-set-field-col">
            <span className="dp-set-eyebrow">{t('settings.displayName')}</span>
            <input
              type="text"
              className="dp-set-soft-input"
              data-set-input="display-name"
              value={displayName}
              placeholder={t('settings.namePlaceholder')}
              onChange={(e) => onChangeDisplayName && onChangeDisplayName(e.target.value)}
            />
          </label>

          <label className="dp-set-field-col">
            <span className="dp-set-eyebrow">{t('settings.wakeTime')}</span>
            <input
              type="text"
              className="dp-set-soft-input dp-set-soft-input--ltr"
              data-set-input="wake-time"
              dir="ltr"
              value={wakeTime}
              onChange={(e) => onChangeWakeTime && onChangeWakeTime(e.target.value)}
            />
          </label>
        </div>

        <div className="dp-set-save-row">
          <button
            type="submit"
            className={`dp-set-cta-pill${isSaving ? ' is-saving' : ''}`}
            data-set-action="save-account"
            disabled={isSaving}
          >
            {t('settings.saveAccount')}
          </button>

          {isSaved ? (
            <span className="dp-set-state-pill dp-set-state-pill--saved" role="status">
              {t('settings.statusSaved')}
            </span>
          ) : null}

          {isSaving ? (
            <span className="dp-set-state-pill dp-set-state-pill--saving" role="status">
              {t('settings.statusSaving')}
            </span>
          ) : null}

          {isError ? (
            <span className="dp-set-state-pill dp-set-state-pill--error" role="alert">
              {t('settings.statusNotSaved')}
            </span>
          ) : null}
        </div>

        {isError ? (
          <p className="dp-set-inline-err" role="alert">
            {saveErrorText || t('settings.saveErrorMsg')}
          </p>
        ) : null}
      </form>

      <div className="dp-set-sec-group dp-set-sec-group--sessions">
        <span className="dp-set-eyebrow">{t('settings.sessionsHeading')}</span>
        <div className="dp-set-hairline" />

        {hasSessions ? (
          <div className="dp-set-session-list">
            {sessions.map((s) => (
              <div
                key={s.session_id}
                className="dp-set-session-row"
                data-set-session={s.session_id}
                data-active={s.active ? 'true' : 'false'}
              >
                <div className="dp-set-session-info">
                  <strong className="dp-set-session-label" dir="auto">
                    {s.label || 'desktop'}
                  </strong>
                  {s.subtitle ? (
                    <span className="dp-set-session-sub" dir="auto">
                      {s.subtitle}
                    </span>
                  ) : null}
                </div>

                <div className="dp-set-session-right">
                  <span
                    className={`dp-set-session-pill${
                      s.active ? ' dp-set-session-pill--active' : ' dp-set-session-pill--revoked'
                    }`}
                  >
                    {s.active ? t('settings.sessionActive') : t('settings.sessionRevoked')}
                  </span>

                  {s.active ? (
                    <button
                      type="button"
                      className="dp-set-revoke-link"
                      data-set-action="revoke-session"
                      data-set-session-id={s.session_id}
                      disabled={sessionBusy}
                      onClick={() => onRevokeSession && onRevokeSession(s.session_id)}
                    >
                      {t('settings.revoke')}
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="dp-set-session-empty" role="status">
            <strong className="dp-set-session-label">{t('settings.noOtherSessionsTitle')}</strong>
            <span className="dp-set-session-sub">{t('settings.noOtherSessionsSub')}</span>
          </div>
        )}

        <div className="dp-set-signout-row">
          <button
            type="button"
            className="dp-set-soft-pill-btn"
            data-set-action="sign-out-all"
            disabled={sessionBusy}
            onClick={onSignOutAll}
          >
            {t('settings.signOutAll')}
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}

export { isolateLtr };
