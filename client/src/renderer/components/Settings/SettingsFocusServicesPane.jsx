import React from 'react';
import SettingsShell from './SettingsShell';

const FOCUS_DURATION_OPTIONS = [
  { id: 'until-off', minutes: null, labelKey: 'settings.focusUntilOff' },
  { id: '25m', minutes: 25, labelKey: 'settings.dur25m' },
  { id: '60m', minutes: 60, labelKey: 'settings.dur1h' },
];

const INTERRUPT_ROWS = [
  { key: 'checkup', titleKey: 'settings.int.checkup', descKey: 'settings.intCheckupShort' },
  { key: 'closeout', titleKey: 'settings.int.closeout', descKey: 'settings.intCloseoutShort' },
  { key: 'hard_deadline', titleKey: 'settings.int.hardDeadline', descKey: 'settings.intHardShort' },
];

/**
 * 110-settings-focus-{b,on-b,saving-b}
 * Focus mode toggle + duration pills + saving state + 3 permitted interrupt switches.
 */
export function SettingsFocusSurface({
  screenId,
  focusOn = false,
  focusDuration = null, // null | 25 | 60
  saving = false,
  interrupts = { checkup: true, closeout: true, hard_deadline: false },
  onToggleFocus,
  onSelectDuration,
  onToggleInterrupt,
  onSelectCategory,
  t,
  dir,
}) {
  const resolvedScreenId =
    screenId ||
    (saving
      ? '110-settings-focus-saving'
      : focusOn
        ? '110-settings-focus-on'
        : '110-settings-focus');

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="notifications"
      subOverride={t('settings.notificationsSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('settings.interruptsEyebrow')}</span>
        <p className="dp-set-pane-sub">{t('settings.interruptsSub')}</p>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.focusModeHeading')}</span>
        <div className="dp-set-hairline" />

        <div className={`dp-set-focus-box${focusOn ? ' is-on' : ''}`}>
          <div className="dp-set-focus-top">
            <div className="dp-set-focus-copy">
              <strong className="dp-set-row-strong">{t('settings.focusModeHeading')}</strong>
              <span className="dp-set-row-italic">
                {focusOn ? t('settings.focusOnDesc') : t('settings.focusOffDesc')}
              </span>
            </div>

            <button
              type="button"
              role="switch"
              aria-checked={focusOn}
              aria-label={t('settings.focusModeHeading')}
              data-set-action="toggle-focus-mode"
              className={`dp-set-capsule-switch${focusOn ? ' is-on' : ''}`}
              disabled={saving}
              onClick={() => onToggleFocus && onToggleFocus(!focusOn)}
            >
              <span className="dp-set-capsule-knob" />
            </button>
          </div>

          {focusOn ? (
            <div className="dp-set-focus-dur-row">
              {FOCUS_DURATION_OPTIONS.map((opt) => {
                const active = focusDuration === opt.minutes;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    data-set-focus-dur={opt.id}
                    aria-pressed={active}
                    className={`dp-set-dur-pill${active ? ' is-active' : ''}`}
                    disabled={saving}
                    onClick={() => onSelectDuration && onSelectDuration(opt.minutes)}
                  >
                    {t(opt.labelKey)}
                  </button>
                );
              })}

              {saving ? (
                <span className="dp-set-state-pill dp-set-state-pill--saving dp-set-focus-saving-pill" role="status">
                  {t('settings.statusSaving')}
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      <div className="dp-set-sec-group">
        <span className="dp-set-eyebrow">{t('settings.permittedInterrupts')}</span>
        <div className="dp-set-hairline" />

        <div className="dp-set-int-list">
          {INTERRUPT_ROWS.map((row) => {
            const on = Boolean(interrupts[row.key]);
            return (
              <div key={row.key} className="dp-set-int-row" data-set-int={row.key}>
                <div className="dp-set-focus-copy">
                  <strong className="dp-set-row-strong">{t(row.titleKey)}</strong>
                  <span className="dp-set-row-italic">{t(row.descKey)}</span>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={on}
                  aria-label={t(row.titleKey)}
                  data-set-action={`toggle-int-${row.key}`}
                  className={`dp-set-capsule-switch${on ? ' is-on' : ''}`}
                  disabled={saving}
                  onClick={() => onToggleInterrupt && onToggleInterrupt(row.key)}
                >
                  <span className="dp-set-capsule-knob" />
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 111-settings-services-{b,disconnect-b,message-b,working-b}
 * 2-column grid of service cards with status pills, Reconnect/Disconnect/Connect/Working actions,
 * and footer status count or action feedback banner.
 */
export function SettingsServicesSurface({
  screenId,
  services = [], // [{ id, name, status: 'connected'|'needs_setup'|'expired'|'not_connected'|'disconnected', line1, line2 }]
  workingServiceId = '',
  banner = null, // { kind: 'disconnect'|'message', title, body } | null
  onConnect,
  onReconnect,
  onDisconnect,
  onConfigure,
  onSelectCategory,
  t,
  dir,
}) {
  const connectedCount = services.filter((s) => s.status === 'connected').length;
  const resolvedScreenId =
    screenId ||
    (workingServiceId
      ? '111-settings-services-working'
      : banner?.kind === 'disconnect'
        ? '111-settings-services-disconnect'
        : banner?.kind === 'message'
          ? '111-settings-services-message'
          : '111-settings-services');

  const getStatusMeta = (status) => {
    if (status === 'connected') return { label: t('settings.connected'), cls: 'dp-set-svc-pill--connected' };
    if (status === 'needs_setup') return { label: t('settings.needsSetup'), cls: 'dp-set-svc-pill--warn' };
    if (status === 'expired') return { label: t('settings.expired'), cls: 'dp-set-svc-pill--warn' };
    if (status === 'disconnected') return { label: t('settings.disconnectedBadge'), cls: 'dp-set-svc-pill--neutral' };
    return { label: t('settings.notConnected'), cls: 'dp-set-svc-pill--neutral' };
  };

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="sync"
      subOverride={t('settings.syncSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('settings.servicesHeading')}</span>
        <p className="dp-set-pane-sub">{t('settings.syncServicesSub')}</p>
      </div>

      <div className="dp-set-svc-grid">
        {services.map((svc) => {
          const isWorking = workingServiceId === svc.id;
          const isConnectedOrExpired = svc.status === 'connected' || svc.status === 'expired';
          const badge = getStatusMeta(svc.status);

          return (
            <article key={svc.id} className="dp-set-svc-card" data-set-svc={svc.id} data-svc-status={svc.status}>
              <div className="dp-set-svc-top">
                <strong className="dp-set-svc-name" dir="auto">{svc.name}</strong>
                <span className={`dp-set-svc-pill ${badge.cls}`}>{badge.label}</span>
              </div>

              <div className="dp-set-svc-lines">
                {svc.line1 ? <span className="dp-set-svc-line" dir="auto">{svc.line1}</span> : null}
                {svc.line2 ? <span className="dp-set-svc-line" dir="auto">{svc.line2}</span> : null}
              </div>

              <div className="dp-set-svc-actions">
                {isWorking ? (
                  <button
                    type="button"
                    className="dp-set-svc-btn dp-set-svc-btn--working"
                    disabled
                  >
                    {t('common.working')}
                  </button>
                ) : isConnectedOrExpired ? (
                  <>
                    <button
                      type="button"
                      className="dp-set-svc-btn dp-set-svc-btn--outline"
                      data-set-action="svc-reconnect"
                      data-set-svc-id={svc.id}
                      onClick={() => onReconnect && onReconnect(svc.id)}
                    >
                      {t('settings.reconnect')}
                    </button>
                    <button
                      type="button"
                      className="dp-set-svc-btn dp-set-svc-btn--danger-outline"
                      data-set-action="svc-disconnect"
                      data-set-svc-id={svc.id}
                      onClick={() => onDisconnect && onDisconnect(svc.id)}
                    >
                      {t('settings.disconnect')}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="dp-set-svc-btn dp-set-svc-btn--primary"
                    data-set-action="svc-connect"
                    data-set-svc-id={svc.id}
                    onClick={() => onConnect && onConnect(svc.id)}
                  >
                    {t('settings.connect')}
                  </button>
                )}

                <button
                  type="button"
                  className="dp-set-svc-cfg-link"
                  data-set-action="svc-configure"
                  data-set-svc-id={svc.id}
                  onClick={() => onConfigure && onConfigure(svc.id)}
                >
                  {t('settings.configure')}
                </button>
              </div>
            </article>
          );
        })}
      </div>

      {banner ? (
        <div className="dp-set-svc-banner" role="status">
          <strong className="dp-set-svc-banner-title">{banner.title}</strong>
          {banner.body ? <span className="dp-set-svc-banner-body">{banner.body}</span> : null}
        </div>
      ) : (
        <p className="dp-set-pane-caption">
          {t('settings.servicesCountLine', { total: services.length, connected: connectedCount })}
        </p>
      )}
    </SettingsShell>
  );
}
