import React, { useEffect, useState } from 'react';
import api from '../../services/api';
import DopaPalOrb from '../Orb/DopaPalOrb';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import './Day.css';

const EXTRA_ENERGY_OPTIONS = [15, 25, 40];

/**
 * End-of-Day Close-out Screen (SRS v1.4 FR-DAY-15..22, UI/UX Table 16).
 *
 * - Verdict in 25px serif.
 * - Always lists what was completed FIRST before what remains.
 * - Offers to continue if the person has more energy (raises balance, never closes).
 * - Otherwise moves remaining work to tomorrow keeping tasks, blocks & history intact.
 */
export default function CloseOutView({ onContinueDay, onClosed, onBack }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, tp, dir } = useLanguage();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [askingMore, setAskingMore] = useState(false);
  const [closedResult, setClosedResult] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.getDayCloseout()
      .then(setData)
      .catch(() => setError('Could not load end-of-day summary.'));
  }, []);

  const handleAcceptCloseout = async () => {
    setBusy(true);
    setError('');
    try {
      const res = await api.acceptDayCloseout();
      setClosedResult(res);
    } catch (err) {
      setError(err?.response?.data?.detail || 'Could not close out the day.');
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
      setError(err?.response?.data?.detail || 'Could not raise today’s balance.');
    } finally {
      setBusy(false);
    }
  };

  if (closedResult) {
    return (
      <div className="dp-ritual-root" dir={dir}>
        <DopaPalOrb
          state="done"
          material={orbMaterial}
          paletteId={orbPalette}
          size={104}
          reducedMotion={reducedMotion}
        />
        <h1 className="dp-ritual-question">{closedResult.message}</h1>
        <p className="dp-ritual-sub">
          {t('day.closedSummarySpent', {
            spent: closedResult.day_record?.balance_spent ?? 0,
            set: closedResult.day_record?.balance_set ?? 0,
          })}
          {closedResult.moved?.length > 0
            ? t('day.closedSummaryMoved', { itemsPhrase: tp('plural.items', closedResult.moved.length) })
            : t('day.closedSummaryNone')}
        </p>
        <button
          type="button"
          className="dp-btn-plum"
          onClick={() => (onClosed ? onClosed(closedResult) : onBack && onBack())}
        >
          {t('day.backToToday')}
        </button>
      </div>
    );
  }

  const completed = data?.completed || [];
  const remaining = data?.remaining || [];

  return (
    <div className="dp-ritual-root" dir={dir}>
      <DopaPalOrb
        state="done"
        material={orbMaterial}
        paletteId={orbPalette}
        size={96}
        reducedMotion={reducedMotion}
      />

      <h1 className="dp-ritual-question">
        {data?.verdict || t('day.closeoutVerdictDefault')}
      </h1>
      <p className="dp-ritual-sub">
        {t('day.balanceSpentLine', {
          spent: data?.day_record?.balance_spent ?? 0,
          set: data?.day_record?.balance_set ?? 70,
        })}
      </p>

      {/* FR-DAY-22 / AC-DAY-07: Completed is ALWAYS rendered FIRST before Remaining */}
      <div className="dp-closeout-sections">
        <section className="dp-closeout-card dp-closeout-card--done" aria-label={t('day.doneTodayCount', { count: completed.length })}>
          <div className="dp-closeout-sec-title">
            {t('day.doneTodayCount', { count: completed.length })}
          </div>
          {completed.length === 0 ? (
            <p className="dp-ritual-sub" style={{ textAlign: 'inherit' }}>
              {t('day.showedUpMsg')}
            </p>
          ) : (
            <ul className="dp-closeout-list">
              {completed.map((item, idx) => (
                <li key={`${item.task_id}-${item.sub_block_id || idx}`}>
                  <span dir="auto">{item.title}</span>
                  <span>{item.actual_cost ? `${item.actual_cost} ${t('common.energy')}` : t('common.done')}</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="dp-closeout-card dp-closeout-card--left" aria-label={t('day.readyToMoveTomorrow', { count: remaining.length })}>
          <div className="dp-closeout-sec-title">
            {t('day.readyToMoveTomorrow', { count: remaining.length })}
          </div>
          {remaining.length === 0 ? (
            <p className="dp-ritual-sub" style={{ textAlign: 'inherit' }}>
              {t('day.listClearMsg')}
            </p>
          ) : (
            <ul className="dp-closeout-list">
              {remaining.map(item => (
                <li key={item.task_id}>
                  <span dir="auto">{item.title}</span>
                  <span>{item.energy_price} {t('common.energy')}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {askingMore && (
        <div className="dp-more-row">
          <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-ink)' }}>
            {t('day.howMuchMoreEnergy')}
          </span>
          {EXTRA_ENERGY_OPTIONS.map(val => (
            <button
              key={val}
              type="button"
              className="dp-btn-plum"
              style={{ minHeight: 34, padding: '4px 14px' }}
              disabled={busy}
              onClick={() => handleContinue(val)}
            >
              +{val} {t('common.energy')}
            </button>
          ))}
        </div>
      )}

      <div className="dp-closeout-actions">
        <button
          type="button"
          className="dp-btn-plum"
          disabled={busy}
          onClick={handleAcceptCloseout}
        >
          {busy ? t('day.closingDay') : t('day.closeAndMoveLeft')}
        </button>
        <button
          type="button"
          className="dp-btn-paper"
          disabled={busy}
          onClick={() => setAskingMore(prev => !prev)}
        >
          {t('day.gotMoreInMe')}
        </button>
      </div>

      {onBack && (
        <button
          type="button"
          className="dp-quiet-word-btn dp-quiet-word-btn--muted"
          onClick={onBack}
        >
          {t('day.returnToToday')}
        </button>
      )}

      {error && <p className="dp-draft-clay">{error}</p>}
    </div>
  );
}
