import React, { useState } from 'react';
import '../Auth/Auth.css';
import api from '../../services/api';
import { useTheme } from '../../contexts/ThemeContext';
import DopaPalOrb from '../Orb/DopaPalOrb';

const CONSEQUENCES = [
  'One device only: your tasks, blocks, history, and profile live on this device. Signing in on a second device starts empty.',
  'No server restore: if this device is lost or wiped, the server cannot restore your local data.',
  'Export is the only recovery: keep a current export file to restore or move your account to a clean device.',
  'Assistant, check-up, voice transcription, and Audio Lab remain server-side in both modes (request payloads are used transiently and never saved on the server).',
  'Focus Orb limitation: the hardware Focus Orb talks to the server and cannot read or modify device-only tasks, blocks, or day balance while local mode is active.',
];

/**
 * Flow 7b — Storage Choice Screen (SRS v1.4 FR-ACC-05, FR-ACC-06, AC-ACC-03).
 *
 * Shown after account creation before any work data is written. States every consequence
 * of local storage up front and requires explicit acknowledgement before accepting local mode.
 */
export default function StorageChoiceScreen({ account, onChosen }) {
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const [selected, setSelected] = useState('server'); // 'server' | 'device'
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleConfirm = async () => {
    setError('');
    if (selected === 'device' && !acknowledged) {
      setError('Please confirm that you understand the local storage consequences before continuing.');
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
      setError(typeof detail === 'string' ? detail : 'Could not save storage choice.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dp-auth-shell">
      <div className="dp-auth-card" style={{ maxWidth: 620 }}>
        <div className="dp-auth-hero">
          <DopaPalOrb
            state="idle"
            material={orbMaterial}
            paletteId={orbPalette}
            size={68}
            reducedMotion={reducedMotion}
          />
          <h1 className="dp-auth-title">Choose where your data is saved</h1>
          <p className="dp-auth-sub">
            There is always a DopaPal server for the assistant, check-up, voice, and Audio Lab.
            This choice only decides where your own tasks, blocks, profile, and history are stored.
          </p>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 16 }}>
          <button
            type="button"
            onClick={() => { setSelected('server'); setError(''); }}
            style={{
              textAlign: 'left',
              padding: 14,
              borderRadius: 14,
              cursor: 'pointer',
              border: selected === 'server' ? '2px solid #c86d3b' : '1px solid rgba(29,27,24,0.16)',
              background: selected === 'server' ? '#fbf3e6' : '#faf8f3',
            }}
          >
            <strong style={{ display: 'block', marginBottom: 6 }}>Server storage (default)</strong>
            <span style={{ fontSize: '0.83rem', color: '#625b52', lineHeight: 1.45, display: 'block' }}>
              Saved on the DopaPal server. Sign in on any device to see the same tasks and day balance, and use the Focus Orb directly.
            </span>
          </button>

          <button
            type="button"
            onClick={() => { setSelected('device'); setError(''); }}
            style={{
              textAlign: 'left',
              padding: 14,
              borderRadius: 14,
              cursor: 'pointer',
              border: selected === 'device' ? '2px solid #c86d3b' : '1px solid rgba(29,27,24,0.16)',
              background: selected === 'device' ? '#fbf3e6' : '#faf8f3',
            }}
          >
            <strong style={{ display: 'block', marginBottom: 6 }}>This device (encrypted)</strong>
            <span style={{ fontSize: '0.83rem', color: '#625b52', lineHeight: 1.45, display: 'block' }}>
              AES-256-GCM encrypted SQLite database on this device unlocked with your OS platform keystore key. The server never stores your tasks or holds the key.
            </span>
          </button>
        </div>

        <div className="dp-auth-banner" role="region" aria-label="Local storage consequences">
          <strong style={{ display: 'block', marginBottom: 6 }}>
            Before you choose — what local device storage means:
          </strong>
          <ul style={{ margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 5 }}>
            {CONSEQUENCES.map((line, idx) => (
              <li key={idx}>{line}</li>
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
            <span>
              I understand this data stays on one device only, cannot be restored by the server, requires my export file for recovery, keeps assistant/voice/Audio Lab server-side, and cannot be read directly by the hardware Focus Orb.
            </span>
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
            ? 'Saving choice…'
            : selected === 'server'
              ? 'Save on server & continue'
              : 'Save on this device (encrypted) & continue'}
        </button>
      </div>
    </div>
  );
}
