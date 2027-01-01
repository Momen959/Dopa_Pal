import React from 'react';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import OrbLedRingDial from './OrbLedRingDial';
import { OrbHardwareControlsCard } from './OrbSurfaces7a';

function CheckGlyph() {
  return (
    <svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true">
      <path
        d="M2.2 6.2L4.9 8.9L9.8 3.1"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function SelectChevron() {
  return (
    <svg className="dp-orb-select-chevron" width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
      <path
        d="M3.2 5.2L7 9L10.8 5.2"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function MicStatusGlyph({ muted = false }) {
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true">
      <rect
        x="9.5"
        y="3.5"
        width="7"
        height="11.5"
        rx="3.5"
        fill={muted ? 'var(--color-ink-muted)' : 'var(--color-bubble-rim)'}
      />
      <path
        d="M6.5 12.2C6.5 15.8 9.4 18.6 13 18.6C16.6 18.6 19.5 15.8 19.5 12.2"
        stroke={muted ? 'var(--color-ink-muted)' : 'var(--color-bubble-rim)'}
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        d="M13 18.6V22.2"
        stroke={muted ? 'var(--color-ink-muted)' : 'var(--color-bubble-rim)'}
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      {muted && (
        <path
          d="M5 4L21 22"
          stroke="var(--color-error-fg)"
          strokeWidth="2"
          strokeLinecap="round"
        />
      )}
    </svg>
  );
}

function OrbCheckboxRow({ checked, label, note, onChange, disabled = false }) {
  return (
    <div className="dp-orb-toggle-block">
      <label className="dp-orb-toggle-label">
        <input
          type="checkbox"
          className="dp-orb-toggle-native"
          checked={Boolean(checked)}
          disabled={disabled}
          onChange={(e) => onChange && onChange(e.target.checked)}
        />
        <span className={`dp-orb-toggle-box${checked ? ' is-checked' : ''}`} aria-hidden="true">
          {checked && <CheckGlyph />}
        </span>
        <span className="dp-orb-toggle-title">{label}</span>
      </label>
      <p className="dp-orb-note-italic">{note}</p>
    </div>
  );
}

function OrbBrightnessSlider({ value, onChange, disabled = false, t }) {
  const clamped = Math.max(10, Math.min(100, Number(value ?? 62)));
  const fillPct = ((clamped - 10) / 90) * 100;
  return (
    <div className="dp-orb-slider-wrap">
      <div className="dp-orb-slider-head">
        <span className="dp-orb-slider-label">{t('orb.maxBrightnessLabel')}</span>
        <span className="dp-orb-slider-val">{clamped}%</span>
      </div>
      <div className="dp-orb-slider-track-shell">
        <div className="dp-orb-slider-track-bg" aria-hidden="true">
          <div className="dp-orb-slider-track-fill" style={{ width: `${fillPct}%` }} />
        </div>
        <input
          type="range"
          min="10"
          max="100"
          className="dp-orb-slider-input"
          value={clamped}
          disabled={disabled}
          aria-label={t('orb.maxBrightnessLabel')}
          onChange={(e) => onChange && onChange(Number(e.target.value))}
        />
      </div>
    </div>
  );
}

/**
 * 75-orb-safety-pairing-b — Non-strobe LED safety & quiet hours beside
 * ESP32-S3 hardware node pairing and one-time device token display.
 */
export function OrbSafetyPairingSurface({
  brightness = 62,
  quietEnabled = true,
  quietStart = '22:00',
  quietEnd = '07:00',
  alertsMuted = false,
  onChangeBrightness,
  onChangeQuietEnabled,
  onChangeAlertsMuted,
  pairName = '',
  pairType = 'focus_orb',
  onChangePairName,
  onChangePairType,
  onGenerateToken,
  tokenValue = '',
  wsUrl = '',
  pairedSummary = '',
  t,
  dir,
}) {
  const handlePairSubmit = (e) => {
    e.preventDefault();
    if (onGenerateToken) onGenerateToken(e);
  };

  return (
    <div className="dp-orb-page" dir={dir} data-screen="75-orb-safety-pairing">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.safetyPageTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.safetyPageSub')}</p>
      </header>

      <div className="dp-orb-two-col">
        {/* Left card: Non-Strobe Safety & Quiet Hours */}
        <section className="dp-orb-panel-card" aria-label={t('orb.safetyCardEyebrow')}>
          <div className="dp-orb-eyebrow">{t('orb.safetyCardEyebrow')}</div>

          <OrbBrightnessSlider
            value={brightness}
            onChange={onChangeBrightness}
            t={t}
          />
          <p className="dp-orb-note-italic">{t('orb.noStrobeNote')}</p>

          <div className="dp-orb-divider" />
          <OrbCheckboxRow
            checked={quietEnabled}
            label={t('orb.quietHours', { start: quietStart, end: quietEnd })}
            note={t('orb.quietHoursNote')}
            onChange={onChangeQuietEnabled}
          />

          <div className="dp-orb-divider" />
          <OrbCheckboxRow
            checked={alertsMuted}
            label={t('orb.silenceAllAlerts')}
            note={t('orb.silenceNote')}
            onChange={onChangeAlertsMuted}
          />

          <div className="dp-orb-divider" />
          <div className="dp-orb-eyebrow">{t('orb.ringAtPct', { pct: brightness })}</div>
          <div className="dp-orb-preview-row">
            <OrbLedRingDial
              size={96}
              progress={Math.max(0.1, Math.min(1, brightness / 100))}
              ringTone="preview"
              compact
            />
            <div className="dp-orb-preview-copy">
              <p className="dp-orb-empty-strong">{t('orb.brightestTitle')}</p>
              <p className="dp-orb-note-italic">{t('orb.quietHoursNote')}</p>
              <p className="dp-orb-note-italic">{t('orb.brightestNote2')}</p>
            </div>
          </div>
        </section>

        {/* Right card: Pair a Hardware Node */}
        <section className="dp-orb-panel-card" aria-label={t('orb.pairCardEyebrow')}>
          <div className="dp-orb-eyebrow">{t('orb.pairCardEyebrow')}</div>

          <form className="dp-orb-lh-stack-form" onSubmit={handlePairSubmit}>
            <label className="dp-orb-field">
              <span className="dp-orb-eyebrow">{t('orb.fieldDeviceName')}</span>
              <input
                type="text"
                className="dp-orb-input"
                value={pairName}
                placeholder={t('orb.deviceNamePlaceholder')}
                onChange={(e) => onChangePairName && onChangePairName(e.target.value)}
              />
            </label>

            <div className="dp-orb-select-wrap">
              <select
                className="dp-orb-select"
                value={pairType}
                aria-label={t('orb.typeFocusOrb')}
                onChange={(e) => onChangePairType && onChangePairType(e.target.value)}
              >
                <option value="focus_orb">{t('orb.typeFocusOrb')}</option>
                <option value="door_node">{t('orb.typeDoorNode')}</option>
              </select>
              <SelectChevron />
            </div>

            <button type="submit" className="dp-orb-btn-primary dp-orb-btn-primary--self">
              {t('orb.generateToken')}
            </button>
          </form>

          {tokenValue && (
            <div className="dp-orb-token-card">
              <div className="dp-orb-token-item">
                <span className="dp-orb-eyebrow">{t('orb.tokenShownOnceEyebrow')}</span>
                <span className="dp-orb-token-value" dir="ltr">{tokenValue}</span>
              </div>
              {wsUrl && (
                <div className="dp-orb-token-item">
                  <span className="dp-orb-eyebrow">{t('orb.wsUrlEyebrow')}</span>
                  <span className="dp-orb-token-value" dir="ltr">{wsUrl}</span>
                </div>
              )}
            </div>
          )}

          <div className="dp-orb-divider" />
          <p className="dp-orb-note-italic" dir="auto">
            {pairedSummary || `${t('orb.pairedDevices')} ${t('common.none')}`}
          </p>
          <p className="dp-orb-note-italic">{t('orb.tokenWarnOnce')}</p>
        </section>
      </div>
    </div>
  );
}

/**
 * 75-orb-safety-pairing-states-b — Empty pairing card (before any node exists)
 * beside the safety card while a change is saving.
 */
export function OrbSafetyPairingStatesSurface({
  brightness = 62,
  quietStart = '22:00',
  quietEnd = '07:00',
  pairName = '',
  pairType = 'focus_orb',
  onChangePairName,
  onChangePairType,
  onGenerateToken,
  t,
  dir,
}) {
  const handlePairSubmit = (e) => {
    e.preventDefault();
    if (onGenerateToken) onGenerateToken(e);
  };

  return (
    <div className="dp-orb-page" dir={dir} data-screen="75-orb-safety-pairing-states">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.safetyPageTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.safetyStatesSub')}</p>
      </header>

      <div className="dp-orb-two-col dp-orb-two-col--top">
        {/* Left card: Empty Pairing */}
        <section className="dp-orb-panel-card" aria-label={t('orb.pairCardEyebrow')}>
          <div className="dp-orb-eyebrow">{t('orb.pairCardEyebrow')}</div>

          <form className="dp-orb-lh-stack-form" onSubmit={handlePairSubmit}>
            <label className="dp-orb-field">
              <span className="dp-orb-eyebrow">{t('orb.fieldDeviceName')}</span>
              <input
                type="text"
                className="dp-orb-input"
                value={pairName}
                onChange={(e) => onChangePairName && onChangePairName(e.target.value)}
              />
            </label>

            <div className="dp-orb-select-wrap">
              <select
                className="dp-orb-select"
                value={pairType}
                aria-label={t('orb.typeFocusOrb')}
                onChange={(e) => onChangePairType && onChangePairType(e.target.value)}
              >
                <option value="focus_orb">{t('orb.typeFocusOrb')}</option>
                <option value="door_node">{t('orb.typeDoorNode')}</option>
              </select>
              <SelectChevron />
            </div>

            <button type="submit" className="dp-orb-btn-primary dp-orb-btn-primary--self">
              {t('orb.generateToken')}
            </button>
          </form>

          <div className="dp-orb-divider" />
          <p className="dp-orb-empty-strong">{t('orb.noDevicesPaired')}</p>
          <p className="dp-orb-note-italic">{t('orb.noDevicesHint')}</p>
        </section>

        {/* Right card: Saving Safety */}
        <section className="dp-orb-panel-card" aria-label={t('orb.safetyCardEyebrow')}>
          <div className="dp-orb-card-head-plain">
            <span className="dp-orb-eyebrow">{t('orb.safetyCardEyebrow')}</span>
            <span className="dp-orb-saving-pill">{t('orb.savingBadge')}</span>
          </div>

          <OrbBrightnessSlider value={brightness} disabled t={t} />

          <div className="dp-orb-divider" />
          <OrbCheckboxRow
            checked={false}
            disabled
            label={t('orb.quietHours', { start: quietStart, end: quietEnd })}
            note={t('orb.quietHoursNote')}
          />

          <div className="dp-orb-divider" />
          <OrbCheckboxRow
            checked={false}
            disabled
            label={t('orb.silenceAllAlerts')}
            note={t('orb.silenceNote')}
          />

          <div className="dp-orb-divider" />
          <p className="dp-orb-note-italic">{t('orb.savingSafetyNote')}</p>
        </section>
      </div>
    </div>
  );
}

/**
 * 76-orb-local-mode-b — Focus Orb panel when the server cannot be reached
 * (shows last reported state, stale timestamp, and offline notice).
 */
export function OrbLocalModeSurface({
  noticeHeadline = '',
  noticeSub = '',
  timer = '04:12',
  stepTitle = 'Step 3/5: Write the intro',
  lastSeenLabel = 'last seen 21:14',
  progress = 0.62,
  onPressButton,
  onRunVoiceCommand,
  t,
  dir,
}) {
  return (
    <div className="dp-orb-page" dir={dir} data-screen="76-orb-local-mode">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.localKicker')}</span>
        <h1 className="dp-orb-title">{t('orb.localTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.localSub')}</p>
      </header>

      <div className="dp-orb-banner-blush dp-orb-banner-blush--local" role="status">
        <span className="dp-orb-pill-clay">{t('orb.localBadge')}</span>
        <div className="dp-orb-banner-stack">
          <div className="dp-orb-banner-text" dir="auto">
            {noticeHeadline || t('orb.localBannerHeadline')}
          </div>
          <div className="dp-orb-note-italic" dir="auto">
            {noticeSub || t('orb.localBannerSub')}
          </div>
        </div>
      </div>

      <div className="dp-orb-two-col">
        <section className="dp-orb-panel-card dp-orb-panel-card--dial" aria-label={t('orb.localTitle')}>
          <div className="dp-orb-dial-center">
            <OrbLedRingDial
              size={220}
              progress={progress}
              ringTone="plum"
              tag={t('orb.tagPaused')}
              tagTone="sand"
              timer={timer}
              stepTitle={stepTitle}
              meta={lastSeenLabel}
            />
          </div>
          <p className="dp-orb-note-italic">{t('orb.localNothingLost')}</p>
        </section>

        <OrbHardwareControlsCard
          onPressButton={onPressButton}
          onRunVoiceCommand={onRunVoiceCommand}
          t={t}
        />
      </div>
    </div>
  );
}

/**
 * 77-orb-display-b (at rest, mic LIVE) & 77-orb-display-play-b (play ring, timer, mic MUTED).
 * Rail-free 2x presentation of the 240x240 device screen with the unified Phase 2 <DopaPalBubble />.
 */
export function OrbDisplaySurface({
  playMode = false,
  micMuted = false,
  progress = 0.68,
  timerText = '12:40',
  orbMaterial = 'jelly',
  orbPalette = 'plum',
  reducedMotion = false,
  t,
  dir,
}) {
  const screenId = playMode ? '77-orb-display-play' : '77-orb-display';
  const totalDots = 60;
  const litDots = Math.round(Math.max(0, Math.min(1, progress)) * totalDots);
  const ringR = 112;
  const cx = 132;
  const cy = 132;

  const dots = [];
  for (let i = 0; i < totalDots; i++) {
    const angle = (-Math.PI / 2) + (i / totalDots) * Math.PI * 2;
    dots.push({
      i,
      x: cx + Math.cos(angle) * ringR,
      y: cy + Math.sin(angle) * ringR,
      lit: i < litDots,
    });
  }

  return (
    <div className="dp-orb-display-stage" dir={dir} data-screen={screenId}>
      <div className="dp-orb-display-bezel">
        <div className="dp-orb-display-hairline" aria-hidden="true" />

        <div className={`dp-orb-display-mic${micMuted ? ' is-muted' : ''}`}>
          <MicStatusGlyph muted={micMuted} />
          <span className="dp-orb-display-mic-label">
            {micMuted ? t('orb.micMuted') : t('orb.micLive')}
          </span>
        </div>

        <div className="dp-orb-display-center">
          {playMode ? (
            <div className="dp-orb-display-play-wrap">
              <svg
                className="dp-orb-display-ring-svg"
                viewBox="0 0 264 264"
                width="264"
                height="264"
                aria-hidden="true"
              >
                <circle
                  cx={cx}
                  cy={cy}
                  r={ringR}
                  fill="none"
                  stroke="var(--color-balance-well)"
                  strokeWidth="8"
                />
                {dots.map((d) =>
                  d.lit ? (
                    <circle
                      key={d.i}
                      cx={d.x.toFixed(2)}
                      cy={d.y.toFixed(2)}
                      r="4.5"
                      fill="var(--color-bubble-rim)"
                    />
                  ) : null
                )}
              </svg>
              <div className="dp-orb-display-play-bubble">
                <DopaPalBubble
                  state="working"
                  size={124}
                  material={orbMaterial}
                  paletteId={orbPalette}
                  reducedMotion={reducedMotion}
                />
              </div>
            </div>
          ) : (
            <DopaPalBubble
              state="idle"
              size={188}
              material={orbMaterial}
              paletteId={orbPalette}
              reducedMotion={reducedMotion}
            />
          )}
        </div>

        {playMode && (
          <div className="dp-orb-display-timer">{timerText}</div>
        )}
      </div>
    </div>
  );
}
