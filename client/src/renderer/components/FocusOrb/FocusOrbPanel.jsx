import React, { useCallback, useEffect, useRef, useState } from 'react';
import './FocusOrb.css';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { connectDopaPalSocket, getWsBaseUrl, playOrbTtsPayload } from '../../services/wsClient';

function formatTimer(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return '--:--';
  const s = Math.round(Number(seconds));
  const sign = s < 0 ? '-' : '';
  const abs = Math.abs(s);
  const mins = Math.floor(abs / 60);
  const rem = abs % 60;
  return `${sign}${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

function downsampleTo16kPcm16(floatSamples, inputSampleRate) {
  const targetRate = 16000;
  let resampled = floatSamples;
  if (inputSampleRate !== targetRate && inputSampleRate > 0) {
    const ratio = inputSampleRate / targetRate;
    const newLen = Math.max(1, Math.round(floatSamples.length / ratio));
    resampled = new Float32Array(newLen);
    for (let i = 0; i < newLen; i++) {
      const idx = Math.min(floatSamples.length - 1, Math.floor(i * ratio));
      resampled[i] = floatSamples[idx];
    }
  }
  const pcm16 = new Int16Array(resampled.length);
  for (let i = 0; i < resampled.length; i++) {
    const clamped = Math.max(-1, Math.min(1, resampled[i]));
    pcm16[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
  }
  return pcm16.buffer;
}

const HARDWARE_7_BUTTON_KEYS = [
  { id: 'ok', labelKey: 'orb.hwOk', titleKey: 'orb.touchHint' },
  { id: 'left', labelKey: 'orb.hwLeft', titleKey: 'orb.btnDone' },
  { id: 'right', labelKey: 'orb.hwRight', titleKey: 'orb.btnNext' },
  { id: 'up', labelKey: 'orb.hwUp', titleKey: 'orb.longPressPlus5' },
  { id: 'down', labelKey: 'orb.hwDown', titleKey: 'orb.doubleTapStuck' },
  { id: 'menu', labelKey: 'orb.hwMenu', titleKey: 'orb.endSession' },
  { id: 'back', labelKey: 'orb.hwBack', titleKey: 'common.back' },
];

const VOICE_COMMAND_IDS = ['start', 'pause', 'resume', 'next', 'done', 'help', 'more_time', 'end'];

export default function FocusOrbPanel({ onSyncDashboard, pushToast }) {
  const { t } = useLanguage();
  const [snapshot, setSnapshot] = useState(null);
  const [devices, setDevices] = useState([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [displaySeconds, setDisplaySeconds] = useState(null);
  const [busy, setBusy] = useState(false);
  const [holdingVoice, setHoldingVoice] = useState(false);
  const [pairedSecret, setPairedSecret] = useState(null);
  const [pairName, setPairName] = useState('Focus Orb ESP32');
  const [pairType, setPairType] = useState('focus_orb');
  const [viewMode, setViewMode] = useState('prototype'); // 'prototype' | 'orb'

  // Leave-Home Checklist inputs
  const [itemName, setItemName] = useState('');
  const [itemUid, setItemUid] = useState('');
  const [manualScanUid, setManualScanUid] = useState('');
  const [unknownScannedUid, setUnknownScannedUid] = useState(null);
  const [lastDoorResult, setLastDoorResult] = useState(null);

  const socketRef = useRef(null);
  const tapTimerRef = useRef(null);
  const tapCountRef = useRef(0);
  const voiceCaptureRef = useRef(null);
  const syncDashboardRef = useRef(onSyncDashboard);
  const pushToastRef = useRef(pushToast);

  useEffect(() => { syncDashboardRef.current = onSyncDashboard; }, [onSyncDashboard]);
  useEffect(() => { pushToastRef.current = pushToast; }, [pushToast]);

  const playTtsPayload = useCallback((tts) => {
    playOrbTtsPayload(tts);
  }, []);

  const loadInitial = useCallback(async () => {
    try {
      const [state, devs] = await Promise.all([api.getOrbState(), api.getOrbDevices()]);
      setSnapshot(state);
      setDisplaySeconds(state?.session?.remaining_seconds ?? null);
      setDevices(devs?.devices || []);
    } catch (err) {
      console.error('Failed loading Focus Orb state:', err);
    }
  }, []);

  useEffect(() => {
    loadInitial();
    const sock = connectDopaPalSocket({
      path: '/ws/orb?user_id=1',
      onOpen: () => setWsConnected(true),
      onClose: () => setWsConnected(false),
      onEvent: (eventName, data) => {
        if (eventName === 'orb_sync' || eventName === 'orb_state_updated') {
          setSnapshot(data);
          setDisplaySeconds(data?.session?.remaining_seconds ?? null);
        } else if (eventName === 'orb_tts') {
          playTtsPayload(data);
        } else if (eventName === 'orb_reward') {
          if (data?.snapshot) {
            setSnapshot(data.snapshot);
            setDisplaySeconds(data.snapshot?.session?.remaining_seconds ?? null);
          }
          playTtsPayload(data?.fanfare || data?.tts);
          syncDashboardRef.current?.();
        } else if (eventName === 'orb_command_result') {
          if (data?.snapshot) {
            setSnapshot(data.snapshot);
            setDisplaySeconds(data.snapshot?.session?.remaining_seconds ?? null);
          }
          if (data?.tts) playTtsPayload(data.tts);
          syncDashboardRef.current?.();
        } else if (eventName === 'orb_stuck_rerouted') {
          if (data?.tts) playTtsPayload(data.tts);
          syncDashboardRef.current?.();
        } else if (eventName === 'orb_voice_result') {
          if (data?.snapshot) {
            setSnapshot(data.snapshot);
            setDisplaySeconds(data.snapshot?.session?.remaining_seconds ?? null);
          }
          playTtsPayload(data?.tts);
          pushToastRef.current?.(`Orb heard: "${data?.transcript}"`, 'success', 3800);
          syncDashboardRef.current?.();
        } else if (eventName === 'checklist_updated') {
          setSnapshot(prev => (prev ? { ...prev, checklist: data } : prev));
        } else if (eventName === 'rfid_scanned') {
          playTtsPayload(data?.tts);
          if (!data?.matched && data?.rfid_uid) {
            setUnknownScannedUid(data.rfid_uid);
          } else {
            setUnknownScannedUid(null);
          }
        } else if (eventName === 'door_alert' || eventName === 'door_clear') {
          setLastDoorResult(data);
          playTtsPayload(data?.tts);
        }
      },
    });
    socketRef.current = sock;
    return () => {
      sock.close();
      clearTimeout(tapTimerRef.current);
    };
  }, [loadInitial, playTtsPayload]);

  // Smooth local 1s countdown aligned with authoritative session state
  useEffect(() => {
    if (!snapshot?.session?.is_running) return;
    const t = setInterval(() => {
      setDisplaySeconds(prev => (prev === null || prev === undefined ? null : prev - 1));
    }, 1000);
    return () => clearInterval(t);
  }, [snapshot?.session?.is_running, snapshot?.session?.active_sub_block_id]);

  const orbState = snapshot?.orb_state || 'idle';
  const fwState = snapshot?.firmware_state || 'idle';
  const oled = snapshot?.oled || {};
  const led = snapshot?.led_profile || { pattern: 'off_dim', color: 'var(--hw-led-cyan)', brightness: 80, alerts_muted: false };
  const block = snapshot?.primary_block;
  const device = snapshot?.device;
  const checklist = snapshot?.checklist || { items: [], armed_count: 0, scanned_count: 0, missing_items: [], all_clear: true };
  const oledProgressPct = block && displaySeconds !== null && displaySeconds !== undefined
    ? Math.max(0, Math.min(100, Math.round((((block.duration_minutes * 60) - Math.max(0, displaySeconds)) / Math.max(1, block.duration_minutes * 60)) * 100)))
    : (oled.progress_pct ?? 0);

  const applyOrbActionResponse = (res) => {
    if (res?.snapshot) {
      setSnapshot(res.snapshot);
      setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
    }
    if (res?.fanfare || res?.tts) playTtsPayload(res.fanfare || res.tts);
    onSyncDashboard?.();
  };

  const handleScreenTapGesture = async () => {
    tapCountRef.current += 1;
    if (tapCountRef.current === 1) {
      tapTimerRef.current = setTimeout(async () => {
        tapCountRef.current = 0;
        // Single tap: Start if idle/payout, Complete if running/overtime
        setBusy(true);
        try {
          if (orbState === 'surplus_focus' || orbState === 'overtime_alarm') {
            const res = await api.completeOrbStep();
            setSnapshot(res.snapshot);
            playTtsPayload(res.fanfare || res.tts);
            onSyncDashboard?.();
            pushToast?.('Step completed! +25 EXP', 'success');
          } else {
            const res = await api.startOrbSession();
            setSnapshot(res.snapshot);
            setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
            playTtsPayload(res.tts);
          }
        } catch (err) {
          pushToast?.(err?.response?.data?.detail || 'No active step ready', 'error');
        } finally {
          setBusy(false);
        }
      }, 260);
    } else if (tapCountRef.current >= 2) {
      clearTimeout(tapTimerRef.current);
      tapCountRef.current = 0;
      await handleImStuck();
    }
  };

  const handleImStuck = async () => {
    setBusy(true);
    try {
      const res = await api.triggerOrbStuck();
      setSnapshot(res.snapshot);
      setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
      playTtsPayload(res.tts);
      syncDashboardRef.current?.();
    } catch (err) {
      pushToast?.(err?.response?.data?.detail || 'No active step to split', 'error');
    } finally {
      setBusy(false);
    }
  };

  // Hold-to-talk PCM16 16kHz live WebSocket streaming
  const startVoiceHold = async () => {
    if (holdingVoice) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);

      socketRef.current?.sendJson({ type: 'voice_start', format: 'pcm16', sample_rate: 16000 });
      processor.onaudioprocess = (evt) => {
        const floatData = evt.inputBuffer.getChannelData(0);
        const pcmBuf = downsampleTo16kPcm16(floatData, ctx.sampleRate);
        socketRef.current?.sendBinary(pcmBuf);
      };

      source.connect(processor);
      processor.connect(ctx.destination);
      voiceCaptureRef.current = { stream, ctx, source, processor };
      setHoldingVoice(true);
    } catch {
      pushToast?.('Microphone unavailable — grant mic access to stream PCM16 voice', 'error');
    }
  };

  const stopVoiceHold = () => {
    const cap = voiceCaptureRef.current;
    if (!cap) return;
    voiceCaptureRef.current = null;
    setHoldingVoice(false);
    try {
      cap.processor.disconnect();
      cap.source.disconnect();
      cap.stream.getTracks().forEach(t => t.stop());
      cap.ctx.close().catch(() => {});
    } catch {
      // ignore teardown errors
    }
    socketRef.current?.sendJson({ type: 'voice_commit' });
  };

  const updateSafety = async (patch) => {
    if (!device?.id) return;
    try {
      const res = await api.updateOrbDevice(device.id, patch);
      setSnapshot(res.snapshot);
      setDevices(prev => prev.map(d => (d.id === device.id ? res.device : d)));
    } catch {
      pushToast?.('Could not update Orb settings', 'error');
    }
  };

  const handlePairDevice = async (e) => {
    e.preventDefault();
    try {
      const res = await api.pairOrbDevice(pairName, pairType);
      setPairedSecret(res);
      setDevices(prev => [...prev, res.device]);
      pushToast?.(`Paired ${res.device.name}`, 'success');
    } catch {
      pushToast?.('Device pairing failed', 'error');
    }
  };

  const handleAddChecklist = async (e) => {
    e.preventDefault();
    if (!itemName.trim()) return;
    try {
      const res = await api.createChecklistItem({ name: itemName.trim(), rfid_uid: itemUid.trim() || null, is_armed: true });
      setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
      setItemName('');
      setItemUid('');
    } catch {
      pushToast?.('Could not add checklist item', 'error');
    }
  };

  const handleScanUid = async (uid) => {
    if (!uid.trim()) return;
    try {
      const res = await api.scanRfidTag(uid.trim());
      setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
      playTtsPayload(res.tts);
      if (res.matched) {
        setUnknownScannedUid(null);
        pushToast?.(`Scanned: ${res.item.name}`, 'success');
      } else {
        setUnknownScannedUid(res.rfid_uid);
        pushToast?.(`Unknown RFID tag (${res.rfid_uid}) — assign it below`, 'info');
      }
      setManualScanUid('');
    } catch {
      pushToast?.('RFID scan failed', 'error');
    }
  };

  const handleDoorTest = async () => {
    try {
      const res = await api.sendDoorEvent('door_opened');
      setLastDoorResult(res);
      if (res?.snapshot) setSnapshot(res.snapshot);
      playTtsPayload(res.tts);
    } catch {
      pushToast?.('Door simulation failed', 'error');
    }
  };

  return (
    <div className="d-section fade-in orb-root">
      <div className="d-section-header">
        <div>
          <h1 className="d-h1">{t('orb.title')}</h1>
          <p className="d-sub">{t('orb.subtitle')}</p>
        </div>
        <div className="orb-view-switch">
          <button
            className={`d-pill${viewMode === 'prototype' ? ' active' : ''}`}
            onClick={() => setViewMode('prototype')}
          >
            {t('orb.viewPrototype')}
          </button>
          <button
            className={`d-pill${viewMode === 'orb' ? ' active' : ''}`}
            onClick={() => setViewMode('orb')}
          >
            {t('orb.viewRound')}
          </button>
          <div className="orb-ws-pill">
            <span className="orb-ws-dot" style={{ background: wsConnected ? 'var(--hw-led-green)' : 'var(--hw-led-amber)' }} />
            <span>{wsConnected ? t('orb.wsConnected') : t('orb.wsConnecting')}</span>
          </div>
        </div>
      </div>

      {snapshot?.orb_local_mode_notice && (
        <div className="d-integration-message" style={{ marginBottom: 12 }}>
          <strong>{t('orb.localModeNoticeTitle')}:</strong> {snapshot.orb_local_mode_notice}
        </div>
      )}

      <div className="orb-grid">
        {/* ── Left: Discussion 0.96" OLED Prototype OR Virtual Ø95mm Focus Orb ── */}
        <div className="d-card orb-stage-card">
          {viewMode === 'prototype' ? (
            <div className="orb-oled-bezel">
              <div style={{ fontSize: 10, color: 'var(--hw-oled-dim)', letterSpacing: '0.06em' }}>
                ESP32-S3 N16R8 · SSD1306 128×64 (0x3C) · r=31 MASK
              </div>
              <div className="orb-oled-glass" onClick={handleScreenTapGesture} title={t('orb.touchHint')}>
                <div className="orb-oled-circle">
                  <span className="orb-oled-pill">
                    {fwState === 'focusing' && block ? `FOC ${block.step_index}/${block.total_steps}` : t(`orb.state.${orbState}`, fwState.toUpperCase())}
                  </span>
                  <span className="orb-oled-title" dir="auto">
                    {block ? (block.task_title || block.block_title) : (oled.profile || t('orb.oledReady'))}
                  </span>
                  <span className="orb-oled-timer">
                    {fwState === 'step_complete'
                      ? `✓ ${t('orb.oledDone')}`
                      : fwState === 'session_complete'
                        ? t('orb.oledEnd')
                        : (fwState === 'idle' && (displaySeconds === null || displaySeconds === undefined))
                          ? t('orb.oledReady')
                          : formatTimer(displaySeconds)}
                  </span>
                  <div className="orb-oled-bar">
                    <div className="orb-oled-bar-fill" style={{ width: `${oledProgressPct}%` }} />
                  </div>
                  <div className="orb-oled-icons">
                    <span className={`orb-oled-icon${holdingVoice || orbState === 'voice_ingestion' ? ' orb-oled-icon--on' : ''}`}>M</span>
                    <span className={`orb-oled-icon${device?.presence_active ?? true ? ' orb-oled-icon--on' : ''}`}>P</span>
                    <span className={`orb-oled-icon${checklist.scanned_count > 0 ? ' orb-oled-icon--on' : ''}`}>R</span>
                  </div>
                </div>
              </div>
              <div style={{ fontSize: 10, color: 'var(--hw-oled-subtle)', textAlign: 'center' }}>
                Buzzer GPIO17 (Active/Passive) · Motor GPIO18 (PN2222)
              </div>
            </div>
          ) : (
            <div className="orb-chassis">
              <div
                className={`orb-led-ring orb-led-ring--${led.pattern || 'off_dim'}`}
                style={{
                  '--orb-led-color': led.color || 'var(--hw-led-cyan)',
                  '--orb-led-opacity': (led.brightness ?? 80) / 100,
                }}
              />
              <button
                type="button"
                className={`orb-screen${device && !device.presence_active ? ' orb-screen--dim' : ''}`}
                onClick={handleScreenTapGesture}
                disabled={busy}
                title={t('orb.touchHint')}
              >
                <span className={`orb-mode-tag orb-mode-tag--${orbState}`}>
                  {t(`orb.state.${orbState}`, orbState)}
                </span>
                <span className="orb-timer-readout">
                  {formatTimer(displaySeconds)}
                </span>
                <span className="orb-step-title" dir="auto">
                  {block
                    ? t('orb.stepOfTotal', { index: block.step_index, total: block.total_steps, title: block.block_title || block.task_title })
                    : t('orb.queueEmptyHold')}
                </span>
                <span className="orb-metric-sub">
                  {snapshot?.mode === 'focused' ? `⚡ ${t('orb.modeFocused')}` : `🌿 ${t('orb.modeChill')}`} · PINCH {block ? block.pinch_score : '—'}
                </span>
              </button>
            </div>
          )}

          <div className="orb-touch-hint">
            {t('orb.touchHint')}
          </div>

          {snapshot?.last_spoken_tip && (
            <div className="d-integration-message" style={{ width: '100%', fontSize: 12 }} dir="auto">
              💬 {snapshot.last_spoken_tip}
            </div>
          )}

          <div className="orb-controls-grid">
            <button
              className={`d-btn ${holdingVoice ? 'd-btn--primary' : 'd-btn--secondary'}`}
              onMouseDown={startVoiceHold}
              onMouseUp={stopVoiceHold}
              onMouseLeave={() => { if (holdingVoice) stopVoiceHold(); }}
            >
              {holdingVoice ? `🎙 ${t('orb.releaseToSend')}` : `🎙 ${t('orb.holdVoice')}`}
            </button>
            <button className="d-btn d-btn--secondary" onClick={handleImStuck} disabled={busy || !block}>
              🧩 {t('orb.doubleTapStuck')}
            </button>
            <button className="d-btn d-btn--secondary" onClick={async () => {
              const res = await api.extendOrbTime({ extra_minutes: 5 });
              setSnapshot(res.snapshot);
              setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
              playTtsPayload(res.tts);
            }}>
              ⏳ {t('orb.longPressPlus5')}
            </button>
            <button className="d-btn d-btn--secondary" onClick={async () => {
              const res = await api.triggerOrbOvertime();
              setSnapshot(res.snapshot);
              setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
              playTtsPayload(res.tts);
            }}>
              🔔 {t('orb.simOvertime')}
            </button>
          </div>

          <div className="orb-phys-row">
            {[
              { id: 'done', label: t('orb.btnDone') },
              { id: 'next', label: t('orb.btnNext') },
              { id: 'focus', label: t('orb.btnFocus') },
              { id: 'mode', label: led.alerts_muted ? t('orb.btnUnmute') : t('orb.btnSilence') },
            ].map(btn => (
              <button
                key={btn.id}
                className="d-btn d-btn--secondary"
                style={{ fontSize: 11, padding: '6px 4px' }}
                onClick={async () => {
                  const res = await api.sendOrbButton(btn.id);
                  applyOrbActionResponse(res);
                }}
              >
                {btn.label}
              </button>
            ))}
          </div>

          <div style={{ display: 'flex', gap: 6, width: '100%' }}>
            <button
              className="d-btn d-btn--secondary"
              style={{ flex: 1, fontSize: 11, padding: '6px 4px' }}
              onClick={async () => applyOrbActionResponse(
                orbState === 'paused' ? await api.resumeOrbSession() : await api.pauseOrbSession()
              )}
            >
              {orbState === 'paused' ? `▶ ${t('common.resume')}` : `⏸ ${t('common.pause')}`}
            </button>
            <button
              className="d-btn d-btn--secondary"
              style={{ flex: 1, fontSize: 11, padding: '6px 4px' }}
              onClick={async () => applyOrbActionResponse(await api.endOrbSession())}
            >
              ⏹ {t('orb.endSession')}
            </button>
          </div>

          <div style={{ width: '100%' }}>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 4 }}>{t('orb.hwButtonsLabel')}</div>
            <div className="orb-7btn-pad">
              {HARDWARE_7_BUTTON_KEYS.map(b => (
                <button
                  key={b.id}
                  title={t(b.titleKey)}
                  className="d-btn d-btn--secondary"
                  style={{ fontSize: 10, padding: '5px 4px' }}
                  onClick={async () => {
                    try {
                      applyOrbActionResponse(await api.sendOrbButton(b.id));
                    } catch (err) {
                      pushToast?.(err?.response?.data?.detail || `Button ${b.id}`, 'error');
                    }
                  }}
                >
                  {t(b.labelKey)}
                </button>
              ))}
            </div>
          </div>

          <div style={{ width: '100%' }}>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 4 }}>{t('orb.voiceCommandsLabel')}</div>
            <div className="orb-voice-cmd-grid">
              {VOICE_COMMAND_IDS.map(cmdId => {
                const label = t(`orb.cmd.${cmdId}`);
                return (
                  <button
                    key={cmdId}
                    className="d-pill"
                    style={{ fontSize: 10, padding: '3px 8px' }}
                    onClick={async () => {
                      try {
                        applyOrbActionResponse(await api.sendOrbVoiceCommand({ command: cmdId }));
                        pushToast?.(label, 'success', 2000);
                      } catch (err) {
                        pushToast?.(err?.response?.data?.detail || label, 'error');
                      }
                    }}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </div>

          <div style={{ display: 'flex', gap: 8, width: '100%', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ fontSize: 12, color: 'var(--text2)' }}>{t('orb.pirSensor')}</span>
            <button
              className="d-pill active"
              onClick={async () => {
                const res = await api.sendOrbPresence(!(device?.presence_active ?? true));
                setSnapshot(res.snapshot);
              }}
            >
              {device?.presence_active ?? true ? `👁 ${t('orb.pirAwake')}` : `🌙 ${t('orb.pirDimmed')}`}
            </button>
          </div>
        </div>

        {/* ── Right: Phase 2 Checklist + Door Node + Device Pairing & Safety ── */}
        <div className="orb-right-col">
          {/* Phase 2: Leave-Home RFID Checklist + Wireless Door Node */}
          <div className="d-card" style={{ gap: 12 }}>
            <div className="d-card-header" style={{ justifyContent: 'space-between' }}>
              <span>🚪 {t('orb.checklistTitle')}</span>
              <span className="d-badge">{t('orb.checklistReady', { scanned: checklist.scanned_count, armed: checklist.armed_count })}</span>
            </div>

            <form onSubmit={handleAddChecklist} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input
                className="d-input"
                style={{ flex: '1 1 150px' }}
                placeholder={t('orb.checklistItemPlaceholder')}
                value={itemName}
                onChange={e => setItemName(e.target.value)}
              />
              <input
                className="d-input"
                style={{ flex: '1 1 130px' }}
                placeholder={t('orb.checklistUidPlaceholder')}
                value={itemUid}
                onChange={e => setItemUid(e.target.value)}
              />
              <button className="d-btn d-btn--primary" type="submit" disabled={!itemName.trim()}>{t('orb.addItem')}</button>
            </form>

            {unknownScannedUid && (
              <div className="orb-token-box">
                {t('orb.unknownRfid', { uid: unknownScannedUid })}
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {checklist.items.length === 0 ? (
                <div className="d-task-empty" style={{ padding: 12 }}>{t('orb.checklistEmpty')}</div>
              ) : (
                checklist.items.map(item => (
                  <div key={item.id} className={`orb-checklist-row${item.is_scanned ? ' scanned' : ''}`}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13 }} dir="auto">
                        {item.is_scanned ? '✅' : (item.is_armed ? '⏳' : '▫️')} {item.name}
                      </div>
                      <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                        UID: {item.rfid_uid || t('orb.unassigned')} · {item.is_armed ? t('orb.armed') : t('orb.disarmed')}
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {item.rfid_uid && (
                        <button className="d-btn d-btn--secondary" style={{ fontSize: 11, padding: '5px 8px' }} onClick={() => handleScanUid(item.rfid_uid)}>
                          {t('orb.scanRfid')}
                        </button>
                      )}
                      <button
                        className="d-btn d-btn--secondary"
                        style={{ fontSize: 11, padding: '5px 8px' }}
                        onClick={async () => {
                          const res = await api.updateChecklistItem(item.id, { is_scanned: !item.is_scanned });
                          setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
                        }}
                      >
                        {item.is_scanned ? t('orb.unmark') : t('orb.mark')}
                      </button>
                      <button
                        className="d-btn d-btn--secondary"
                        style={{ fontSize: 11, padding: '5px 8px' }}
                        onClick={async () => {
                          const res = await api.deleteChecklistItem(item.id);
                          setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
                        }}
                      >
                        ✕
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>

            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 4 }}>
              <input
                className="d-input"
                style={{ flex: '1 1 150px' }}
                placeholder={t('orb.simRfidPlaceholder')}
                value={manualScanUid}
                onChange={e => setManualScanUid(e.target.value)}
              />
              <button className="d-btn d-btn--secondary" onClick={() => handleScanUid(manualScanUid)} disabled={!manualScanUid.trim()}>
                {t('orb.testScan')}
              </button>
              <button className="d-btn d-btn--secondary" onClick={async () => {
                const res = await api.resetChecklist();
                setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
              }}>
                {t('orb.resetScans')}
              </button>
              <button className="d-btn d-btn--primary" onClick={handleDoorTest}>
                🚪 {t('orb.simulateDoorOpen')}
              </button>
            </div>

            {lastDoorResult && (
              <div className="d-integration-message" dir="auto" style={{
                borderColor: lastDoorResult.alert_triggered ? 'rgba(245,158,11,0.5)' : 'rgba(81,207,102,0.4)',
                color: lastDoorResult.alert_triggered ? 'var(--hw-led-amber-soft)' : 'var(--hw-led-green)',
              }}>
                {lastDoorResult.message}
              </div>
            )}
          </div>

          {/* Safety Settings & Hardware Pairing */}
          <div className="d-card" style={{ gap: 12 }}>
            <div className="d-card-header"><span>🛡 {t('orb.safetyTitle')}</span></div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 13, gap: 8, flexWrap: 'wrap' }}>
                <span>{t('orb.maxBrightness', { pct: device?.brightness_limit ?? 80 })}</span>
                <input
                  type="range"
                  min="10"
                  max="100"
                  value={device?.brightness_limit ?? 80}
                  onChange={e => updateSafety({ brightness_limit: Number(e.target.value) })}
                />
              </label>
              <label className="d-toggle-row">
                <span>{t('orb.quietHours', { start: device?.quiet_start || '22:00', end: device?.quiet_end || '07:00' })}</span>
                <input
                  type="checkbox"
                  checked={!!device?.quiet_hours_enabled}
                  onChange={e => updateSafety({ quiet_hours_enabled: e.target.checked })}
                />
              </label>
              <label className="d-toggle-row">
                <span>{t('orb.silenceAllAlerts')}</span>
                <input
                  type="checkbox"
                  checked={!!device?.alerts_muted}
                  onChange={e => updateSafety({ alerts_muted: e.target.checked })}
                />
              </label>
            </div>

            <div className="d-card-header" style={{ marginTop: 8 }}><span>🔌 {t('orb.pairTitle')}</span></div>
            <form onSubmit={handlePairDevice} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input
                className="d-input"
                style={{ flex: '1 1 160px' }}
                value={pairName}
                onChange={e => setPairName(e.target.value)}
                placeholder={t('orb.deviceNamePlaceholder')}
              />
              <select className="d-input" style={{ width: 'auto' }} value={pairType} onChange={e => setPairType(e.target.value)}>
                <option value="focus_orb">{t('orb.typeFocusOrb')}</option>
                <option value="door_node">{t('orb.typeDoorNode')}</option>
              </select>
              <button className="d-btn d-btn--primary" type="submit">{t('orb.generateToken')}</button>
            </form>

            {pairedSecret && (
              <div className="orb-token-box">
                <div><strong>{t('orb.deviceTokenOnce')}</strong> <code>{pairedSecret.device_token}</code></div>
                <div style={{ marginTop: 4 }}><strong>{t('orb.wsUrlLabel')}</strong> <code>{`${getWsBaseUrl()}/ws/orb?token=${pairedSecret.device_token}`}</code></div>
              </div>
            )}

            <div style={{ fontSize: 12, color: 'var(--text3)' }}>
              {t('orb.pairedDevices')} {devices.map(d => `${d.name} (${d.device_type}, ${d.token_hint}${d.is_online ? ', online' : ''})`).join(' · ') || t('common.none')}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
