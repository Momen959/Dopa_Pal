import React, { useEffect } from 'react';
import DopaPalOrb from '../Orb/DopaPalOrb';
import SettingsShell, { isolateLtr } from './SettingsShell';

export const DEFAULT_SHORTCUTS = {
  capture_selection: 'Ctrl Alt C',
  ptt_voice: 'Ctrl Alt V',
  quick_line: 'Ctrl Alt L',
  open_today: 'Ctrl Alt T',
  start_focus: 'Ctrl Alt F',
  play_mode: 'Ctrl Alt P',
};

const SHORTCUT_ITEMS = [
  { id: 'capture_selection', titleKey: 'settings.keyCapSelTitle', descKey: 'settings.keyCapSelDesc' },
  { id: 'ptt_voice', titleKey: 'settings.keyPttTitle', descKey: 'settings.keyPttDesc' },
  { id: 'quick_line', titleKey: 'settings.keyQuickLineTitle', descKey: 'settings.keyQuickLineDesc' },
  { id: 'open_today', titleKey: 'settings.keyOpenTodayTitle', descKey: 'settings.keyOpenTodayDesc' },
  { id: 'start_focus', titleKey: 'settings.keyStartFocusTitle', descKey: 'settings.keyStartFocusDesc' },
  { id: 'play_mode', titleKey: 'settings.keyPlayModeTitle', descKey: 'settings.keyPlayModeDesc' },
];

export function formatShortcutEvent(e) {
  const key = e.key;
  if (!key || ['Control', 'Alt', 'Shift', 'Meta', 'OS'].includes(key)) return null;
  const parts = [];
  if (e.ctrlKey) parts.push('Ctrl');
  if (e.altKey) parts.push('Alt');
  if (e.shiftKey) parts.push('Shift');
  if (e.metaKey) parts.push('Meta');
  const label = key.length === 1 ? key.toUpperCase() : key;
  parts.push(label);
  return parts.join(' ');
}

/**
 * 113-settings-delete-{preview-b,mismatch-b,deleting-b}
 * Explicit account deletion preview with two lists (what goes / what stays),
 * typed confirmation phrase, mismatch validation, and permanent delete CTA.
 */
