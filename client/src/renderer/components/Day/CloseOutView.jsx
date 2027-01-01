import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalBubble from '../Bubble/DopaPalBubble';
import InlineErrorLine from '../Common/InlineErrorLine';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import './Day.css';

const EXTRA_ENERGY_OPTIONS = [15, 25, 40];

/**
 * Pure presentational Close-out surface covering both v1.1 Today-shell states:
 *   - 47-closeout-b         (verdict, done-today FIRST + ready-to-move cards, extra energy picker, actions)
 *   - 48-closeout-closed-b  (closed confirmation card with spent & moved summary + Back to Today)
 *
 * Satisfies SRS v1.4 FR-DAY-15..22, AC-DAY-07..09.
 */
export function CloseOutSurface({
  t,
  tp,
  dir,
  direction,
  orbMaterial,
  orbPalette,
  reducedMotion,
  data = null,
  busy = false,
  askingMore = false,
  onToggleMore,
  closedResult = null,
  error = '',
  onAcceptCloseout,
  onContinue,
  onClosed,
  onBack,
}) {
  const effectiveDir = dir || direction || 'ltr';

  // ── 48-closeout-closed-b ─────────────────────────────────────────────────
  if (closedResult) {
    const spentDisplay = closedResult.spent_label ?? closedResult.day_record?.balance_spent ?? 0;
    const setDisplay = closedResult.set_label ?? closedResult.day_record?.balance_set ?? 0;
    const movedCount = closedResult.moved?.length ?? 0;

    return (
      <div className="dp-closeout-page" dir={effectiveDir} data-screen="48-closeout-closed">
        <header className="dp-checkup-header dp-checkup-header--compact">
          <span className="dp-day-kicker">{t('day.closeoutKicker')}</span>
          <h1 className="dp-day-serif">{t('day.closedTitle')}</h1>
          <p className="dp-day-sub">{t('day.closedSub')}</p>
        </header>

        <div className="dp-closed-main-row">
          <div className="dp-closeout-bubble-slot">
            <DopaPalBubble
              state="done"
              material={orbMaterial}
              paletteId={orbPalette}
              size={112}
              reducedMotion={reducedMotion}
            />
          </div>

          <div className="dp-closed-card-col">
            <section className="dp-closed-card" aria-label={t('day.closedTitle')}>
              <h2 className="dp-closed-card-serif" dir="auto">
                {closedResult.spent_heading || t('day.closedSummarySpent', { spent: spentDisplay, set: setDisplay })}
              </h2>
              <p className="dp-closed-card-line" dir="auto">
                {movedCount > 0
                  ? t('day.closedSummaryMoved', { itemsPhrase: tp('plural.items', movedCount) }).trim()
                  : t('day.closedSummaryNone').trim()}
              </p>
              <p className="dp-closed-card-line" dir="auto">
                {t('day.closedVaultUntouched')}
              </p>
            </section>

            <div className="dp-closed-actions">
              <button
                type="button"
                className="dp-res-primary-btn dp-closed-back-btn"
                onClick={() => (onClosed ? onClosed(closedResult) : onBack && onBack())}
              >
                {t('day.backToToday')}
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ── 47-closeout-b ────────────────────────────────────────────────────────
  const completed = data?.completed || [];
  const remaining = data?.remaining || [];
  const spentVal = data?.spent_label ?? data?.day_record?.balance_spent ?? 0;
  const setVal = data?.set_label ?? data?.day_record?.balance_set ?? 70;

  return (
    <div className="dp-closeout-page" dir={effectiveDir} data-screen="47-closeout">
      <header className="dp-checkup-header dp-checkup-header--compact">
        <span className="dp-day-kicker">{t('day.closeoutKicker')}</span>
        <h1 className="dp-day-serif">
          {data?.verdict || t('day.closeoutVerdictDefault')}
        </h1>
        <p className="dp-day-sub" dir="auto">
          {data?.spent_subtitle || t('day.balanceSpentLine', { spent: spentVal, set: setVal })}
        </p>
      </header>

      {/* FR-DAY-22 / AC-DAY-07: Completed is ALWAYS rendered FIRST before Remaining */}
      <div className="dp-closeout-top-grid">
        <div className="dp-closeout-bubble-slot">
          <DopaPalBubble
            state="done"
            material={orbMaterial}
            paletteId={orbPalette}
            size={112}
            reducedMotion={reducedMotion}
          />
        </div>

        <section
          className="dp-closeout-panel"
          aria-label={t('day.doneTodayCount', { count: completed.length })}
        >
          <h2 className="dp-closeout-panel-title">
            {t('day.doneTodayCount', { count: completed.length })}
          </h2>
          {completed.length === 0 ? (
            <p className="dp-closeout-empty-msg" dir="auto">{t('day.showedUpMsg')}</p>
          ) : (
            <ul className="dp-closeout-items">
              {completed.map((item, idx) => (
                <li key={`${item.task_id}-${item.sub_block_id || idx}`} className="dp-closeout-item" dir="auto">
                  <span className="dp-bidi-auto">{item.title}</span>
                  {item.duration_label
                    ? ` · ${item.duration_label}`
                    : item.actual_cost
                      ? ` · ${item.actual_cost} ${t('common.energy')}`
                      : ''}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section
          className="dp-closeout-panel"
          aria-label={t('day.readyToMoveTomorrow', { count: remaining.length })}
        >
          <h2 className="dp-closeout-panel-title">
            {t('day.readyToMoveTomorrow', { count: remaining.length })}
          </h2>
          {remaining.length === 0 ? (
            <p className="dp-closeout-empty-msg" dir="auto">{t('day.listClearMsg')}</p>
          ) : (
            <ul className="dp-closeout-items">
              {remaining.map(item => (
                <li key={item.task_id} className="dp-closeout-item" dir="auto">
                  <span className="dp-bidi-auto">{item.title}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {askingMore && (
        <section className="dp-closeout-more-card" aria-label={t('day.howMuchMoreEnergy')}>
          <h2 className="dp-closeout-panel-title">{t('day.howMuchMoreEnergy')}</h2>
          <div className="dp-closeout-energy-pills">
            {EXTRA_ENERGY_OPTIONS.map(val => (
              <button
                key={val}
                type="button"
                className="dp-closeout-energy-pill"
                disabled={busy}
                onClick={() => onContinue?.(val)}
              >
                +{val} {t('common.energy')}
              </button>
            ))}
          </div>
        </section>
      )}

      <InlineErrorLine message={error} className="dp-closeout-error" />

      <div className="dp-closeout-footer-actions">
        <button
          type="button"
          className="dp-closeout-primary-btn"
          disabled={busy}
          onClick={onAcceptCloseout}
        >
          {busy ? t('day.closingDay') : t('day.closeAndMoveLeft')}
        </button>
        <button
          type="button"
          className="dp-closeout-soft-btn"
          disabled={busy}
          onClick={() => onToggleMore?.()}
        >
          {t('day.gotMoreInMe')}
        </button>
      </div>

      {onBack && (
        <button
          type="button"
          className="dp-res-link-btn dp-closeout-return-link"
          onClick={onBack}
        >
          {t('day.returnToToday')}
        </button>
      )}
    </div>
  );
}

/**
 * End-of-Day Close-out Screen (SRS v1.4 FR-DAY-15..22, 4-today/47-closeout-b & 48-closeout-closed-b).
 */
export default function CloseOutView({ onContinueDay, onClosed, onBack }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, tp, dir, direction } = useLanguage();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [askingMore, setAskingMore] = useState(false);
  const [closedResult, setClosedResult] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getDayCloseout()
      .then(res => {
        setData(res);
        setError('');
      })
      .catch(() => setError(t('day.closeoutLoadError')));
  }, [t]);

  const handleAcceptCloseout = async () => {
    setBusy(true);
    setError('');
    try {
      const res = await api.acceptDayCloseout();
      setClosedResult(res);
    } catch (err) {
      setError(err?.response?.data?.detail || t('day.closeoutSaveError'));
    } finally {
      setBusy(false);
    }
  };

  const handleContinue = async (extraEnergy) => {
    setBusy(true);
    setError('');
    try {
      const res = await api.continueDayFromCloseout(extraEnergy);
      if (onContinueDay) onContinueDay(res);
    } catch (err) {
      setError(err?.response?.data?.detail || t('day.closeoutRaiseError'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <CloseOutSurface
      t={t}
      tp={tp}
      dir={dir}
      direction={direction}
      orbMaterial={orbMaterial}
      orbPalette={orbPalette}
      reducedMotion={reducedMotion}
      data={data}
      busy={busy}
      askingMore={askingMore}
      onToggleMore={() => setAskingMore(prev => !prev)}
      closedResult={closedResult}
      error={error}
      onAcceptCloseout={handleAcceptCloseout}
      onContinue={handleContinue}
      onClosed={onClosed}
      onBack={onBack}
    />
  );
}
