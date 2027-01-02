import React, { useMemo, useState } from 'react';
import { useLanguage } from '../../contexts/LanguageContext';
import './Calendar.css';

const WEEKDAY_KEYS = [
  'habits.dayMon',
  'habits.dayTue',
  'habits.dayWed',
  'habits.dayThu',
  'habits.dayFri',
  'habits.daySat',
  'habits.daySun',
];

/**
 * Isolates LTR time strings & ranges (e.g. "09:00", "10:00 – 11:00") so RTL
 * bidi layout never flips hours/minutes or start/end bounds.
 */
function isolateLtr(value) {
  return `\u2066\u200E${String(value)}\u200E\u2069`;
}

function CalendarViewSwitcher({ activeView, onSelectView, soft = false, t }) {
  const tabs = [
    { id: 'day', label: t('calendar.tabDay') },
    { id: 'week', label: t('calendar.tabWeek') },
    { id: 'month', label: t('calendar.tabMonth') },
  ];
  return (
    <div className="dp-cal-switcher" role="tablist" aria-label={t('calendar.kicker')}>
      {tabs.map((tab) => {
        const active = activeView === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={active}
            data-cal-tab={tab.id}
            className={`dp-cal-seg-btn${soft ? ' dp-cal-seg-btn--soft' : ''}${active ? ' is-active' : ''}`}
            onClick={() => onSelectView && onSelectView(tab.id)}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * 97-calendar-day-b — Day timeline (09:00–14:00) with planned blocks, fixed events,
 * break slots, and the right-side "does not fit" overflow decision card.
 */
export function CalendarDaySurface({
  dateTitle = 'Wednesday, 30 December',
  hours = ['09:00', '10:00', '11:00', '12:00', '13:00', '14:00'],
  blocks = [],
  overflowDuration = '1h 20m',
  overflowCutoff = '18:00',
  overflowMoved = false,
  onMoveOverflow,
  onSelectBlock,
  onSelectView,
  t,
  dir,
}) {
  const HOUR_H = 68;
  const START_MIN = 9 * 60;

  return (
    <div className="dp-cal-page" dir={dir} data-screen="97-calendar-day">
      <header className="dp-cal-header">
        <div className="dp-cal-header-copy">
          <span className="dp-cal-kicker">{t('calendar.kicker')}</span>
          <h1 className="dp-cal-title" dir="auto">{dateTitle}</h1>
          <p className="dp-cal-sub">{t('calendar.daySub')}</p>
        </div>
      </header>

      <div className="dp-cal-switcher-bar">
        <CalendarViewSwitcher activeView="day" onSelectView={onSelectView} soft t={t} />
      </div>

      <div className="dp-cal-day-grid">
        <div className="dp-cal-timeline">
          {hours.map((hr) => (
            <div key={hr} className="dp-cal-hour-row">
              <span className="dp-cal-hour-label">{isolateLtr(hr)}</span>
              <div className="dp-cal-hour-line" />
            </div>
          ))}

          <div className="dp-cal-blocks-layer">
            {blocks.map((blk) => {
              const topPx = Math.max(0, ((blk.startMin - START_MIN) / 60) * HOUR_H);
              const rawH = ((blk.durationMin || 30) / 60) * HOUR_H;
              const heightPx = blk.kind === 'fixed' ? Math.max(22, rawH) : Math.max(30, rawH - 3);
              const variantClass =
                blk.kind === 'fixed'
                  ? ' dp-cal-day-block--fixed'
                  : blk.kind === 'break'
                    ? ' dp-cal-day-block--break'
                    : '';
              return (
                <button
                  key={blk.id}
                  type="button"
                  data-cal-block={blk.id}
                  className={`dp-cal-day-block${variantClass}`}
                  style={{ top: `${topPx}px`, height: `${heightPx}px` }}
                  onClick={() => onSelectBlock && onSelectBlock(blk)}
                >
                  <span dir="auto">{blk.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {overflowDuration ? (
          <aside className="dp-cal-overflow-card" aria-label={t('calendar.overflowTitle', { duration: overflowDuration })}>
            <h2 className="dp-cal-overflow-title">
              {overflowMoved
                ? t('calendar.movedToTomorrow')
                : t('calendar.overflowTitle', { duration: overflowDuration })}
            </h2>
            <p className="dp-cal-overflow-body">
              {t('calendar.overflowBody', { cutoff: isolateLtr(overflowCutoff) })}
            </p>
            <button
              type="button"
              className="dp-cal-btn-primary"
              data-cal-action="move-tomorrow"
              onClick={onMoveOverflow}
            >
              {t('calendar.moveToTomorrow')}
            </button>
          </aside>
        ) : null}
      </div>

      <p className="dp-cal-foot-note">{t('calendar.dayFootNote')}</p>
    </div>
  );
}

/**
 * 98-calendar-week-b — Seven-day shared-axis weekly block layout.
 */
export function CalendarWeekSurface({
  days = [],
  onSelectDay,
  onSelectView,
  t,
  dir,
}) {
  const START_MIN = 8.5 * 60;
  const SPAN_MIN = 9 * 60; // 08:30 to 17:30
  const ticks = [
    { label: '09:00', pct: ((9 * 60 - START_MIN) / SPAN_MIN) * 100 },
    { label: '12:00', pct: ((12 * 60 - START_MIN) / SPAN_MIN) * 100 },
    { label: '15:00', pct: ((15 * 60 - START_MIN) / SPAN_MIN) * 100 },
  ];
  const gridlines = [16, 36, 56, 76];

  return (
    <div className="dp-cal-page" dir={dir} data-screen="98-calendar-week">
      <header className="dp-cal-header">
        <div className="dp-cal-header-copy">
          <span className="dp-cal-kicker">{t('calendar.kicker')}</span>
          <h1 className="dp-cal-title">{t('calendar.weekTitle')}</h1>
          <p className="dp-cal-sub">{t('calendar.weekSub')}</p>
        </div>
      </header>

      <div className="dp-cal-switcher-bar">
        <CalendarViewSwitcher activeView="week" onSelectView={onSelectView} soft t={t} />
      </div>

      <div className="dp-cal-week-wrap">
        <div className="dp-cal-week-axis" aria-hidden="true">
          {ticks.map((tk) => (
            <span
              key={tk.label}
              className="dp-cal-week-axis-tick"
              style={{ top: `${tk.pct + 11}%` }}
            >
              {isolateLtr(tk.label)}
            </span>
          ))}
        </div>

        {days.map((d) => (
          <button
            key={d.id}
            type="button"
            data-cal-day={d.id}
            className={`dp-cal-week-col${d.isToday ? ' is-today' : ''}`}
            onClick={() => onSelectDay && onSelectDay(d)}
          >
            <div className="dp-cal-week-col-head" dir="auto">{d.label}</div>
            <div className="dp-cal-week-col-body">
              {gridlines.map((gl) => (
                <span key={gl} className="dp-cal-week-gridline" style={{ top: `${gl}%` }} />
              ))}
              {(d.blocks || []).map((b, idx) => (
                <span
                  key={idx}
                  className="dp-cal-week-block"
                  style={{ top: `${b.topPct}%`, height: `${b.heightPct}%` }}
                />
              ))}
            </div>
          </button>
        ))}
      </div>

      <p className="dp-cal-foot-note">{t('calendar.weekFootNote')}</p>
    </div>
  );
}

/**
 * 99-calendar-month-b — Load-at-a-glance monthly dot grid (no text in cells,
 * at most one load dot per day, clay outline marking today).
 */
export function CalendarMonthSurface({
  monthTitle = 'December 2026',
  todayLabel = 'Wednesday, 30 December',
  cells = [],
  onSelectCell,
  onSelectView,
  t,
  dir,
}) {
  return (
    <div className="dp-cal-page" dir={dir} data-screen="99-calendar-month">
      <header className="dp-cal-header">
        <div className="dp-cal-header-copy">
          <span className="dp-cal-kicker">{t('calendar.kicker')}</span>
          <h1 className="dp-cal-title" dir="auto">{monthTitle}</h1>
          <p className="dp-cal-sub">{t('calendar.monthSub')}</p>
          <p className="dp-cal-today-sub" dir="auto">
            {t('calendar.monthTodayLabel', { date: todayLabel })}
          </p>
        </div>
      </header>

      <div className="dp-cal-switcher-bar">
        <CalendarViewSwitcher activeView="month" onSelectView={onSelectView} soft t={t} />
      </div>

      <div className="dp-cal-month-head-row" aria-hidden="true">
        {WEEKDAY_KEYS.map((key) => (
          <span key={key} className="dp-cal-month-wd">{t(key)}</span>
        ))}
      </div>

      <div className="dp-cal-month-grid" role="grid" aria-label={monthTitle}>
        {cells.map((cell) => (
          <button
            key={cell.id}
            type="button"
            data-cal-cell={cell.id}
            className={`dp-cal-month-cell${cell.isToday ? ' is-today' : ''}`}
            aria-label={cell.ariaLabel || String(cell.id)}
            onClick={() => onSelectCell && onSelectCell(cell)}
          >
            {cell.load ? (
              <span className={`dp-cal-load-dot dp-cal-load-dot--${cell.load}`} />
            ) : null}
          </button>
        ))}
      </div>

      <p className="dp-cal-foot-note">{t('calendar.monthFootNote')}</p>
    </div>
  );
}

/**
 * 100-calendar-collision-b (collisionKind='fixed') &
 * 100-calendar-collision-blocks-b (collisionKind='blocks') —
 * Layered day-timeline frame with overlapping decision card.
 */
export function CalendarCollisionSurface({
  collisionKind = 'fixed', // 'fixed' | 'blocks'
  dateEyebrow = 'Tuesday 10 March',
  primaryItem = { name: 'Deep work', range: '10:00 – 11:00' },
  secondaryItem = { name: 'Stand-up', range: '10:30 – 10:45' },
  overlapWindow = '10:30 to 10:45',
  onMovePrimary,
  onSecondaryAction,
  onDismiss,
  onSelectView,
  t,
  dir,
}) {
  const isBlocks = collisionKind === 'blocks';
  const screenAttr = isBlocks ? '100-calendar-collision-blocks' : '100-calendar-collision';
  const hours = ['09:00', '10:00', '11:00', '12:00', '13:00'];

  return (
    <div className="dp-cal-page" dir={dir} data-screen={screenAttr}>
      <header className="dp-cal-header">
        <div className="dp-cal-header-copy">
          <span className="dp-cal-kicker">{t('calendar.kickerCollision')}</span>
          <h1 className="dp-cal-title">
            {isBlocks ? t('calendar.collisionBlocksTitle') : t('calendar.collisionFixedTitle')}
          </h1>
          <p className="dp-cal-sub">
            {isBlocks ? t('calendar.collisionBlocksSub') : t('calendar.collisionFixedSub')}
          </p>
        </div>
      </header>

      <div className="dp-cal-collision-stage">
        <section className="dp-cal-collision-day-card" aria-label={dateEyebrow}>
          <div className="dp-cal-collision-day-head">
            <span className="dp-cal-collision-date" dir="auto">{dateEyebrow}</span>
            <CalendarViewSwitcher activeView="day" onSelectView={onSelectView} t={t} />
          </div>

          <div className="dp-cal-collision-timeline">
            {hours.map((hr) => (
              <div key={hr} className="dp-cal-hour-row">
                <span className="dp-cal-hour-label">{isolateLtr(hr)}</span>
                <div className="dp-cal-hour-line" />
              </div>
            ))}

            <div className="dp-cal-blocks-layer">
              <div
                className="dp-cal-collision-block-primary"
                style={{ top: '60px', height: '58px' }}
              >
                <span dir="auto">{primaryItem.name} <bdi dir="ltr">{primaryItem.range}</bdi></span>
              </div>
              <div
                className={`dp-cal-collision-block-overlap${isBlocks ? ' dp-cal-collision-block-overlap--tall' : ''}`}
                style={isBlocks ? { top: '80px', height: '30px' } : { top: '88px', height: '22px' }}
              >
                <span dir="auto">{secondaryItem.name} <bdi dir="ltr">{secondaryItem.range}</bdi></span>
              </div>
            </div>
          </div>

          <p className="dp-cal-foot-note">
            {isBlocks ? t('calendar.collisionBlocksFoot') : t('calendar.collisionFixedFoot')}
          </p>
        </section>

        <aside className="dp-cal-collision-sheet" aria-label={t('calendar.whatCollides')}>
          <span className="dp-cal-sheet-eyebrow">{t('calendar.whatCollides')}</span>

          <div className="dp-cal-collide-row">
            <span className="dp-cal-collide-name" dir="auto">{primaryItem.name}</span>
            <span className="dp-cal-collide-time">{isolateLtr(primaryItem.range)}</span>
          </div>

          <div className="dp-cal-hairline" />

          <div className="dp-cal-collide-row">
            <span className="dp-cal-collide-name" dir="auto">{secondaryItem.name}</span>
            <span className="dp-cal-collide-time">{isolateLtr(secondaryItem.range)}</span>
          </div>

          <p className="dp-cal-sheet-note">
            {isBlocks
              ? t('calendar.collisionBlocksReason', { window: isolateLtr(overlapWindow) })
              : t('calendar.collisionFixedReason', { window: isolateLtr(overlapWindow) })}
          </p>

          <div className="dp-cal-sheet-actions">
            <button
              type="button"
              className="dp-cal-btn-primary"
              data-cal-action="move-primary"
              onClick={onMovePrimary}
            >
              {t('calendar.moveThisBlock')}
            </button>
            <button
              type="button"
              className="dp-cal-btn-outline"
              data-cal-action="secondary-resolve"
              onClick={onSecondaryAction}
            >
              {isBlocks ? t('calendar.moveThatBlock') : t('calendar.shortenIt')}
            </button>
          </div>

          <button
            type="button"
            className="dp-cal-link-btn"
            data-cal-action="dismiss-collision"
            onClick={onDismiss}
          >
            {isBlocks ? t('calendar.notNow') : t('calendar.leaveWhereItWas')}
          </button>
        </aside>
      </div>
    </div>
  );
}

/**
 * Live Calendar container wired into Dashboard.jsx (`tab === 'week'`).
 * Maps existing tasks onto Day / Week / Month views with zero backend/API changes (Rule 4).
 */
export default function CalendarView({ tasks = [] }) {
  const { t, lang, direction } = useLanguage();
  const [view, setView] = useState('week'); // 'day' | 'week' | 'month'
  const [collisionKind, setCollisionKind] = useState(null); // null | 'fixed' | 'blocks'
  const [overflowMoved, setOverflowMoved] = useState(false);

  const today = useMemo(() => new Date(), []);

  const dayDateTitle = useMemo(() => {
    try {
      return new Intl.DateTimeFormat(lang || 'en', {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
      }).format(today);
    } catch {
      return today.toDateString();
    }
  }, [lang, today]);

  const monthTitle = useMemo(() => {
    try {
      return new Intl.DateTimeFormat(lang || 'en', {
        month: 'long',
        year: 'numeric',
      }).format(today);
    } catch {
      return `${today.getFullYear()}`;
    }
  }, [lang, today]);

  const openTasks = useMemo(
    () => (Array.isArray(tasks) ? tasks.filter((item) => item && !item.completed) : []),
    [tasks]
  );

  const dayBlocks = useMemo(() => {
    let cursor = 9 * 60;
    return openTasks.slice(0, 4).map((task, idx) => {
      const dur = Math.min(90, Math.max(25, Number(task.estimated_minutes) || 45));
      const blk = {
        id: String(task.id || idx),
        label: `${task.title} · ${dur}m`,
        startMin: cursor,
        durationMin: dur,
        kind: idx === 1 ? 'fixed' : 'plan',
      };
      cursor += dur + 15;
      return blk;
    });
  }, [openTasks]);

  const weekDays = useMemo(() => {
    const out = [];
    for (let i = 0; i < 7; i += 1) {
      const d = new Date(today);
      d.setDate(today.getDate() + i);
      let label = `${d.getDate()}`;
      try {
        label = new Intl.DateTimeFormat(lang || 'en', { weekday: 'short', day: 'numeric' }).format(d);
      } catch {
        // fallback
      }
      const dayMatches = openTasks.filter((task) => {
        if (!task.due_date) return i === 0;
        const dd = new Date(task.due_date);
        return dd.getFullYear() === d.getFullYear() && dd.getMonth() === d.getMonth() && dd.getDate() === d.getDate();
      });
      const blocks = dayMatches.slice(0, 3).map((_, idx) => ({
        topPct: 12 + idx * 24,
        heightPct: 18,
      }));
      out.push({ id: `d-${i}`, label, isToday: i === 0, blocks });
    }
    return out;
  }, [today, lang, openTasks]);

  const monthCells = useMemo(() => {
    const cells = [];
    const todayIdx = today.getDate() - 1;
    for (let i = 0; i < 35; i += 1) {
      const load = i === todayIdx
        ? (openTasks.length >= 4 ? 'heavy' : openTasks.length >= 2 ? 'medium' : openTasks.length > 0 ? 'light' : null)
        : null;
      cells.push({
        id: `m-${i}`,
        isToday: i === todayIdx,
        load,
        ariaLabel: `Day ${i + 1}`,
      });
    }
    return cells;
  }, [today, openTasks]);

  if (collisionKind) {
    const primary = openTasks[0]?.title || 'Deep work';
    const secondary = openTasks[1]?.title || 'Stand-up';
    return (
      <CalendarCollisionSurface
        collisionKind={collisionKind}
        dateEyebrow={dayDateTitle}
        primaryItem={{ name: primary, range: '10:00 – 11:00' }}
        secondaryItem={{ name: secondary, range: collisionKind === 'blocks' ? '10:20 – 10:50' : '10:30 – 10:45' }}
        overlapWindow={collisionKind === 'blocks' ? '10:20 to 10:50' : '10:30 to 10:45'}
        onMovePrimary={() => setCollisionKind(null)}
        onSecondaryAction={() => setCollisionKind(null)}
        onDismiss={() => setCollisionKind(null)}
        onSelectView={(next) => {
          setCollisionKind(null);
          setView(next);
        }}
        t={t}
        dir={direction}
      />
    );
  }

  if (view === 'day') {
    return (
      <CalendarDaySurface
        dateTitle={dayDateTitle}
        blocks={dayBlocks}
        overflowDuration={openTasks.length > 4 ? '1h 20m' : ''}
        overflowMoved={overflowMoved}
        onMoveOverflow={() => setOverflowMoved(true)}
        onSelectBlock={() => setCollisionKind('fixed')}
        onSelectView={setView}
        t={t}
        dir={direction}
      />
    );
  }

  if (view === 'month') {
    return (
      <CalendarMonthSurface
        monthTitle={monthTitle}
        todayLabel={dayDateTitle}
        cells={monthCells}
        onSelectCell={() => setView('day')}
        onSelectView={setView}
        t={t}
        dir={direction}
      />
    );
  }

  return (
    <CalendarWeekSurface
      days={weekDays}
      onSelectDay={() => setView('day')}
      onSelectView={setView}
      t={t}
      dir={direction}
    />
  );
}
