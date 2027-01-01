import React from 'react';
import OrbLedRingDial from './OrbLedRingDial';

export const HARDWARE_GPIO_BUTTONS = [
  { id: 'ok', nameKey: 'orb.btnNameOk', gpio: 42 },
  { id: 'left', nameKey: 'orb.btnNameLeft', gpio: 40 },
  { id: 'right', nameKey: 'orb.btnNameRight', gpio: 41 },
  { id: 'up', nameKey: 'orb.btnNameUp', gpio: 39 },
  { id: 'down', nameKey: 'orb.btnNameDown', gpio: 38 },
  { id: 'menu', nameKey: 'orb.btnNameMenu', gpio: 1 },
  { id: 'back', nameKey: 'orb.btnNameBack', gpio: 2 },
];

export const VOICE_COMMAND_LIST = [
  'start',
  'pause',
  'resume',
  'next',
  'done',
  'help',
  'more_time',
  'end',
];

/**
 * 72-orb-prototype-connected-b & 72-orb-prototype-busy-b
 * 0.96" round OLED prototype simulator on the v1.0 Purple & White shell.
 */
export function OrbPrototypeSurface({
  busyState = false, // false => 72-connected, true => 72-busy (voice capture)
  wsConnected = true,
  stateTag = 'SURPLUS FOCUS',
  taskTitle = 'Submit the ERD',
  timerText = '18:42',
  progressPct = 52,
  micActive = false,
  pirAwake = true,
  rfidActive = false,
  lastSpokenTip = '',
  alertsMuted = false,
  subView = 'prototype',
  onSelectSubView,
  onTapScreen,
  onVoiceStart,
  onVoiceEnd,
  onStuck,
  onPlus5,
  onDone,
  onNext,
  onFocus,
  onToggleSilence,
  onEndSession,
  onTogglePir,
  t,
  dir,
}) {
  const screenId = busyState ? '72-orb-prototype-busy' : '72-orb-prototype-connected';
  const resolvedTag = busyState ? t('orb.state.voice_ingestion') : stateTag;
  const resolvedPirAwake = busyState ? false : pirAwake;

  return (
    <div className="dp-orb-page" dir={dir} data-screen={screenId}>
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerProto')}</span>
        <h1 className="dp-orb-title">{t('orb.protoTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.protoSub')}</p>
      </header>

      {/* Top lifted companion switcher bar */}
      <section className="dp-orb-topbar-card" aria-label={t('orb.title')}>
        <div className="dp-orb-topbar-copy">
          <div className="dp-orb-topbar-title">{t('orb.title')}</div>
          <div className="dp-orb-topbar-sub">{t('orb.protoBarSub')}</div>
        </div>

        <div className="dp-orb-topbar-switch" role="tablist" aria-label={t('orb.title')}>
          <button
            type="button"
            role="tab"
            aria-selected={subView === 'prototype'}
            className={`dp-orb-switch-btn${subView === 'prototype' ? ' is-active' : ''}`}
            onClick={() => onSelectSubView && onSelectSubView('prototype')}
          >
            {t('orb.viewPrototype')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subView === 'round'}
            className={`dp-orb-switch-btn${subView === 'round' ? ' is-active' : ''}`}
            onClick={() => onSelectSubView && onSelectSubView('round')}
          >
            {t('orb.viewRound')}
          </button>
        </div>

        <span className={`dp-orb-ws-badge${wsConnected ? ' is-live' : ''}`}>
          {wsConnected ? t('orb.wsConnected') : t('orb.wsConnecting')}
        </span>
      </section>

      {/* Main 2-column prototype body */}
      <div className="dp-orb-proto-grid">
        <div className="dp-orb-proto-left">
          <button
            type="button"
            className={`dp-orb-oled-round${busyState ? ' is-busy' : ''}`}
            onClick={onTapScreen}
            title={t('orb.touchHint')}
          >
            <span className="dp-orb-oled-inner-ring" aria-hidden="true" />
            <span className="dp-orb-oled-status-pill">{resolvedTag}</span>
            <span className="dp-orb-oled-task" dir="auto">{taskTitle}</span>
            <span className="dp-orb-oled-clock">{timerText}</span>
            <div className="dp-orb-oled-track" aria-hidden="true">
              <div
                className="dp-orb-oled-fill"
                style={{ width: `${Math.max(0, Math.min(100, progressPct))}%` }}
              />
            </div>
            <div className="dp-orb-oled-badges" aria-hidden="true">
              <span className={`dp-orb-oled-dot${micActive || busyState ? ' is-on' : ''}`}>M</span>
              <span className={`dp-orb-oled-dot${resolvedPirAwake ? ' is-on' : ''}`}>P</span>
              <span className={`dp-orb-oled-dot${rfidActive ? ' is-on' : ''}`}>R</span>
            </div>
          </button>
          <span className="dp-orb-bezel-caption">{t('orb.protoBuzzerMotor')}</span>
        </div>

        <div className="dp-orb-proto-right">
          <p className="dp-orb-proto-hint">{t('orb.touchHint')}</p>

          <div className="dp-orb-tip-card" dir="auto">
            {t('orb.protoLastTip', { tip: lastSpokenTip })}
          </div>

          <div className="dp-orb-tile-grid">
            <button
              type="button"
              className={`dp-orb-tile${busyState ? ' is-active' : ''}`}
              onMouseDown={onVoiceStart}
              onMouseUp={onVoiceEnd}
              onMouseLeave={() => { if (busyState && onVoiceEnd) onVoiceEnd(); }}
            >
              {busyState ? t('orb.releaseToSend') : t('orb.holdVoice')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onStuck}>
              {t('orb.doubleTapStuck')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onPlus5}>
              {t('orb.longPressPlus5')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onDone}>
              {t('orb.btnDone')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onNext}>
              {t('orb.btnNext')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onFocus}>
              {t('orb.btnFocus')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onToggleSilence}>
              {alertsMuted ? t('orb.btnUnmute') : t('orb.btnSilence')}
            </button>
            <button type="button" className="dp-orb-tile" onClick={onEndSession}>
              {t('orb.endSession')}
            </button>
          </div>

          <div className="dp-orb-proto-footer">
            <button
              type="button"
              className="dp-orb-pir-pill"
              onClick={onTogglePir}
            >
              {resolvedPirAwake ? t('orb.pirAwake') : t('orb.pirDimmed')}
            </button>
            <p className="dp-orb-board-note">{t('orb.protoBoardNote')}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Shared right-hand Hardware Buttons & Voice Commands card reused in
 * 73-orb-round-view-b and 76-orb-local-mode-b.
 */
export function OrbHardwareControlsCard({
  onPressButton,
  onRunVoiceCommand,
  t,
}) {
  return (
    <section className="dp-orb-panel-card" aria-label={t('orb.hwButtonsHeader')}>
      <div className="dp-orb-eyebrow">{t('orb.hwButtonsHeader')}</div>
      <div className="dp-orb-gpio-list">
        {HARDWARE_GPIO_BUTTONS.map((btn) => (
          <button
            key={btn.id}
            type="button"
            className="dp-orb-gpio-row"
            onClick={() => onPressButton && onPressButton(btn.id)}
          >
            <span className="dp-orb-gpio-name">{t(btn.nameKey)}</span>
            <span className="dp-orb-gpio-pin">{btn.gpio}</span>
          </button>
        ))}
      </div>

      <div className="dp-orb-eyebrow dp-orb-eyebrow--spaced">{t('orb.voiceCmdHeader')}</div>
      <div className="dp-orb-voice-pills">
        {VOICE_COMMAND_LIST.map((cmdId) => (
          <button
            key={cmdId}
            type="button"
            className="dp-orb-voice-pill"
            onClick={() => onRunVoiceCommand && onRunVoiceCommand(cmdId)}
          >
            {t(`orb.cmd.${cmdId}`)}
          </button>
        ))}
      </div>
    </section>
  );
}

/**
 * 73-orb-round-view-b — Hardware panel showing the round Focus Orb as it sits
 * on the desk beside its 7 GPIO buttons and 8 voice commands.
 */
export function OrbRoundViewSurface({
  progress = 0.65,
  ringTone = 'plum',
  tag = 'FOCUSED',
  tagTone = 'sage',
  timer = '12:40',
  stepTitle = 'Step 2/5: Submit the ERD',
  meta = 'PINCH 68',
  onTapDial,
  onPressButton,
  onRunVoiceCommand,
  t,
  dir,
}) {
  return (
    <div className="dp-orb-page" dir={dir} data-screen="73-orb-round-view">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.roundTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.roundSub')}</p>
      </header>

      <div className="dp-orb-two-col">
        <section className="dp-orb-panel-card dp-orb-panel-card--dial" aria-label={t('orb.roundTitle')}>
          <div className="dp-orb-dial-center">
            <OrbLedRingDial
              size={224}
              progress={progress}
              ringTone={ringTone}
              tag={tag}
              tagTone={tagTone}
              timer={timer}
              stepTitle={stepTitle}
              meta={meta}
              onClick={onTapDial}
            />
          </div>
          <div className="dp-orb-dial-notes">
            <p className="dp-orb-note-italic">{t('orb.roundRingNote1')}</p>
            <p className="dp-orb-note-italic">{t('orb.roundRingNote2')}</p>
          </div>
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
 * 73-orb-round-view-states-b — The 8 states the device reports, each drawn as
 * the LED ring and center tag it shows.
 */
export function OrbStatesSurface({ t, dir }) {
  const states = [
    { id: 'idle', label: t('orb.stLabelIdle'), tag: t('orb.tagChill'), tagTone: 'sand', progress: 0.12, ringTone: 'muted' },
    { id: 'focusing', label: t('orb.stLabelFocusing'), tag: t('orb.tagFocused'), tagTone: 'sage', progress: 0.62, ringTone: 'plum' },
    { id: 'step_complete', label: t('orb.stLabelStepComplete'), tag: t('orb.tagFocused'), tagTone: 'sage', progress: 0.78, ringTone: 'plum' },
    { id: 'session_complete', label: t('orb.stLabelSessionComplete'), tag: t('orb.tagFocused'), tagTone: 'sage', progress: 1.0, ringTone: 'plum' },
    { id: 'paused', label: t('orb.stLabelPaused'), tag: t('orb.tagChill'), tagTone: 'sand', progress: 0.56, ringTone: 'muted' },
    { id: 'overtime', label: t('orb.stLabelOvertime'), tag: t('orb.tagFocused'), tagTone: 'clay', progress: 1.0, ringTone: 'overtime' },
    { id: 'voice_capture', label: t('orb.stLabelVoiceCapture'), tag: t('orb.tagFocused'), tagTone: 'sage', progress: 0.66, ringTone: 'plum' },
    { id: 'dimmed', label: t('orb.stLabelDimmedAway'), tag: t('orb.tagChill'), tagTone: 'sand', progress: 0.05, ringTone: 'dim', dimmed: true },
  ];

  return (
    <div className="dp-orb-page" dir={dir} data-screen="73-orb-round-view-states">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.statesTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.statesSub')}</p>
      </header>

      <section className="dp-orb-panel-card dp-orb-states-card" aria-label={t('orb.statesEyebrow')}>
        <div className="dp-orb-eyebrow">{t('orb.statesEyebrow')}</div>
        <div className="dp-orb-states-grid">
          {states.map((st) => (
            <div key={st.id} className="dp-orb-state-cell">
              <OrbLedRingDial
                size={112}
                progress={st.progress}
                ringTone={st.ringTone}
                tag={st.tag}
                tagTone={st.tagTone}
                compact
                dimmed={Boolean(st.dimmed)}
              />
              <span className="dp-orb-state-label">{st.label}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

/**
 * 74-orb-leave-home-b & 74-orb-leave-home-alert-b
 * Leave-home RFID checklist & door node (Phase 2).
 */
export function OrbLeaveHomeSurface({
  items = [],
  scannedCount = 0,
  armedCount = 0,
  itemName = '',
  itemUid = '',
  onChangeItemName,
  onChangeItemUid,
  onAddItem,
  unknownScannedUid = null,
  manualScanUid = '',
  onChangeManualScanUid,
  onScanUid,
  onToggleMark,
  onRemoveItem,
  onResetScans,
  onSimulateDoorOpen,
  doorAlertTriggered = false,
  doorMessage = '',
  t,
  dir,
}) {
  const screenId = doorAlertTriggered ? '74-orb-leave-home-alert' : '74-orb-leave-home';

  const handleAddSubmit = (e) => {
    e.preventDefault();
    if (onAddItem) onAddItem(e);
  };

  return (
    <div className="dp-orb-page" dir={dir} data-screen={screenId}>
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.leaveHomeTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.leaveHomeSub')}</p>
      </header>

      <section className="dp-orb-panel-card dp-orb-lh-card" aria-label={t('orb.leaveHomeCardTitle')}>
        <div className="dp-orb-card-head-rule">
          <h2 className="dp-orb-card-h2">{t('orb.leaveHomeCardTitle')}</h2>
          <div className="dp-orb-head-pills">
            <span className="dp-orb-pill-sage">
              {t('orb.checklistReady', { scanned: scannedCount, armed: armedCount })}
            </span>
            {doorAlertTriggered && (
              <span className="dp-orb-pill-clay">{t('orb.alertBadge')}</span>
            )}
          </div>
        </div>

        <form className="dp-orb-lh-form" onSubmit={handleAddSubmit}>
          <label className="dp-orb-field">
            <span className="dp-orb-eyebrow">{t('orb.fieldItemName')}</span>
            <input
              type="text"
              className="dp-orb-input"
              value={itemName}
              placeholder={t('orb.checklistItemPlaceholder')}
              onChange={(e) => onChangeItemName && onChangeItemName(e.target.value)}
            />
          </label>
          <label className="dp-orb-field">
            <span className="dp-orb-eyebrow">{t('orb.fieldRfidUid')}</span>
            <input
              type="text"
              className="dp-orb-input"
              dir="ltr"
              value={itemUid}
              placeholder={t('orb.checklistUidPlaceholder')}
              onChange={(e) => onChangeItemUid && onChangeItemUid(e.target.value)}
            />
          </label>
          <button
            type="submit"
            className="dp-orb-btn-primary"
            disabled={!itemName.trim()}
          >
            {t('orb.addItem')}
          </button>
        </form>

        {unknownScannedUid && (
          <div className="dp-orb-banner-blush" role="status">
            <span className="dp-orb-pill-clay">{t('orb.unregisteredTagBadge')}</span>
            <span className="dp-orb-banner-text" dir="auto">
              {t('orb.unknownRfid', { uid: `\u2066${unknownScannedUid}\u2069` })}
            </span>
          </div>
        )}

        <div className="dp-orb-eyebrow">{t('orb.essentialsEyebrow')}</div>
        <div className="dp-orb-essentials-list">
          {items.map((item) => (
            <div key={item.id} className="dp-orb-essential-row">
              <span
                className={`dp-orb-check-sq${item.is_scanned ? ' is-checked' : ''}`}
                aria-hidden="true"
              />
              <span className="dp-orb-essential-name" dir="auto">{item.name}</span>
              <span className="dp-orb-essential-uid" dir="ltr">
                {item.rfid_uid || t('orb.unassigned')}
              </span>
              <span className={item.is_armed ? 'dp-orb-pill-sage' : 'dp-orb-pill-amber'}>
                {item.is_armed ? t('orb.armed') : t('orb.disarmed')}
              </span>
              <div className="dp-orb-essential-actions">
                <button
                  type="button"
                  className="dp-orb-btn-outline"
                  onClick={() => onScanUid && onScanUid(item.rfid_uid || '')}
                >
                  {t('orb.scanRfid')}
                </button>
                <button
                  type="button"
                  className="dp-orb-btn-outline"
                  onClick={() => onToggleMark && onToggleMark(item)}
                >
                  {item.is_scanned ? t('orb.unmark') : t('orb.mark')}
                </button>
                <button
                  type="button"
                  className="dp-orb-btn-remove"
                  onClick={() => onRemoveItem && onRemoveItem(item.id)}
                >
                  {t('orb.removeItem')}
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="dp-orb-sim-section">
          <div className="dp-orb-eyebrow">{t('orb.simulationEyebrow')}</div>
          <div className="dp-orb-sim-row">
            <input
              type="text"
              className="dp-orb-input dp-orb-input--sim"
              dir="ltr"
              value={manualScanUid}
              placeholder={t('orb.simRfidPlaceholder')}
              onChange={(e) => onChangeManualScanUid && onChangeManualScanUid(e.target.value)}
            />
            <button
              type="button"
              className="dp-orb-btn-outline"
              onClick={() => onScanUid && onScanUid(manualScanUid)}
            >
              {t('orb.testScan')}
            </button>
            <button
              type="button"
              className="dp-orb-btn-outline"
              onClick={onResetScans}
            >
              {t('orb.resetScans')}
            </button>
            <button
              type="button"
              className="dp-orb-btn-outline"
              onClick={onSimulateDoorOpen}
            >
              {t('orb.simulateDoorOpen')}
            </button>
          </div>

          {doorAlertTriggered ? (
            <div className="dp-orb-banner-blush dp-orb-banner-blush--door" role="alert" dir="auto">
              <span className="dp-orb-banner-text">{doorMessage}</span>
            </div>
          ) : (
            <p className="dp-orb-door-status" dir="auto">
              {doorMessage || t('orb.lastDoorDefault')}
            </p>
          )}
        </div>
      </section>
    </div>
  );
}

/**
 * 74-orb-leave-home-states-b — Empty Leave-Home checklist and idle Door node
 * before any RFID tag is registered.
 */
export function OrbLeaveHomeEmptySurface({
  itemName = '',
  itemUid = '',
  onChangeItemName,
  onChangeItemUid,
  onAddItem,
  doorMessage = '',
  t,
  dir,
}) {
  const handleAddSubmit = (e) => {
    e.preventDefault();
    if (onAddItem) onAddItem(e);
  };

  return (
    <div className="dp-orb-page" dir={dir} data-screen="74-orb-leave-home-states">
      <header className="dp-orb-header">
        <span className="dp-orb-kicker">{t('orb.kickerDevice')}</span>
        <h1 className="dp-orb-title">{t('orb.leaveHomeTitle')}</h1>
        <p className="dp-orb-sub">{t('orb.leaveHomeEmptySub')}</p>
      </header>

      <div className="dp-orb-two-col dp-orb-two-col--top">
        <section className="dp-orb-panel-card" aria-label={t('orb.leaveHomeEmptyCardTitle')}>
          <div className="dp-orb-card-head-rule">
            <h2 className="dp-orb-card-h2">{t('orb.leaveHomeEmptyCardTitle')}</h2>
            <span className="dp-orb-pill-neutral">
              {t('orb.checklistReady', { scanned: 0, armed: 0 })}
            </span>
          </div>

          <form className="dp-orb-lh-stack-form" onSubmit={handleAddSubmit}>
            <label className="dp-orb-field">
              <span className="dp-orb-eyebrow">{t('orb.fieldItemName')}</span>
              <input
                type="text"
                className="dp-orb-input"
                value={itemName}
                onChange={(e) => onChangeItemName && onChangeItemName(e.target.value)}
              />
            </label>
            <label className="dp-orb-field">
              <span className="dp-orb-eyebrow">{t('orb.fieldRfidUid')}</span>
              <input
                type="text"
                className="dp-orb-input"
                dir="ltr"
                value={itemUid}
                onChange={(e) => onChangeItemUid && onChangeItemUid(e.target.value)}
              />
            </label>
            <button type="submit" className="dp-orb-btn-primary dp-orb-btn-primary--self">
              {t('orb.addItem')}
            </button>
          </form>

          <div className="dp-orb-divider" />
          <p className="dp-orb-empty-strong">{t('orb.checklistEmpty')}</p>
          <p className="dp-orb-note-italic">{t('orb.checklistArmHint')}</p>
        </section>

        <section className="dp-orb-panel-card" aria-label={t('orb.doorNodeTitle')}>
          <div className="dp-orb-card-head-rule">
            <h2 className="dp-orb-card-h2">{t('orb.doorNodeTitle')}</h2>
            <span className="dp-orb-pill-neutral">{t('orb.doorNodeIdle')}</span>
          </div>

          <div className="dp-orb-eyebrow">{t('orb.essentialsEyebrow')}</div>
          <p className="dp-orb-empty-strong">{t('orb.doorNodeNoTags')}</p>

          <div className="dp-orb-divider" />
          <div className="dp-orb-eyebrow">{t('orb.lastDoorResultEyebrow')}</div>
          <p className="dp-orb-door-status" dir="auto">
            {doorMessage || t('orb.lastDoorDefault')}
          </p>
          <p className="dp-orb-note-italic">{t('orb.doorNodeWatchHint')}</p>
        </section>
      </div>
    </div>
  );
}
