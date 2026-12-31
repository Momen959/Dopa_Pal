import React, { useState } from 'react';
import '../Auth/Auth.css';
import api from '../../services/api';
import { useTheme } from '../../contexts/ThemeContext';
import { useLanguage } from '../../contexts/LanguageContext';
import DopaPalOrb from '../Orb/DopaPalOrb';

const CONSEQUENCE_KEYS = [
  'storage.consequence1',
  'storage.consequence2',
  'storage.consequence3',
  'storage.consequence4',
  'storage.consequence5',
];

/**
 * Flow 7b — Storage Choice Screen (SRS v1.4 FR-ACC-05, FR-ACC-06, AC-ACC-03).
 *
 * Shown after account creation before any work data is written. States every consequence
 * of local storage up front and requires explicit acknowledgement before accepting local mode.
 */
export default function StorageChoiceScreen({ account, onChosen }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const { t, dir } = useLanguage();
  const [selected, setSelected] = useState('server'); // 'server' | 'device'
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

  return (
    <div className="dp-auth-shell" dir={dir}>
      <div className="dp-auth-card" style={{ maxWidth: 620 }}>
        <div className="dp-auth-hero">
          <DopaPalOrb
            state="idle"
            material={orbMaterial}
            paletteId={orbPalette}
            size={68}
            reducedMotion={reducedMotion}
          />
          <h1 className="dp-auth-title">{t('storage.choiceTitle')}</h1>
          <p className="dp-auth-sub">
            {t('storage.choiceSub')}
          </p>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 16 }}>
          <button
            type="button"
            onClick={() => { setSelected('server'); setError(''); }}
            style={{
              textAlign: 'start',
              padding: 14,
              borderRadius: 14,
              cursor: 'pointer',
              border: selected === 'server' ? '2px solid var(--color-action)' : '1px solid var(--color-card-edge)',
              background: selected === 'server' ? 'var(--color-soft-bg)' : 'var(--color-card-bg)',
            }}
          >
            <strong style={{ display: 'block', marginBottom: 6 }}>{t('storage.serverTitle')}</strong>
            <span style={{ fontSize: '0.83rem', color: 'var(--color-ink-muted)', lineHeight: 1.45, display: 'block', overflowWrap: 'anywhere' }}>
              {t('storage.serverDesc')}
            </span>
          </button>

          <button
            type="button"
            onClick={() => { setSelected('device'); setError(''); }}
            style={{
              textAlign: 'start',
              padding: 14,
              borderRadius: 14,
              cursor: 'pointer',
              border: selected === 'device' ? '2px solid var(--color-action)' : '1px solid var(--color-card-edge)',
              background: selected === 'device' ? 'var(--color-soft-bg)' : 'var(--color-card-bg)',
            }}
          >
            <strong style={{ display: 'block', marginBottom: 6 }}>{t('storage.deviceTitle')}</strong>
            <span style={{ fontSize: '0.83rem', color: 'var(--color-ink-muted)', lineHeight: 1.45, display: 'block', overflowWrap: 'anywhere' }}>
              {t('storage.deviceDesc')}
            </span>
          </button>
        </div>

        <div className="dp-auth-banner" role="region" aria-label={t('storage.beforeYouChoose')}>
          <strong style={{ display: 'block', marginBottom: 6 }}>
            {t('storage.beforeYouChoose')}
          </strong>
          <ul style={{ margin: 0, paddingInlineStart: 18, display: 'flex', flexDirection: 'column', gap: 5 }}>
            {CONSEQUENCE_KEYS.map((key) => (
              <li key={key}>{t(key)}</li>
            ))}
          </ul>
        </div>

        {selected === 'device' && (
          <label
            style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: 10,
              marginBottom: 14,
              fontSize: '0.85rem',
              cursor: 'pointer',
            }}
          >
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
              style={{ marginTop: 3 }}
            />
            <span>{t('storage.ackCheckbox')}</span>
          </label>
        )}

        {error && <div className="dp-auth-error" role="alert" style={{ marginBottom: 12 }}>{error}</div>}

        <button
          type="button"
          className="dp-auth-submit"
          style={{ width: '100%' }}
          disabled={busy || (selected === 'device' && !acknowledged)}
          onClick={handleConfirm}
        >
          {busy
            ? t('storage.savingChoice')
            : selected === 'server'
              ? t('storage.saveServerContinue')
              : t('storage.saveDeviceContinue')}
        </button>
      </div>
    </div>
  );
}
