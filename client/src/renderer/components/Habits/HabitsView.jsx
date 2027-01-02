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
 * Isolates LTR colon-delimited timer values (e.g. "1:10") inside RTL text.
 */
function isolateLtr(value) {
  return `\u2066${String(value)}\u2069`;
}

/**
 * 94-habit-{cue,doing,after,smallest}-b — Unified three-beat Habit card
 * covering all four live execution states.
 */
export function HabitBeatSurface({
  variant = 'cue', // 'cue' | 'doing' | 'after' | 'smallest'
  habitName = '',
  metaText = '',
  beforeText = '',
  doingText = '',
  afterText = '',
  timerText = '1:10',
  feelValue = '',
  onFeelChange,
  onPrimaryAction,
  onSecondaryAction,
  onBack,
  t,
  dir,
}) {
  const isCue = variant === 'cue';
  const isDoing = variant === 'doing';
  const isAfter = variant === 'after';
  const isSmallest = variant === 'smallest';

  const screenAttr =
    isAfter ? '94-habit-after'
      : isDoing ? '94-habit-doing'
        : isSmallest ? '94-habit-smallest'
          : '94-habit-cue';

  const pageTitle = isAfter
    ? t('habits.afterBeatTitle')
    : isSmallest
      ? t('habits.atItsCueTitle')
      : t('habits.atTheCueTitle');

  const pageSub = isAfter ? t('habits.afterSub') : t('habits.cueSub');

  const activeBeat = isAfter ? 'after' : (isDoing || isSmallest) ? 'doing' : null;

  return (
    <div className="dp-hab-page" dir={dir} data-screen={screenAttr}>
      <header className="dp-hab-header">
        <div className="dp-hab-header-copy">
          <span className="dp-hab-kicker">{t('habits.kicker')}</span>
          <h1 className="dp-hab-title">{pageTitle}</h1>
          <p className="dp-hab-sub">{pageSub}</p>
        </div>
        {onBack ? (
          <button type="button" className="dp-hab-top-link" onClick={onBack}>
            {t('habits.backToHabits')}
          </button>
        ) : null}
      </header>

      <section className="dp-hab-beat-card" aria-label={habitName}>
        <div className="dp-hab-beat-head">
          <div className="dp-hab-beat-head-copy">
            <h2 className="dp-hab-card-heading" dir="auto">{habitName}</h2>
            {metaText ? <p className="dp-hab-card-meta" dir="auto">{metaText}</p> : null}
          </div>
          {isSmallest ? (
            <span className="dp-hab-pill">{t('habits.smallestBadge')}</span>
          ) : null}
        </div>

        <div className="dp-hab-beats-stack">
          <div className={`dp-hab-beat-row${activeBeat === 'before' ? ' dp-hab-beat-row--active' : ''}`}>
            <div className="dp-hab-beat-copy">
              <span className="dp-hab-beat-kicker">{t('habits.beatBefore')}</span>
              <p className="dp-hab-beat-text" dir="auto">{beforeText}</p>
            </div>
          </div>

          <div className={`dp-hab-beat-row${activeBeat === 'doing' ? ' dp-hab-beat-row--active' : ''}`}>
            <div className="dp-hab-beat-copy">
              <span className="dp-hab-beat-kicker">{t('habits.beatDoing')}</span>
              <p className="dp-hab-beat-text" dir="auto">{doingText}</p>
            </div>
            {isDoing && timerText ? (
              <span className="dp-hab-timer-pill">{isolateLtr(timerText)}</span>
            ) : null}
          </div>

          <div className={`dp-hab-beat-row${activeBeat === 'after' ? ' dp-hab-beat-row--active' : ''}`}>
            <div className="dp-hab-beat-copy">
              <span className="dp-hab-beat-kicker">{t('habits.beatAfter')}</span>
              <p className="dp-hab-beat-text" dir="auto">{afterText}</p>
            </div>
          </div>
        </div>

        {isSmallest ? (
          <p className="dp-hab-smallest-note">{t('habits.smallestEarnNote')}</p>
        ) : null}

        {isAfter ? (
          <>
            <div className="dp-hab-field">
              <label className="dp-hab-label" htmlFor="dp-hab-feel">
                {t('habits.howDidItFeel')}
              </label>
              <input
                id="dp-hab-feel"
                type="text"
                className="dp-hab-input"
                value={feelValue}
                placeholder={t('habits.howDidItFeelPlaceholder')}
                onChange={(e) => onFeelChange && onFeelChange(e.target.value)}
              />
            </div>

            <div className="dp-hab-beat-actions">
              <button
                type="button"
                className="dp-hab-btn-primary"
                onClick={onPrimaryAction}
              >
                {t('habits.keepWordsBtn')}
              </button>
              <p className="dp-hab-foot-note">{t('habits.keepWordsHint')}</p>
            </div>
          </>
        ) : (
          <div className="dp-hab-beat-actions">
            <button
              type="button"
              className="dp-hab-btn-primary"
              onClick={onPrimaryAction}
            >
              {isCue ? t('habits.startTwoMinBtn') : t('habits.doneBtn')}
            </button>
            <button
              type="button"
              className="dp-hab-btn-ghost"
              onClick={onSecondaryAction}
            >
              {isDoing ? t('habits.stopTimerBtn') : t('habits.notNowBtn')}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

const PERIOD_PLAN_OPTIONS = [
  { id: 'same_cue', labelKey: 'habits.optSameCue' },
  { id: 'smaller_version', labelKey: 'habits.optSmallerVersion' },
  { id: 'pause_habit', labelKey: 'habits.optPauseHabit' },
  { id: 'move_cue', labelKey: 'habits.optMoveCue' },
];

/**
 * 96-period-end-b — End-of-period gentle review and single-change plan selector.
 */
export function HabitPeriodEndSurface({
  doneCount = 3,
  targetCount = 5,
  habitSummary = '',
  selectedOption = 'smaller_version',
  onSelectOption,
  onSavePlan,
  onBack,
  t,
  dir,
}) {
  return (
    <div className="dp-hab-page" dir={dir} data-screen="96-period-end">
      <header className="dp-hab-header">
        <div className="dp-hab-header-copy">
          <span className="dp-hab-kicker">{t('habits.kicker')}</span>
          <h1 className="dp-hab-title">{t('habits.periodEndTitle')}</h1>
          <p className="dp-hab-sub">{t('habits.periodEndSub')}</p>
        </div>
        {onBack ? (
          <button type="button" className="dp-hab-top-link" onClick={onBack}>
            {t('habits.backToHabits')}
          </button>
        ) : null}
      </header>

      <section className="dp-hab-beat-card" aria-label={t('habits.periodEndTitle')}>
        <div className="dp-hab-period-summary">
          <span className="dp-hab-label">{t('habits.weekEnded')}</span>
          <h2 className="dp-hab-period-count">
            {t('habits.periodCountOf', { done: doneCount, target: targetCount })}
          </h2>
          {habitSummary ? (
            <p className="dp-hab-card-meta" dir="auto">{habitSummary}</p>
          ) : null}
          <p className="dp-hab-period-reassure">{t('habits.shortWeekNote')}</p>
        </div>

        <div className="dp-hab-hairline" />

        <div className="dp-hab-field">
          <span className="dp-hab-label">{t('habits.whatChangesNext')}</span>
          <div className="dp-hab-plan-list" role="radiogroup" aria-label={t('habits.whatChangesNext')}>
            {PERIOD_PLAN_OPTIONS.map((opt) => {
              const selected = selectedOption === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  className={`dp-hab-plan-opt${selected ? ' is-selected' : ''}`}
                  onClick={() => onSelectOption && onSelectOption(opt.id)}
                >
                  <span className="dp-hab-plan-radio" aria-hidden="true">
                    {selected ? <span className="dp-hab-plan-radio-dot" /> : null}
                  </span>
                  <span>{t(opt.labelKey)}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="dp-hab-beat-actions">
          <button
            type="button"
            className="dp-hab-btn-primary"
            onClick={onSavePlan}
          >
            {t('habits.savePlanBtn')}
          </button>
          <p className="dp-hab-foot-note">{t('habits.savePlanHint')}</p>
        </div>
      </section>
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
  const [mode, setMode] = useState('list'); // 'list' | 'new' | 'beat' | 'period_end'
  const [activeHabitId, setActiveHabitId] = useState(null);
  const [beatStage, setBeatStage] = useState('cue'); // 'cue' | 'doing' | 'after' | 'smallest'
  const [feelNote, setFeelNote] = useState('');
  const [periodOption, setPeriodOption] = useState('smaller_version');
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

  const activeHabit = habits.find((h) => h.id === activeHabitId) || null;

  if (mode === 'beat' && activeHabit) {
    return (
      <HabitBeatSurface
        variant={beatStage}
        habitName={activeHabit.name}
        metaText={activeHabit.cadence || activeHabit.quote || ''}
        beforeText={activeHabit.cue || t('habits.placeholderCue')}
        doingText={activeHabit.quote || activeHabit.name}
        afterText={t('habits.howDidItFeelPlaceholder')}
        timerText="2:00"
        feelValue={feelNote}
        onFeelChange={setFeelNote}
        onPrimaryAction={() => {
          if (beatStage === 'cue') {
            setBeatStage('doing');
          } else if (beatStage === 'doing' || beatStage === 'smallest') {
            setBeatStage('after');
          } else {
            const next = habits.map((h) =>
              h.id === activeHabit.id
                ? {
                    ...h,
                    doneCount: (h.doneCount || 0) + 1,
                    state: 'done_today',
                    last14: [...(h.last14 || Array(14).fill(false)).slice(1), true],
                    lastFeel: feelNote.trim(),
                  }
                : h
            );
            persistHabits(next);
            setFeelNote('');
            setMode('list');
          }
        }}
        onSecondaryAction={() => setMode('list')}
        onBack={() => setMode('list')}
        t={t}
        dir={direction}
      />
    );
  }

  if (mode === 'period_end' && activeHabit) {
    return (
      <HabitPeriodEndSurface
        doneCount={activeHabit.doneCount ?? 0}
        targetCount={activeHabit.targetCount ?? 5}
        habitSummary={activeHabit.cadence ? `${activeHabit.name}, ${activeHabit.cadence}` : activeHabit.name}
        selectedOption={periodOption}
        onSelectOption={setPeriodOption}
        onSavePlan={() => {
          const next = habits.map((h) =>
            h.id === activeHabit.id
              ? {
                  ...h,
                  state: periodOption === 'pause_habit'
                    ? 'paused'
                    : periodOption === 'smaller_version'
                      ? 'smallest'
                      : 'not_yet',
                }
              : h
          );
          persistHabits(next);
          setMode('list');
        }}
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
      onSelectHabit={(habit) => {
        setActiveHabitId(habit.id);
        if (habit.state === 'period_ended') {
          setPeriodOption('smaller_version');
          setMode('period_end');
        } else {
          setBeatStage(habit.state === 'smallest' ? 'smallest' : 'cue');
          setFeelNote('');
          setMode('beat');
        }
      }}
      t={t}
      dir={direction}
    />
  );
}