export function SettingsDeleteSurface({
  screenId,
  removes,
  cannotDelete,
  confirmationPhrase = 'delete my account',
  phraseValue = '',
  deleting = false,
  onChangePhrase,
  onCancel,
  onConfirmDelete,
  onSelectCategory,
  t,
  dir,
}) {
  const trimmed = String(phraseValue || '').trim();
  const matches = trimmed === confirmationPhrase;
  const isMismatch = trimmed.length > 0 && !matches;
  const resolvedScreenId =
    screenId ||
    (deleting
      ? '113-settings-delete-deleting'
      : isMismatch
        ? '113-settings-delete-mismatch'
        : '113-settings-delete-preview');

  const removesList =
    Array.isArray(removes) && removes.length > 0
      ? removes
      : [
          t('settings.deleteRemoves1'),
          t('settings.deleteRemoves2'),
          t('settings.deleteRemoves3'),
          t('settings.deleteRemoves4'),
        ];

  const cannotList =
    Array.isArray(cannotDelete) && cannotDelete.length > 0
      ? cannotDelete
      : [t('settings.deleteCannot1'), t('settings.deleteCannot2')];

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="privacy"
      subOverride={t('settings.deletePageSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('dashboard.catPrivacy')}</span>
        <p className="dp-set-pane-sub">{t('settings.deletePaneSub')}</p>
      </div>

      <div className="dp-set-del-lists-card">
        <strong className="dp-set-del-list-head">{t('settings.deleteRemovesHeading')}</strong>
        <ul className="dp-set-del-ul">
          {removesList.map((item, idx) => (
            <li key={idx} className="dp-set-del-li">
              {item}
            </li>
          ))}
        </ul>

        <strong className="dp-set-del-list-head dp-set-del-list-head--gap">
          {t('settings.deleteCannotHeading')}
        </strong>
        <ul className="dp-set-del-ul">
          {cannotList.map((item, idx) => (
            <li key={idx} className="dp-set-del-li">
              {item}
            </li>
          ))}
        </ul>
      </div>

      <div className="dp-set-del-confirm-group">
        <label className="dp-set-eyebrow" htmlFor="dp-set-delete-phrase-input">
          {t('settings.typePhraseEyebrow')}
        </label>
        <div className="dp-set-phrase-chip" dir="ltr">
          {confirmationPhrase}
        </div>

        <input
          id="dp-set-delete-phrase-input"
          type="text"
          className={`dp-set-phrase-input${isMismatch ? ' is-mismatch' : ''}`}
          data-set-input="delete-phrase"
          value={phraseValue}
          disabled={deleting}
          placeholder={t('settings.typePhrasePlaceholder')}
          aria-invalid={isMismatch ? 'true' : 'false'}
          onChange={(e) => onChangePhrase && onChangePhrase(e.target.value)}
        />

        <div className="dp-set-del-actions">
          <button
            type="button"
            className="dp-set-soft-pill-btn dp-set-soft-pill-btn--cancel"
            data-set-action="delete-cancel"
            disabled={deleting}
            onClick={onCancel}
          >
            {t('common.cancel')}
          </button>

          <button
            type="button"
            className={`dp-set-clay-pill dp-set-clay-pill--wide${deleting ? ' is-deleting' : ''}`}
            data-set-action="delete-confirm"
            disabled={deleting || !matches}
            onClick={onConfirmDelete}
          >
            {deleting ? t('settings.deleting') : t('settings.deletePermanently')}
          </button>
        </div>
      </div>
    </SettingsShell>
  );
}

/**
 * 125-reduced-motion-{off-b,on-b}
 * Standalone Settings · appearance page (no 7-category rail):
 * Appearance toggle card on upper-left, live DopaPalOrb with breathing rings on right,
 * and two italic calm summary lines along bottom-left.
 */
export function SettingsReducedMotionSurface({
  screenId,
  reducedMotion = false,
  orbMaterial = 'gummy',
  orbPalette = 'plum',
  onToggleReducedMotion,
  onBackToAppearance,
  t,
  dir,
}) {
  const resolvedScreenId =
    screenId || (reducedMotion ? '125-reduced-motion-on' : '125-reduced-motion-off');

  return (
    <section className="dp-set-motion-page" data-screen={resolvedScreenId} dir={dir}>
      <header className="dp-set-motion-header">
        <div className="dp-set-motion-header-top">
          <span className="dp-set-shell-kicker">{t('settings.kickerAppearance')}</span>
          {onBackToAppearance ? (
            <button
              type="button"
              className="dp-set-sub-link"
              data-set-action="back-appearance"
              onClick={onBackToAppearance}
            >
              {t('settings.catAppearance')}
            </button>
          ) : null}
        </div>
        <h1 className="dp-set-shell-title">{t('settings.reducedMotionTitle')}</h1>
        <p className="dp-set-shell-sub">{t('settings.reducedMotionPageSub')}</p>
      </header>

      <div className="dp-set-motion-stage-layout">
        <div className="dp-set-motion-card">
          <span className="dp-set-eyebrow">{t('settings.catAppearance')}</span>
          <div className="dp-set-motion-card-row">
            <div className="dp-set-focus-copy">
              <strong className="dp-set-row-strong">{t('settings.reduceMotion')}</strong>
              <span className="dp-set-row-italic">{t('settings.reduceMotionDesc')}</span>
            </div>

            <div className="dp-set-motion-switch-col">
              <button
                type="button"
                role="switch"
                aria-checked={Boolean(reducedMotion)}
                data-set-toggle="reduced-motion"
                className={`dp-set-capsule-switch${reducedMotion ? ' is-on' : ''}`}
                onClick={() => onToggleReducedMotion && onToggleReducedMotion(!reducedMotion)}
              >
                <span className="dp-set-capsule-knob" />
              </button>
              <span className={`dp-set-motion-state-lbl${reducedMotion ? ' is-on' : ''}`}>
                {reducedMotion ? t('common.on') : t('common.off')}
              </span>
            </div>
          </div>
        </div>

        <div className="dp-set-motion-orb-col">
          <div className="dp-set-motion-orb-wrap">
            {!reducedMotion ? (
              <svg
                className="dp-set-motion-rings"
                viewBox="0 0 180 180"
                aria-hidden="true"
              >
                <circle
                  cx="90"
                  cy="90"
                  r="72"
                  fill="none"
                  stroke="var(--color-chip-tasks-bg)"
                  strokeWidth="1.2"
                  strokeDasharray="2 7"
                />
                <circle
                  cx="90"
                  cy="90"
                  r="86"
                  fill="none"
                  stroke="var(--color-chip-tasks-bg)"
                  strokeWidth="1"
                  strokeDasharray="2 9"
                />
              </svg>
            ) : null}
            <div className="dp-set-motion-orb-inner">
              <DopaPalOrb
                state="idle"
                material={orbMaterial}
                paletteId={orbPalette}
                size={112}
                reducedMotion={Boolean(reducedMotion)}
              />
            </div>
          </div>

          <strong className={`dp-set-motion-stage-title${reducedMotion ? ' is-on' : ''}`}>
            {reducedMotion ? t('settings.motionLoopStopsTitle') : t('settings.motionLoopBreathingTitle')}
          </strong>
          <span className="dp-set-motion-stage-sub">
            {reducedMotion ? t('settings.motionLoopStopsSub') : t('settings.motionLoopBreathingSub')}
          </span>
        </div>
      </div>

      <footer className="dp-set-motion-foot">
        <p className="dp-set-motion-foot-line">{t('settings.motionFoot1')}</p>
        <p className="dp-set-motion-foot-line">{t('settings.motionFoot2')}</p>
      </footer>
    </section>
  );
}

/**
 * 126-settings-keys-{b,recording-b}
 * Six re-bindable global shortcuts with live keyboard capture when recording.
 */
export function SettingsKeysSurface({
  screenId,
  shortcuts = DEFAULT_SHORTCUTS,
  recordingId = null,
  onStartRecord,
  onCancelRecord,
  onCommitShortcut,
  onSelectCategory,
  t,
  dir,
}) {
  const isRecording = Boolean(recordingId);
  const resolvedScreenId =
    screenId || (isRecording ? '126-settings-keys-recording' : '126-settings-keys');

  useEffect(() => {
    if (!recordingId) return undefined;
    const handleKeyDown = (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Escape') {
        onCancelRecord && onCancelRecord();
        return;
      }
      const combo = formatShortcutEvent(e);
      if (combo) {
        onCommitShortcut && onCommitShortcut(recordingId, combo);
      }
    };
    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, [recordingId, onCancelRecord, onCommitShortcut]);

  return (
    <SettingsShell
      screenId={resolvedScreenId}
      activeCategory="keys"
      subOverride={t('settings.keysSub')}
      onSelectCategory={onSelectCategory}
      t={t}
      dir={dir}
    >
      <div className="dp-set-pane-head">
        <span className="dp-set-eyebrow">{t('settings.shortcutsEyebrow')}</span>
        <p className="dp-set-pane-sub">{t('settings.shortcutsSub')}</p>
      </div>

      <div className="dp-set-keys-list">
        {SHORTCUT_ITEMS.map((item) => {
          const activeRec = recordingId === item.id;
          const combo = shortcuts[item.id] || DEFAULT_SHORTCUTS[item.id];
          return (
            <div key={item.id} className="dp-set-key-row" data-key-row={item.id}>
              <div className="dp-set-focus-copy">
                <strong className="dp-set-row-strong">{t(item.titleKey)}</strong>
                <span className="dp-set-row-italic">{t(item.descKey)}</span>
              </div>

              <div className="dp-set-key-right">
                {activeRec ? (
                  <button
                    type="button"
                    className="dp-set-key-rec-pill"
                    data-set-recording={item.id}
                    onClick={onCancelRecord}
                  >
                    {t('settings.keyPressKeys')}
                  </button>
                ) : (
                  <>
                    <kbd className="dp-set-key-cap" data-key-binding={item.id}>
                      {isolateLtr(combo)}
                    </kbd>
                    <button
                      type="button"
                      className="dp-set-key-change-btn"
                      data-set-key-change={item.id}
                      onClick={() => onStartRecord && onStartRecord(item.id)}
                    >
                      {t('settings.keyChangeBtn')}
                    </button>
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </SettingsShell>
  );
}
