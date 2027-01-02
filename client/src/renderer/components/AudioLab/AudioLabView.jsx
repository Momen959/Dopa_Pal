import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './AudioLab.css';

/**
 * Hand-drawn stroke audio glyphs (Section 5 #10 — 1.4-1.6px round caps, zero icon library).
 */
export function AudioGlyph({ kind = 'wave' }) {
  if (kind === 'disc') {
    return (
      <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <circle cx="10" cy="10" r="6.5" stroke="currentColor" strokeWidth="1.6" />
        <circle cx="10" cy="10" r="2" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <line x1="4" y1="7" x2="4" y2="13" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <line x1="8" y1="4.5" x2="8" y2="15.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <line x1="12" y1="6" x2="12" y2="14" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <line x1="16" y1="8" x2="16" y2="12" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  );
}

export function PlayPauseGlyph({ playing = false }) {
  if (playing) {
    return (
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
        <rect x="2.5" y="2" width="2.2" height="8" rx="0.8" fill="currentColor" />
        <rect x="7.3" y="2" width="2.2" height="8" rx="0.8" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg className="dp-al-play-glyph" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
      <path d="M3.2 2.2L9.8 6L3.2 9.8V2.2Z" fill="currentColor" />
    </svg>
  );
}

export function isolateLtr(value) {
  return `\u2066\u200E${String(value)}\u200E\u2069`;
}

/**
 * Unified 103 Slot Picker Card — built ONCE in Run 12a and shared by:
 *  - 103-audio-lab-picker-b (ownedSounds.length > 0)
 *  - 103-audio-lab-picker-empty-b (ownedSounds.length === 0, Run 12b)
 *  - Live <AudioLabView /> inline slot editing
 */
export function AudioLabSlotPickerCard({
  slotNumber = 2,
  ownedSounds = [],
  selectedSoundId = '',
  onSelectSound,
  onConfirmAdd,
  t,
}) {
  const isEmpty = ownedSounds.length === 0;
  const selectedSound = ownedSounds.find((s) => s.id === selectedSoundId) || null;

  return (
    <section className="dp-al-picker-card" aria-label={t('audioLab.selectNewSound')}>
      <div className="dp-al-picker-head">
        <span className="dp-al-eyebrow">{t('audioLab.selectNewSound')}</span>
        <span className="dp-al-slot-pill">{t('audioLab.slotLabel', { label: slotNumber })}</span>
      </div>

      {isEmpty ? (
        <div className="dp-al-picker-empty">
          <p className="dp-al-picker-empty-title">{t('audioLab.noSoundsAvailable')}</p>
          <p className="dp-al-picker-empty-sub">{t('audioLab.pickerEmptyHint')}</p>
        </div>
      ) : (
        <div className="dp-al-picker-grid">
          {ownedSounds.map((sound) => {
            const active = sound.id === selectedSoundId;
            return (
              <button
                key={sound.id}
                type="button"
                data-al-pick={sound.id}
                className={`dp-al-picker-option${active ? ' is-selected' : ''}`}
                aria-pressed={active}
                onClick={() => onSelectSound && onSelectSound(sound.id)}
              >
                <span className="dp-al-sound-icon">
                  <AudioGlyph kind={sound.glyph || 'wave'} />
                </span>
                <span dir="auto">{sound.name}</span>
              </button>
            );
          })}
        </div>
      )}

      <div className="dp-al-picker-foot">
        <button
          type="button"
          className="dp-al-btn-primary"
          data-al-action="confirm-slot-pick"
          disabled={isEmpty}
          onClick={() => onConfirmAdd && onConfirmAdd(selectedSoundId || ownedSounds[0]?.id)}
        >
          {t('audioLab.addSound')}
        </button>
        {!isEmpty ? (
          <span className="dp-al-picker-status" dir="auto">
            {selectedSound ? selectedSound.name : t('audioLab.slotIsEmpty', { label: slotNumber })}
          </span>
        ) : null}
      </div>
    </section>
  );
}

/**
 * 103-audio-lab-picker-b (ownedSounds > 0) & 103-audio-lab-picker-empty-b (ownedSounds === 0)
 * Full-page Filling a Slot surface keeping the 5-slot strip directly above the picker card.
 */
export function AudioLabPickerSurface({
  slots = [null, null, null, null, null],
  activeSlotIndex = 1,
  ownedSounds = [],
  selectedSoundId = '',
  subText,
  onSelectSlot,
  onSelectSound,
  onConfirmAdd,
  onBack,
  t,
  dir,
}) {
  const isEmpty = ownedSounds.length === 0;
  const screenAttr = isEmpty ? '103-audio-lab-picker-empty' : '103-audio-lab-picker';
  const normalizedSlots = Array.from({ length: 5 }, (_, idx) => slots[idx] || null);

  return (
    <div className="dp-al-page" dir={dir} data-screen={screenAttr}>
      <header className="dp-al-header">
        <div className="dp-al-header-copy">
          <span className="dp-al-kicker">{t('audioLab.kickerSlot')}</span>
          <h1 className="dp-al-title">{t('audioLab.pickerTitle')}</h1>
          <p className="dp-al-sub">{subText || t('audioLab.pickerSub')}</p>
        </div>
        {onBack ? (
          <button type="button" className="dp-al-top-link" onClick={onBack}>
            {t('audioLab.mixerTitle')}
          </button>
        ) : null}
      </header>

      <section className="dp-al-card" aria-label={t('audioLab.mixedSounds')}>
        <span className="dp-al-eyebrow">{t('audioLab.mixedSounds')}</span>
        <div className="dp-al-slots-row">
          {normalizedSlots.map((slot, idx) => (
            <button
              key={idx}
              type="button"
              data-al-slot={idx}
              className={`dp-al-slot${slot ? ' is-filled' : ''}${idx === activeSlotIndex ? ' is-active-slot' : ''}`}
              onClick={() => onSelectSlot && onSelectSlot(idx)}
            >
              {slot ? (
                <>
                  <span className="dp-al-slot-icon-badge">
                    <AudioGlyph kind={slot.glyph || 'wave'} />
                  </span>
                  <span className="dp-al-slot-name" dir="auto">{slot.name}</span>
                </>
              ) : (
                <span>+</span>
              )}
            </button>
          ))}
        </div>
      </section>

      <div className="dp-al-picker-wrap">
        <AudioLabSlotPickerCard
          slotNumber={activeSlotIndex + 1}
          ownedSounds={ownedSounds}
          selectedSoundId={selectedSoundId}
          onSelectSound={onSelectSound}
          onConfirmAdd={onConfirmAdd}
          t={t}
        />
      </div>
    </div>
  );
}

/**
 * 101-audio-lab-{b,one,timed,limit} & 102-audio-lab-empty-b
 * (plus statusBanner prop ready for 106-offline & 106-resumed in Run 12b).
 */
export function AudioLabMixerSurface({
  screenId = '101-audio-lab',
  kickerText,
  subText,
  statusBadge = '',
  statusMessage = '',
  offline = false,
  currentSound = null, // { id, name, glyph } | null
  volume = 0.6,
  playbackMode = 'Forever', // 'Forever' | 'Timed loop'
  loopMinutes = 25,
  ownedSounds = [], // [{ id, name, desc, glyph }]
  mixSlots = [null, null, null, null, null], // length 5 of { id, name, glyph } | null
  mixName = '',
  topRightActionLabel = '',
  onTopRightAction,
  onStopAudio,
  onVolumeChange,
  onModeChange,
  onLoopMinutesChange,
  onToggleOwnedSound,
  onSlotClick,
  onMixNameChange,
  onSaveAndPlay,
  onAddSlotShortcut,
  t,
  tp,
  dir,
}) {
  const ownedCount = ownedSounds.length;
  const filledSlotsCount = mixSlots.filter(Boolean).length;
  const canMix = ownedCount >= 2 && !offline;
  const isFiveFull = filledSlotsCount >= 5;
  const isCompactOwned = ownedCount >= 5;
  const normalizedSlots = Array.from({ length: 5 }, (_, idx) => mixSlots[idx] || null);
  const volPct = Math.round((volume ?? 0.6) * 100);

  const durationText = tp
    ? tp('plural.minutes', loopMinutes)
    : `${loopMinutes} ${t('audioLab.minutesUnit')}`;

  return (
    <div className="dp-al-page" dir={dir} data-screen={screenId}>
      <header className="dp-al-header">
        <div className="dp-al-header-copy">
          <span className="dp-al-kicker">{kickerText || t('audioLab.title')}</span>
          <h1 className="dp-al-title">{t('audioLab.mixerTitle')}</h1>
          <p className="dp-al-sub">{subText || t('audioLab.subtitle')}</p>
        </div>
        {topRightActionLabel && onTopRightAction ? (
          <button
            type="button"
            className="dp-al-top-link"
            data-al-action="open-mixes"
            onClick={onTopRightAction}
          >
            {topRightActionLabel}
          </button>
        ) : null}
      </header>

      {statusBadge ? (
        <div className="dp-al-status-row" role="status">
          <span className="dp-al-status-badge">{statusBadge}</span>
          <span className="dp-al-status-msg">{statusMessage}</span>
        </div>
      ) : null}

      <div className="dp-al-top-grid">
        {/* Current Sound */}
        <section className="dp-al-card" aria-label={t('audioLab.currentSound')}>
          <span className="dp-al-eyebrow">{t('audioLab.currentSound')}</span>
          {currentSound && !offline ? (
            <>
              <div className="dp-al-now-bar">
                <span className="dp-al-sound-icon">
                  <AudioGlyph kind={currentSound.glyph || 'disc'} />
                </span>
                <span className="dp-al-now-name" dir="auto">{currentSound.name}</span>
                <span className="dp-al-playing-pill">{t('audioLab.playing').toLowerCase()}</span>
              </div>

              <div className="dp-al-volume-row">
                <span className="dp-al-eyebrow">{t('audioLab.volume')}</span>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  className="dp-al-slider"
                  value={volume}
                  aria-label={t('audioLab.volume')}
                  onChange={(e) => onVolumeChange && onVolumeChange(parseFloat(e.target.value))}
                />
                <span className="dp-al-vol-pct">{isolateLtr(`${volPct}%`)}</span>
              </div>
            </>
          ) : (
            <p className="dp-al-idle-line">{t('audioLab.nothingPlaying')}</p>
          )}

          <button
            type="button"
            className="dp-al-btn-outline"
            data-al-action="stop-audio"
            disabled={!currentSound || offline}
            onClick={onStopAudio}
          >
            {t('audioLab.stopAudio')}
          </button>
        </section>

        {/* Playback Mode */}
        <section className="dp-al-card" aria-label={t('audioLab.playbackMode')}>
          <span className="dp-al-eyebrow">{t('audioLab.playbackMode')}</span>
          <div className="dp-al-mode-row" role="group" aria-label={t('audioLab.playbackMode')}>
            <button
              type="button"
              data-al-mode="Forever"
              className={`dp-al-mode-pill${playbackMode === 'Forever' ? ' is-active' : ''}`}
              aria-pressed={playbackMode === 'Forever'}
              onClick={() => onModeChange && onModeChange('Forever')}
            >
              {t('audioLab.modeForever')}
            </button>
            <button
              type="button"
              data-al-mode="Timed loop"
              className={`dp-al-mode-pill${playbackMode === 'Timed loop' ? ' is-active' : ''}`}
              aria-pressed={playbackMode === 'Timed loop'}
              onClick={() => onModeChange && onModeChange('Timed loop')}
            >
              {t('audioLab.modeTimed')}
            </button>
          </div>

          {playbackMode === 'Timed loop' ? (
            <>
              <div className="dp-al-timed-row">
                <input
                  type="number"
                  min="1"
                  className="dp-al-minutes-input"
                  value={loopMinutes}
                  aria-label={t('audioLab.durationMinutes')}
                  onChange={(e) => {
                    const next = Math.max(1, parseInt(e.target.value, 10) || 1);
                    if (onLoopMinutesChange) onLoopMinutesChange(next);
                  }}
                />
                <span className="dp-al-minutes-unit">{t('audioLab.minutesUnit')}</span>
              </div>
              <p className="dp-al-card-sub">
                {t('audioLab.willStopAfter', { duration: durationText })}
              </p>
            </>
          ) : (
            <p className="dp-al-card-sub">{t('audioLab.playsUntilStop')}</p>
          )}
        </section>
      </div>

      {/* Owned Sounds */}
      <section className="dp-al-card" aria-label={t('audioLab.ownedSounds')}>
        <span className="dp-al-eyebrow">{t('audioLab.ownedSounds')}</span>
        <p className="dp-al-card-sub">{t('audioLab.ownedSoundsSub')}</p>

        {ownedCount === 0 ? (
          <p className="dp-al-empty-owned-line">{t('audioLab.unlockOneHint')}</p>
        ) : (
          <div
            className={`dp-al-owned-grid${
              ownedCount === 1
                ? ' dp-al-owned-grid--one'
                : isCompactOwned
                  ? ' dp-al-owned-grid--five'
                  : ''
            }`}
          >
            {ownedSounds.map((sound) => {
              const isPlaying = !offline && currentSound?.id === sound.id;
              if (isCompactOwned) {
                return (
                  <button
                    key={sound.id}
                    type="button"
                    data-al-sound={sound.id}
                    className="dp-al-sound-tile dp-al-sound-tile--compact"
                    disabled={offline}
                    onClick={() => onToggleOwnedSound && onToggleOwnedSound(sound)}
                  >
                    <div className="dp-al-sound-tile-top">
                      <span className="dp-al-sound-icon">
                        <AudioGlyph kind={sound.glyph || 'wave'} />
                      </span>
                      <span className={`dp-al-sound-play${offline ? ' is-muted' : ''}`}>
                        <PlayPauseGlyph playing={isPlaying} />
                      </span>
                    </div>
                    <span className="dp-al-sound-name" dir="auto">{sound.name}</span>
                  </button>
                );
              }

              return (
                <button
                  key={sound.id}
                  type="button"
                  data-al-sound={sound.id}
                  className="dp-al-sound-tile"
                  disabled={offline}
                  onClick={() => onToggleOwnedSound && onToggleOwnedSound(sound)}
                >
                  <span className="dp-al-sound-icon">
                    <AudioGlyph kind={sound.glyph || 'wave'} />
                  </span>
                  <div className="dp-al-sound-copy">
                    <span className="dp-al-sound-name" dir="auto">{sound.name}</span>
                    {sound.desc ? (
                      <span className="dp-al-sound-desc" dir="auto">{sound.desc}</span>
                    ) : null}
                  </div>
                  <span className={`dp-al-sound-play${offline ? ' is-muted' : ''}`}>
                    <PlayPauseGlyph playing={isPlaying} />
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* Mixed Sounds */}
      <section className="dp-al-card" aria-label={t('audioLab.mixedSounds')}>
        <span className="dp-al-eyebrow">{t('audioLab.mixedSounds')}</span>
        <p className="dp-al-card-sub">{t('audioLab.mixedSoundsSub')}</p>

        <div className="dp-al-slots-row">
          {normalizedSlots.map((slot, idx) => (
            <button
              key={idx}
              type="button"
              data-al-slot={idx}
              className={`dp-al-slot${slot ? ' is-filled' : ''}`}
              onClick={() => onSlotClick && onSlotClick(idx)}
            >
              {slot ? (
                <>
                  <span className="dp-al-slot-icon-badge">
                    <AudioGlyph kind={slot.glyph || 'wave'} />
                  </span>
                  <span className="dp-al-slot-name" dir="auto">{slot.name}</span>
                </>
              ) : (
                <span>+</span>
              )}
            </button>
          ))}
        </div>

        <div className="dp-al-mix-foot">
          <input
            type="text"
            className="dp-al-mix-input"
            value={mixName}
            disabled={ownedCount < 2}
            placeholder={t('audioLab.mixNamePlaceholder')}
            aria-label={t('audioLab.mixNamePlaceholder')}
            onChange={(e) => onMixNameChange && onMixNameChange(e.target.value)}
          />
          <button
            type="button"
            className="dp-al-btn-primary"
            data-al-action="save-play"
            disabled={!canMix || !mixName.trim() || filledSlotsCount < 2}
            onClick={onSaveAndPlay}
          >
            {t('audioLab.saveAndPlay')}
          </button>

          {ownedCount < 2 ? (
            <span className="dp-al-mix-hint">{t('audioLab.unlockTwoHint')}</span>
          ) : isFiveFull ? (
            <span className="dp-al-mix-hint dp-al-mix-hint--muted">{t('audioLab.fiveSlotsLimit')}</span>
          ) : (
            <button
              type="button"
              className="dp-al-text-link"
              data-al-action="add-another-sound"
              onClick={onAddSlotShortcut}
            >
              {t('audioLab.addAnotherSound')}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}

/**
 * 104-audio-lab-mixes-b & 104-audio-lab-mixes-confirm-b
 * Saved mixes grid with inline card-level remove confirmation and limit notice.
 */
export function AudioLabSavedMixesSurface({
  screenId,
  subText,
  mixes = [],
  playingMixId = '',
  confirmDeleteId = null,
  mixLimitReached = false,
  onToggleMix,
  onRequestRemove,
  onConfirmRemove,
  onCancelRemove,
  onBackToMixer,
  t,
  dir,
}) {
  const resolvedScreenId = screenId || (confirmDeleteId ? '104-audio-lab-mixes-confirm' : '104-audio-lab-mixes');
  const resolvedSub = subText || (confirmDeleteId ? t('audioLab.savedMixesConfirmSub') : t('audioLab.savedMixesSub'));

  return (
    <div className="dp-al-page" dir={dir} data-screen={resolvedScreenId}>
      <header className="dp-al-header">
        <div className="dp-al-header-copy">
          <span className="dp-al-kicker">{t('audioLab.kickerMixes')}</span>
          <h1 className="dp-al-title">{t('audioLab.savedMixesTitle')}</h1>
          <p className="dp-al-sub">{resolvedSub}</p>
        </div>
        {onBackToMixer ? (
          <button
            type="button"
            className="dp-al-top-link"
            data-al-action="back-to-mixer"
            onClick={onBackToMixer}
          >
            {t('audioLab.mixerTitle')}
          </button>
        ) : null}
      </header>

      <div className="dp-al-mixes-grid">
        {mixes.map((mix) => {
          const isConfirming = confirmDeleteId === mix.id;
          const isPlaying = playingMixId === mix.id;
          const soundsText = Array.isArray(mix.sounds) ? mix.sounds.join(' + ') : String(mix.sounds || '');

          if (isConfirming) {
            return (
              <article
                key={mix.id}
                className="dp-al-mix-card is-confirming"
                data-al-mix-card={mix.id}
                data-confirming="true"
                aria-label={t('audioLab.removePrompt')}
              >
                <p className="dp-al-mix-confirm-prompt">{t('audioLab.removePrompt')}</p>
                <div className="dp-al-mix-confirm-actions">
                  <button
                    type="button"
                    className="dp-al-confirm-pill dp-al-confirm-pill--yes"
                    data-al-action="confirm-yes"
                    data-al-mix={mix.id}
                    onClick={() => onConfirmRemove && onConfirmRemove(mix.id)}
                  >
                    {t('common.yes')}
                  </button>
                  <button
                    type="button"
                    className="dp-al-confirm-pill dp-al-confirm-pill--no"
                    data-al-action="confirm-no"
                    data-al-mix={mix.id}
                    onClick={() => onCancelRemove && onCancelRemove()}
                  >
                    {t('common.no')}
                  </button>
                </div>
              </article>
            );
          }

          return (
            <article key={mix.id} className="dp-al-mix-card" data-al-mix-card={mix.id}>
              <div className="dp-al-mix-card-top">
                <span className="dp-al-mix-icon-tile">
                  <AudioGlyph kind={mix.glyph || 'wave'} />
                </span>
                <span className={`dp-al-mix-pill${isPlaying ? ' is-playing' : ''}`}>
                  {isPlaying ? t('audioLab.playing') : t('audioLab.mixChip')}
                </span>
              </div>

              <div className="dp-al-mix-card-body">
                <h2 className="dp-al-mix-title" dir="auto">{mix.name}</h2>
                <p className="dp-al-mix-sounds" dir="auto">{soundsText}</p>
              </div>

              <div className="dp-al-mix-card-foot">
                <button
                  type="button"
                  className="dp-al-mix-play-btn"
                  data-al-action="toggle-mix"
                  data-al-mix={mix.id}
                  aria-label={isPlaying ? t('common.pause') : t('common.play')}
                  onClick={() => onToggleMix && onToggleMix(mix.id)}
                >
                  <PlayPauseGlyph playing={isPlaying} />
                </button>
                <button
                  type="button"
                  className="dp-al-mix-remove-btn"
                  data-al-action="remove-mix"
                  data-al-mix={mix.id}
                  onClick={() => onRequestRemove && onRequestRemove(mix.id)}
                >
                  {t('audioLab.removeBtn')}
                </button>
              </div>
            </article>
          );
        })}
      </div>

      {mixLimitReached ? (
        <p className="dp-al-mix-limit-note" role="status">
          {t('audioLab.mixLimitReached')}
        </p>
      ) : null}
    </div>
  );
}

/**
 * Live Audio Lab container wired into Dashboard.jsx (`tab === 'audio-lab'`).
 * Preserves all existing Web Audio playback, volume, mode, and custom-mix callbacks (Rule 4).
 */
export default function AudioLabView({
  activeMusic = 'none',
  audioVolume = 0.55,
  audioMode = 'Forever',
  audioLoopDuration = 25,
  ownedMusicItems = [],
  mixBuilderSounds = [null, null],
  mixBuilderName = '',
  customMixes = [],
  deleteConfirmId = null,
  onStopAudio,
  onVolumeChange,
  onModeChange,
  onLoopMinutesChange,
  onSelectOwnedSound,
  onAssignMixSlot,
  onMixNameChange,
  onSaveCustomMix,
  onToggleMix,
  onRequestDeleteMix,
  onConfirmDeleteMix,
  onCancelDeleteMix,
  getMusicName,
}) {
  const { t, tp, direction } = useLanguage();
  const [subView, setSubView] = useState('mixer');
  const [editingSlotIndex, setEditingSlotIndex] = useState(null);
  const [pendingSoundId, setPendingSoundId] = useState('');

  const localizedOwned = ownedMusicItems.map((item) => {
    const name = item.id === 'music-brown-noise'
      ? t('audioLab.sound.brownNoise')
      : item.id === 'music-lofi'
        ? t('audioLab.sound.lofi')
        : item.id === 'music-rain'
          ? t('audioLab.sound.rain')
          : item.name;
    const desc = item.id === 'music-brown-noise'
      ? t('audioLab.sound.brownNoiseDesc')
      : item.id === 'music-lofi'
        ? t('audioLab.sound.lofiDesc')
        : item.id === 'music-rain'
          ? t('audioLab.sound.rainDesc')
          : item.description;
    return {
      id: item.id,
      name,
      desc,
      glyph: item.id === 'music-rain' ? 'disc' : 'wave',
      raw: item,
    };
  });

  const normalizedSlots = Array.from({ length: 5 }, (_, idx) => {
    const sid = mixBuilderSounds[idx];
    if (!sid) return null;
    const found = localizedOwned.find((s) => s.id === sid);
    if (found) return found;
    return { id: sid, name: getMusicName ? getMusicName(sid) : sid, glyph: 'wave' };
  });

  const activeObj = activeMusic && activeMusic !== 'none'
    ? (localizedOwned.find((s) => s.id === activeMusic) || {
        id: activeMusic,
        name: getMusicName ? getMusicName(activeMusic) : activeMusic,
        glyph: 'disc',
      })
    : null;

  if (subView === 'mixes') {
    const activeMixId = activeMusic && activeMusic.startsWith('mix:') ? activeMusic.slice(4) : '';
    const formattedMixes = customMixes.map((m) => ({
      id: m.id,
      name: m.name,
      sounds: (m.sounds || []).map((sid) => {
        const found = localizedOwned.find((s) => s.id === sid);
        return found ? found.name : (getMusicName ? getMusicName(sid) : sid);
      }),
      glyph: 'wave',
    }));
    return (
      <AudioLabSavedMixesSurface
        mixes={formattedMixes}
        playingMixId={activeMixId}
        confirmDeleteId={deleteConfirmId}
        mixLimitReached={formattedMixes.length >= 6}
        onToggleMix={onToggleMix}
        onRequestRemove={onRequestDeleteMix}
        onConfirmRemove={onConfirmDeleteMix}
        onCancelRemove={onCancelDeleteMix}
        onBackToMixer={() => {
          if (onCancelDeleteMix) onCancelDeleteMix();
          setSubView('mixer');
        }}
        t={t}
        dir={direction}
      />
    );
  }

  if (editingSlotIndex !== null) {
    return (
      <AudioLabPickerSurface
        slots={normalizedSlots}
        activeSlotIndex={editingSlotIndex}
        ownedSounds={localizedOwned}
        selectedSoundId={pendingSoundId}
        onSelectSlot={(idx) => {
          setEditingSlotIndex(idx);
          setPendingSoundId(normalizedSlots[idx]?.id || '');
        }}
        onSelectSound={setPendingSoundId}
        onConfirmAdd={(sid) => {
          if (sid && onAssignMixSlot) {
            onAssignMixSlot(editingSlotIndex, sid);
          }
          setEditingSlotIndex(null);
          setPendingSoundId('');
        }}
        onBack={() => setEditingSlotIndex(null)}
        t={t}
        dir={direction}
      />
    );
  }

  return (
    <AudioLabMixerSurface
      screenId={localizedOwned.length === 0 ? '102-audio-lab-empty' : '101-audio-lab'}
      kickerText={localizedOwned.length === 0 ? t('audioLab.kickerNothingOwned') : t('audioLab.title')}
      currentSound={activeObj}
      volume={audioVolume}
      playbackMode={audioMode}
      loopMinutes={audioLoopDuration}
      ownedSounds={localizedOwned}
      mixSlots={normalizedSlots}
      mixName={mixBuilderName}
      topRightActionLabel={customMixes.length > 0 ? t('audioLab.savedMixesTitle') : ''}
      onTopRightAction={() => setSubView('mixes')}
      onStopAudio={onStopAudio}
      onVolumeChange={onVolumeChange}
      onModeChange={onModeChange}
      onLoopMinutesChange={onLoopMinutesChange}
      onToggleOwnedSound={(s) => onSelectOwnedSound && onSelectOwnedSound(s.raw)}
      onSlotClick={(idx) => {
        setEditingSlotIndex(idx);
        setPendingSoundId(normalizedSlots[idx]?.id || '');
      }}
      onMixNameChange={onMixNameChange}
      onSaveAndPlay={onSaveCustomMix}
      onAddSlotShortcut={() => {
        const firstEmpty = normalizedSlots.findIndex((s) => !s);
        setEditingSlotIndex(firstEmpty >= 0 ? firstEmpty : 0);
        setPendingSoundId('');
      }}
      t={t}
      tp={tp}
      dir={direction}
    />
  );
}
