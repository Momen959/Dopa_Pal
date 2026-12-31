import React, { useState } from 'react';
import '../Auth/Auth.css';
import api from '../../services/api';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import DopaPalBubble from '../Bubble/DopaPalBubble';

const CONSEQUENCE_KEYS = [
  'storage.consequence1',
  'storage.consequence2',
  'storage.consequence3',
  'storage.consequence4',
  'storage.consequence5',
];

/**
 * Flow 7b / Flow 8 Phase 3 (06-storage-choice-b) — Storage Choice Screen
 * (SRS v1.4 FR-ACC-05, FR-ACC-06, AC-ACC-03).
 *
 * Shown after account creation before any work data is written. States every consequence
 * of local storage up front and requires explicit acknowledgement before accepting local mode.
 */
export default function StorageChoiceScreen({ account, onChosen, initialSelected = 'server' }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, dir } = useLanguage();
  const [selected, setSelected] = useState(initialSelected); // 'server' | 'device'
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleConfirm = async () => {
    setError('');
    if (selected === 'device' && !acknowledged) {
      setError(t('storage.ackCheckbox'));
      return;
    }
    setBusy(true);
    try {
      if (selected === 'device' && window.electronAPI?.localStoreWrite && account?.account_id) {
        await window.electronAPI.localStoreWrite(account.account_id, {
          format: 'dopapal_local_store_v2',
          account_id: account.account_id,
          tables: {},
        });
      }
      const res = await api.chooseStorageMode({
        storageMode: selected,
        acknowledgedConsequences: selected === 'device' ? acknowledged : true,
      });
      onChosen?.(res);
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message;
      setError(typeof detail === 'string' ? detail : t('storage.savingChoice'));
    } finally {
      setBusy(false);
    }
  };

  const isDisabled = busy || (selected === 'device' && !acknowledged);

  return (
    <div className="dp-auth-shell" dir={dir} data-screen="06-storage-choice">
      <div className="dp-fr-wordmark">DopaPal</div>

      <div className="dp-st-wrap">
        <div className="dp-st-hero">
          <div className="dp-auth-bubble-slot">
            <DopaPalBubble
              state="idle"
              material={orbMaterial}
              paletteId={orbPalette}
              size={74}
              reducedMotion={reducedMotion}
            />
          </div>
          <h1 className="dp-auth-title">{t('storage.choiceTitle')}</h1>
          <p className="dp-st-sub">{t('storage.choiceSub')}</p>
        </div>

        <div className="dp-st-grid" role="radiogroup" aria-label={t('storage.choiceTitle')}>
          <button
            type="button"
            role="radio"
            aria-checked={selected === 'server'}
            title={t('storage.serverDesc')}
            className={`dp-st-choice${selected === 'server' ? ' is-selected' : ''}`}
            onClick={() => { setSelected('server'); setError(''); }}
          >
            <span className="dp-st-radio" aria-hidden="true">
              {selected === 'server' && <span className="dp-st-radio-dot" />}
            </span>
            <span className="dp-st-choice-body">
              <span className="dp-st-choice-title">{t('storage.serverShortTitle')}</span>
              <span className="dp-st-choice-sub">{t('storage.serverTag')}</span>
            </span>
          </button>

          <button
            type="button"
            role="radio"
            aria-checked={selected === 'device'}
            title={t('storage.deviceDesc')}
            className={`dp-st-choice${selected === 'device' ? ' is-selected' : ''}`}
            onClick={() => { setSelected('device'); setError(''); }}
          >
            <span className="dp-st-radio" aria-hidden="true">
              {selected === 'device' && <span className="dp-st-radio-dot" />}
            </span>
            <span className="dp-st-choice-body">
              <span className="dp-st-choice-title">{t('storage.deviceShortTitle')}</span>
              <span className="dp-st-choice-sub">{t('storage.deviceTag')}</span>
            </span>
          </button>
        </div>

        <section className="dp-st-notice" aria-label={t('storage.beforeYouChoose')}>
          <h2 className="dp-st-notice-title">{t('storage.beforeYouChoose')}</h2>
          <ul className="dp-st-notice-list">
            {CONSEQUENCE_KEYS.map((key) => (
              <li key={key}>{t(key)}</li>
            ))}
          </ul>
        </section>

        {selected === 'device' && (
          <label className="dp-st-ack">
            <input
              type="checkbox"
              className="dp-st-checkbox-input"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
            />
            <span className={`dp-st-checkbox-box${acknowledged ? ' is-checked' : ''}`} aria-hidden="true">
              {acknowledged && (
                <svg width="12" height="10" viewBox="0 0 12 10" fill="none">
                  <path d="M1.5 5.2L4.6 8.2L10.5 1.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              )}
            </span>
            <span>{t('storage.ackCheckbox')}</span>
          </label>
        )}

        {error && <div className="dp-auth-error" role="alert" style={{ marginBottom: 10 }}>{error}</div>}

        <button
          type="button"
          className="dp-st-confirm-btn"
          disabled={isDisabled}
          onClick={handleConfirm}
        >
          {busy
            ? t('storage.savingChoice')
            : selected === 'server'
              ? t('storage.saveServerContinue')
              : t('storage.saveDeviceContinue')}
        </button>

        {selected === 'device' && !acknowledged && (
          <p className="dp-st-hint">{t('storage.tickBoxHint')}</p>
        )}
      </div>
    </div>
  );
}
