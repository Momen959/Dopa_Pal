import React, { useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './Habits.css';

const DAY_KEYS = [
  'habits.dayMon',
  'habits.dayTue',
  'habits.dayWed',
  'habits.dayThu',
  'habits.dayFri',
  'habits.daySat',
  'habits.daySun',
];

const LOCAL_HABITS_KEY = 'dopapal_habits_v1';

/**
 * Resolves localized state badge text & visual tone (lavender active vs soft neutral).
 */
function resolveStateBadge(state, t) {
  switch (state) {
    case 'done_today':
      return { label: t('habits.stateDoneToday'), neutral: false };
    case 'smallest':
      return { label: t('habits.stateSmallest'), neutral: false };
    case 'period_ended':
      return { label: t('habits.statePeriodEnded'), neutral: true };
    case 'paused':
      return { label: t('habits.statePaused'), neutral: true };
    case 'not_yet':
    default:
      return { label: t('habits.stateNotYet'), neutral: true };
  }
}

/**
 * 92-habits-b — All habits list with 14-day dot array, period count pill,
 * and current state pill (never a streak chain).
 */
export function HabitsListSurface({
  habits = [],
  onNewHabit,
  onSelectHabit,
  t,
  dir,
}) {
  return (
    <div className="dp-hab-page" dir={dir} data-screen="92-habits">
      <header className="dp-hab-header">
        <div className="dp-hab-header-copy">
          <span className="dp-hab-kicker">{t('habits.kicker')}</span>
          <h1 className="dp-hab-title">{t('habits.allTitle')}</h1>
          <p className="dp-hab-sub">{t('habits.allSub')}</p>
        </div>
        <button
          type="button"
          className="dp-hab-btn-primary"
          onClick={onNewHabit}
        >
          {t('habits.newHabitBtn')}
        </button>
      </header>

      {habits.length === 0 ? (
        <section className="dp-hab-empty-card" aria-live="polite">
          <p className="dp-hab-empty-text">{t('habits.emptyList')}</p>
        </section>
      ) : (
        <>
          <div className="dp-hab-table-head" aria-hidden="true">
            <span className="dp-hab-col-label">{t('habits.colHabit')}</span>
            <span className="dp-hab-col-label dp-hab-col-label--dots">
              <span>{t('habits.colLast14')}</span>
              <span className="dp-hab-col-legend">{t('habits.legendFilled')}</span>
            </span>
            <span className="dp-hab-col-label">{t('habits.colCount')}</span>
            <span className="dp-hab-col-label dp-hab-col-label--end">{t('habits.colState')}</span>
          </div>

          <div className="dp-hab-list" role="list">
            {habits.map((h) => {
              const dots = Array.isArray(h.last14) ? h.last14.slice(0, 14) : Array(14).fill(false);
              while (dots.length < 14) dots.push(false);
              const badge = resolveStateBadge(h.state, t);
              const countLabel = h.countLabel || t('habits.countOfWeek', {
                done: h.doneCount ?? 0,
                target: h.targetCount ?? 7,
              });

              return (
                <button
                  key={h.id}
                  type="button"
                  role="listitem"
                  className="dp-hab-row"
                  onClick={() => onSelectHabit && onSelectHabit(h)}
                >
                  <div className="dp-hab-row-info">
                    <span className="dp-hab-row-name" dir="auto">{h.name}</span>
                    {h.cadence ? (
                      <span className="dp-hab-row-cadence" dir="auto">{h.cadence}</span>
                    ) : null}
                    {h.quote ? (
                      <span className="dp-hab-row-quote" dir="auto">{h.quote}</span>
                    ) : null}
                  </div>

                  <div className="dp-hab-dots" aria-label={t('habits.colLast14')}>
                    {dots.map((filled, idx) => (
                      <span
                        key={idx}
                        className={`dp-hab-dot${filled ? ' is-filled' : ''}`}
                      />
                    ))}
                  </div>

                  <span className="dp-hab-pill" dir="auto">{countLabel}</span>

                  <div className="dp-hab-state-cell">
                    <span className={`dp-hab-pill${badge.neutral ? ' dp-hab-pill--neutral' : ''}`}>
                      {badge.label}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

/**
 * 93-new-habit-{empty,cue,invalid,parsed,sticker}-b — Unified New Habit form
 * covering all five creation states.
 */
export function NewHabitFormSurface({
  screenId = '93-new-habit-empty',
  sentence = '',
  objectText = '',
  reasonText = '',
  reasonError = '',
  cadenceText = '',
  selectedDays = [],
  cueText = '',
  stickerName = '',
  onSentenceChange,
  onObjectChange,
  onReasonChange,
  onCadenceChange,
  onToggleDay,
  onCueChange,
  onScanSticker,
  onSubmit,
  onBack,
  t,
  dir,
}) {
  const handleFormSubmit = (e) => {
    e.preventDefault();
    if (onSubmit) onSubmit();
  };

  return (
    <div className="dp-hab-page" dir={dir} data-screen={screenId}>
      <header className="dp-hab-header">
        <div className="dp-hab-header-copy">
          <span className="dp-hab-kicker">{t('habits.kicker')}</span>
          <h1 className="dp-hab-title">{t('habits.newTitle')}</h1>
          <p className="dp-hab-sub">{t('habits.newSub')}</p>
        </div>
        {onBack ? (
          <button
            type="button"
            className="dp-hab-top-link"
            onClick={onBack}
          >
            {t('habits.backToHabits')}
          </button>
        ) : null}
      </header>

      <form className="dp-hab-form-card" onSubmit={handleFormSubmit} noValidate>
        <div className="dp-hab-field">
          <label className="dp-hab-label" htmlFor="dp-hab-sentence">
            {t('habits.fieldOneSentence')}
          </label>
          <input
            id="dp-hab-sentence"
            type="text"
            className="dp-hab-sentence-input"
            value={sentence}
            placeholder={t('habits.placeholderOneSentence')}
            onChange={(e) => onSentenceChange && onSentenceChange(e.target.value)}
          />
        </div>

        <div className="dp-hab-field-grid">
          <div className="dp-hab-field">
            <label className="dp-hab-label" htmlFor="dp-hab-object">
              {t('habits.fieldObject')}
            </label>
            <input
              id="dp-hab-object"
              type="text"
              className="dp-hab-input"
              value={objectText}
              placeholder={t('habits.placeholderObject')}
              onChange={(e) => onObjectChange && onObjectChange(e.target.value)}
            />
          </div>

          <div className="dp-hab-field">
            <label className="dp-hab-label" htmlFor="dp-hab-reason">
              {t('habits.fieldReason')}
            </label>
            <input
              id="dp-hab-reason"
              type="text"
              className={`dp-hab-input${reasonError ? ' dp-hab-input--invalid' : ''}`}
              value={reasonText}
              placeholder={t('habits.placeholderReason')}
              aria-invalid={Boolean(reasonError)}
              onChange={(e) => onReasonChange && onReasonChange(e.target.value)}
            />
            {reasonError ? (
              <p className="dp-hab-field-error" role="alert">{reasonError}</p>
            ) : null}
          </div>
        </div>

        <div className="dp-hab-field-grid">
          <div className="dp-hab-field">
            <label className="dp-hab-label" htmlFor="dp-hab-cadence">
              {t('habits.fieldCadence')}
            </label>
            <input
              id="dp-hab-cadence"
              type="text"
              className="dp-hab-input"
              value={cadenceText}
              placeholder={t('habits.placeholderCadence')}
              onChange={(e) => onCadenceChange && onCadenceChange(e.target.value)}
            />
          </div>

          <div className="dp-hab-field">
            <span className="dp-hab-label">{t('habits.fieldDays')}</span>
            <div className="dp-hab-days-row" role="group" aria-label={t('habits.fieldDays')}>
              {DAY_KEYS.map((key, idx) => {
                const active = selectedDays.includes(idx);
                return (
                  <button
                    key={key}
                    type="button"
                    className={`dp-hab-day-chip${active ? ' is-selected' : ''}`}
                    aria-pressed={active}
                    onClick={() => onToggleDay && onToggleDay(idx)}
                  >
                    {t(key)}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="dp-hab-field-grid">
          <div className="dp-hab-field">
            <label className="dp-hab-label" htmlFor="dp-hab-cue">
              {t('habits.fieldCue')}
            </label>
            <input
              id="dp-hab-cue"
              type="text"
              className="dp-hab-input"
              value={cueText}
              placeholder={t('habits.placeholderCue')}
              onChange={(e) => onCueChange && onCueChange(e.target.value)}
            />
          </div>

          <div className="dp-hab-field">
            <span className="dp-hab-label">{t('habits.fieldSticker')}</span>
            {stickerName ? (
              <div className="dp-hab-sticker-scanned">
                <span className="dp-hab-sticker-scanned-main">
                  <span className="dp-hab-sticker-swatch" aria-hidden="true" />
                  <span className="dp-hab-sticker-name" dir="auto">{stickerName}</span>
                </span>
                <span className="dp-hab-sticker-status">{t('habits.stickerScanned')}</span>
              </div>
            ) : (
              <button
                type="button"
                className="dp-hab-sticker-btn"
                onClick={onScanSticker}
              >
                {t('habits.scanSticker')}
              </button>
            )}
          </div>
        </div>

        <div className="dp-hab-form-foot">
          <button type="submit" className="dp-hab-btn-primary">
            {t('habits.createHabitBtn')}
          </button>
          <div className="dp-hab-foot-notes">
            <p className="dp-hab-foot-note">{t('habits.createHint1')}</p>
            <p className="dp-hab-foot-note">{t('habits.createHint2')}</p>
          </div>
        </div>
      </form>
    </div>
  );
}

/**
 * Lightweight client-only one-sentence parser for live habit creation (Rule 4: no backend call).
 */
function parseHabitSentence(raw) {
  const clean = String(raw || '').trim();
  if (!clean) return { object: '', reason: '', cadence: '' };
  const becauseMatch = clean.match(/\b(?:because|عشان|weil|porque|parce que)\b\s*(.+)$/i);
  const reason = becauseMatch ? becauseMatch[1].replace(/[.!?؟]+$/, '').trim() : '';
  const beforeReason = becauseMatch ? clean.slice(0, becauseMatch.index).trim() : clean;
  const cadenceMatch = beforeReason.match(/\b(daily|every day|twice a week|once a day|\d+\s*(?:x|×|times)\s*a\s*week)\b/i);
  const cadence = cadenceMatch ? cadenceMatch[1].trim() : '';
  const objPart = cadenceMatch
    ? beforeReason.slice(0, cadenceMatch.index).replace(/[,\-–]+$/, '').trim()
    : beforeReason.replace(/[.!?؟]+$/, '').trim();
  return { object: objPart, reason, cadence };
}

/**
 * Live Habits container wired into Dashboard.jsx (`tab === 'habits'`).
 * Stores locally created habits in localStorage with zero un-spec'd API calls (Rule 4).
 */
export default function HabitsView() {
  const { t, direction } = useLanguage();
  const [mode, setMode] = useState('list'); // 'list' | 'new'
  const [habits, setHabits] = useState(() => {
    try {
      const saved = localStorage.getItem(LOCAL_HABITS_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch {
      // ignore storage errors
    }
    return [];
  });

  const [sentence, setSentence] = useState('');
  const [objectText, setObjectText] = useState('');
  const [reasonText, setReasonText] = useState('');
  const [reasonError, setReasonError] = useState('');
  const [cadenceText, setCadenceText] = useState('');
  const [selectedDays, setSelectedDays] = useState([]);
  const [cueText, setCueText] = useState('');
  const [stickerName, setStickerName] = useState('');

  const persistHabits = (next) => {
    setHabits(next);
    try {
      localStorage.setItem(LOCAL_HABITS_KEY, JSON.stringify(next));
    } catch {
      // ignore storage quota
    }
  };

  const resetForm = () => {
    setSentence('');
    setObjectText('');
    setReasonText('');
    setReasonError('');
    setCadenceText('');
    setSelectedDays([]);
    setCueText('');
    setStickerName('');
  };

  const handleSentenceChange = (val) => {
    setSentence(val);
    const parsed = parseHabitSentence(val);
    if (parsed.object) setObjectText(parsed.object);
    if (parsed.reason) {
      setReasonText(parsed.reason);
      setReasonError('');
    }
    if (parsed.cadence) setCadenceText(parsed.cadence);
  };

  const handleToggleDay = (idx) => {
    setSelectedDays((prev) =>
      prev.includes(idx) ? prev.filter((d) => d !== idx) : [...prev, idx].sort()
    );
  };

  const handleCreate = () => {
    if (!reasonText.trim()) {
      setReasonError(t('habits.errorReasonMissing'));
      return;
    }
    const name = objectText.trim() || sentence.trim();
    if (!name) return;
    const target = selectedDays.length > 0 ? selectedDays.length : 7;
    const entry = {
      id: `hab-${Date.now()}`,
      name,
      cadence: cadenceText.trim(),
      quote: reasonText.trim(),
      cue: cueText.trim(),
      sticker: stickerName,
      last14: Array(14).fill(false),
      doneCount: 0,
      targetCount: target,
      state: 'not_yet',
    };
    persistHabits([entry, ...habits]);
    resetForm();
    setMode('list');
  };

  if (mode === 'new') {
    const screenId = reasonError
      ? '93-new-habit-invalid'
      : stickerName
        ? '93-new-habit-sticker'
        : cueText.trim()
          ? '93-new-habit-cue'
          : objectText.trim() && reasonText.trim()
            ? '93-new-habit-parsed'
            : '93-new-habit-empty';

    return (
      <NewHabitFormSurface
        screenId={screenId}
        sentence={sentence}
        objectText={objectText}
        reasonText={reasonText}
        reasonError={reasonError}
        cadenceText={cadenceText}
        selectedDays={selectedDays}
        cueText={cueText}
        stickerName={stickerName}
        onSentenceChange={handleSentenceChange}
        onObjectChange={setObjectText}
        onReasonChange={(val) => {
          setReasonText(val);
          if (val.trim()) setReasonError('');
        }}
        onCadenceChange={setCadenceText}
        onToggleDay={handleToggleDay}
        onCueChange={setCueText}
        onScanSticker={() => setStickerName(stickerName ? '' : 'tag')}
        onSubmit={handleCreate}
        onBack={() => setMode('list')}
        t={t}
        dir={direction}
      />
    );
  }

  return (
    <HabitsListSurface
      habits={habits}
      onNewHabit={() => {
        resetForm();
        setMode('new');
      }}
      onSelectHabit={() => {}}
      t={t}
      dir={direction}
    />
  );
}
