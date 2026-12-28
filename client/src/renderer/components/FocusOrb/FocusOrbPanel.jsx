import React, { useCallback, useEffect, useRef, useState } from 'react';
import './FocusOrb.css';
import api from '../../services/api';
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

const STATE_LABELS = {
  idle: 'IDLE',
  surplus_focus: 'SURPLUS FOCUS',
  paused: 'PAUSED',
  overtime_alarm: 'OVERTIME',
  voice_ingestion: 'VOICE CAPTURE',
  arcade_payout: 'ARCADE PAYOUT',
  session_complete: 'SESSION DONE',
};

const HARDWARE_7_BUTTONS = [
  { id: 'ok', label: 'OK (42)', title: 'Start / Pause / Resume (Long press: End)' },
  { id: 'left', label: 'Left (40)', title: 'Complete current step' },
  { id: 'right', label: 'Right (41)', title: 'Next step' },
  { id: 'up', label: 'Up (39)', title: 'Add 5 minutes' },
  { id: 'down', label: 'Down (38)', title: 'Help / Split step' },
  { id: 'menu', label: 'Menu (1)', title: 'End session' },
  { id: 'back', label: 'Back (2)', title: 'Return to idle' },
];

const VOICE_COMMANDS_LIST = [
  { id: 'start', label: 'Start' },
  { id: 'pause', label: 'Pause' },
  { id: 'resume', label: 'Resume' },
  { id: 'next', label: 'Next' },
  { id: 'done', label: 'Done' },
  { id: 'help', label: 'Help' },
  { id: 'more_time', label: 'More Time' },
  { id: 'end', label: 'End' },
];

export default function FocusOrbPanel({ onSyncDashboard, pushToast }) {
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
  const led = snapshot?.led_profile || { pattern: 'off_dim', color: '#27dddf', brightness: 80, alerts_muted: false };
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
          <h1 className="d-h1">Focus Orb Companion</h1>
          <p className="d-sub">Physical single-focus simulator, ESP32-S3 pairing, PCM16/TTS audio &amp; Leave-Home door radar.</p>
        </div>
        <div className="orb-view-switch">
          <button
            className={`d-pill${viewMode === 'prototype' ? ' active' : ''}`}
            onClick={() => setViewMode('prototype')}
          >
            0.96&quot; Prototype
          </button>
          <button
            className={`d-pill${viewMode === 'orb' ? ' active' : ''}`}
            onClick={() => setViewMode('orb')}
          >
            Round Orb
          </button>
          <div className="orb-ws-pill">
            <span className="orb-ws-dot" style={{ background: wsConnected ? '#51cf66' : '#f59e0b' }} />
            <span>{wsConnected ? 'WS /api/v1/ws/orb Connected' : 'Connecting /ws/orb…'}</span>
          </div>
        </div>
      </div>

      <div className="orb-grid">
        {/* ── Left: Discussion 0.96" OLED Prototype OR Virtual Ø95mm Focus Orb ── */}
        <div className="d-card orb-stage-card">
          {viewMode === 'prototype' ? (
            <div className="orb-oled-bezel">
              <div style={{ fontSize: 10, color: '#94a3b8', letterSpacing: '0.06em' }}>
                ESP32-S3 N16R8 · SSD1306 128×64 (0x3C) · r=31 MASK
              </div>
              <div className="orb-oled-glass" onClick={handleScreenTapGesture} title="Click OLED: Start / Complete Step">
                <div className="orb-oled-circle">
                  <span className="orb-oled-pill">
                    {fwState === 'focusing' && block ? `FOC ${block.step_index}/${block.total_steps}` : fwState.toUpperCase()}
                  </span>
                  <span className="orb-oled-title">
                    {block ? (block.task_title || block.block_title) : (oled.profile || 'OK:START')}
                  </span>
                  <span className="orb-oled-timer">
                    {fwState === 'step_complete'
                      ? '✓ DONE'
                      : fwState === 'session_complete'
                        ? 'END'
                        : (fwState === 'idle' && (displaySeconds === null || displaySeconds === undefined))
                          ? 'READY'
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
              <div style={{ fontSize: 10, color: '#64748b', textAlign: 'center' }}>
                Buzzer GPIO17 (Active/Passive) · Motor GPIO18 (PN2222)
              </div>
            </div>
          ) : (
            <div className="orb-chassis">
              <div
                className={`orb-led-ring orb-led-ring--${led.pattern || 'off_dim'}`}
                style={{
                  '--orb-led-color': led.color || '#27dddf',
                  '--orb-led-opacity': (led.brightness ?? 80) / 100,
                }}
              />
              <button
                type="button"
                className={`orb-screen${device && !device.presence_active ? ' orb-screen--dim' : ''}`}
                onClick={handleScreenTapGesture}
                disabled={busy}
                title="Single tap: Start / Complete · Double tap: I'm Stuck"
              >
                <span className={`orb-mode-tag orb-mode-tag--${orbState}`}>
                  {STATE_LABELS[orbState] || orbState}
                </span>
                <span className="orb-timer-readout">
                  {formatTimer(displaySeconds)}
                </span>
                <span className="orb-step-title">
                  {block
                    ? `Step ${block.step_index}/${block.total_steps}: ${block.block_title || block.task_title}`
                    : 'Queue empty — hold to brain-dump'}
                </span>
                <span className="orb-metric-sub">
                  {snapshot?.mode === 'focused' ? '⚡ Focused' : '🌿 Chill'} · PINCH {block ? block.pinch_score : '—'}
                </span>
              </button>
            </div>
          )}

          <div className="orb-touch-hint">
            Tap Orb: Start/Done · Double-Tap: I&apos;m Stuck (Split 3x) · Hold Mic: Voice Brain-Dump
          </div>

          {snapshot?.last_spoken_tip && (
            <div className="d-integration-message" style={{ width: '100%', fontSize: 12 }}>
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
              {holdingVoice ? '🎙 Release to Send' : '🎙 Hold Voice (PCM16)'}
            </button>
            <button className="d-btn d-btn--secondary" onClick={handleImStuck} disabled={busy || !block}>
              🧩 Double-Tap Stuck
            </button>
            <button className="d-btn d-btn--secondary" onClick={async () => {
              const res = await api.extendOrbTime({ extra_minutes: 5 });
              setSnapshot(res.snapshot);
              setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
              playTtsPayload(res.tts);
            }}>
              ⏳ Long Press +5m
            </button>
            <button className="d-btn d-btn--secondary" onClick={async () => {
              const res = await api.triggerOrbOvertime();
              setSnapshot(res.snapshot);
              setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
              playTtsPayload(res.tts);
            }}>
              🔔 Sim Overtime
            </button>
          </div>

          <div className="orb-phys-row">
            {['done', 'next', 'focus', 'mode'].map(btn => (
              <button
                key={btn}
                className="d-btn d-btn--secondary"
                style={{ fontSize: 11, padding: '6px 4px', textTransform: 'uppercase' }}
                onClick={async () => {
                  const res = await api.sendOrbButton(btn);
                  applyOrbActionResponse(res);
                }}
              >
                {btn === 'mode' ? (led.alerts_muted ? 'Unmute' : 'Silence') : btn}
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
              {orbState === 'paused' ? '▶ Resume' : '⏸ Pause'}
            </button>
            <button
              className="d-btn d-btn--secondary"
              style={{ flex: 1, fontSize: 11, padding: '6px 4px' }}
              onClick={async () => applyOrbActionResponse(await api.endOrbSession())}
            >
              ⏹ End Session
            </button>
          </div>

          <div style={{ width: '100%' }}>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 4 }}>7 Hardware Buttons (GPIO):</div>
            <div className="orb-7btn-pad">
              {HARDWARE_7_BUTTONS.map(b => (
                <button
                  key={b.id}
                  title={b.title}
                  className="d-btn d-btn--secondary"
                  style={{ fontSize: 10, padding: '5px 4px' }}
                  onClick={async () => {
                    try {
                      applyOrbActionResponse(await api.sendOrbButton(b.id));
                    } catch (err) {
                      pushToast?.(err?.response?.data?.detail || `Button ${b.id} unavailable`, 'error');
                    }
                  }}
                >
                  {b.label}
                </button>
              ))}
            </div>
          </div>

          <div style={{ width: '100%' }}>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 4 }}>8 Voice Commands (Mic / Test):</div>
            <div className="orb-voice-cmd-grid">
              {VOICE_COMMANDS_LIST.map(cmd => (
                <button
                  key={cmd.id}
                  className="d-pill"
                  style={{ fontSize: 10, padding: '3px 8px' }}
                  onClick={async () => {
                    try {
                      applyOrbActionResponse(await api.sendOrbVoiceCommand({ command: cmd.id }));
                      pushToast?.(`Voice cmd: ${cmd.label}`, 'success', 2000);
                    } catch (err) {
                      pushToast?.(err?.response?.data?.detail || `Command ${cmd.label} failed`, 'error');
                    }
                  }}
                >
                  {cmd.label}
                </button>
              ))}
            </div>
          </div>

          <div style={{ display: 'flex', gap: 8, width: '100%', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 12, color: 'var(--text2)' }}>PIR Presence Sensor</span>
            <button
              className="d-pill active"
              onClick={async () => {
                const res = await api.sendOrbPresence(!(device?.presence_active ?? true));
                setSnapshot(res.snapshot);
              }}
            >
              {device?.presence_active ?? true ? '👁 Awake (Present)' : '🌙 Dimmed (Away)'}
            </button>
          </div>
        </div>

        {/* ── Right: Phase 2 Checklist + Door Node + Device Pairing & Safety ── */}
        <div className="orb-right-col">
          {/* Phase 2: Leave-Home RFID Checklist + Wireless Door Node */}
          <div className="d-card" style={{ gap: 12 }}>
            <div className="d-card-header" style={{ justifyContent: 'space-between' }}>
              <span>🚪 Leave-Home RFID Checklist &amp; Door Node (Phase 2)</span>
              <span className="d-badge">{checklist.scanned_count}/{checklist.armed_count} Ready</span>
            </div>

            <form onSubmit={handleAddChecklist} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input
                className="d-input"
                style={{ flex: '1 1 150px' }}
                placeholder="Essential item (e.g. Keys, Wallet)"
                value={itemName}
                onChange={e => setItemName(e.target.value)}
              />
              <input
                className="d-input"
                style={{ flex: '1 1 130px' }}
                placeholder="RFID UID (e.g. 04:A1:B2:C3)"
                value={itemUid}
                onChange={e => setItemUid(e.target.value)}
              />
              <button className="d-btn d-btn--primary" type="submit" disabled={!itemName.trim()}>Add Item</button>
            </form>

            {unknownScannedUid && (
              <div className="orb-token-box">
                Detected unregistered RFID tag <strong>{unknownScannedUid}</strong> — add or edit an item above with this UID to bind it.
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {checklist.items.length === 0 ? (
                <div className="d-task-empty" style={{ padding: 12 }}>No essentials registered yet. Add Keys, Wallet, or ID above.</div>
              ) : (
                checklist.items.map(item => (
                  <div key={item.id} className={`orb-checklist-row${item.is_scanned ? ' scanned' : ''}`}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>
                        {item.is_scanned ? '✅' : (item.is_armed ? '⏳' : '▫️')} {item.name}
                      </div>
                      <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                        UID: {item.rfid_uid || 'Unassigned'} · {item.is_armed ? 'Armed' : 'Disarmed'}
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 6 }}>
                      {item.rfid_uid && (
                        <button className="d-btn d-btn--secondary" style={{ fontSize: 11, padding: '5px 8px' }} onClick={() => handleScanUid(item.rfid_uid)}>
                          Scan RFID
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
                        {item.is_scanned ? 'Unmark' : 'Mark'}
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
                placeholder="Simulate raw RFID UID scan…"
                value={manualScanUid}
                onChange={e => setManualScanUid(e.target.value)}
              />
              <button className="d-btn d-btn--secondary" onClick={() => handleScanUid(manualScanUid)} disabled={!manualScanUid.trim()}>
                Test Scan
              </button>
              <button className="d-btn d-btn--secondary" onClick={async () => {
                const res = await api.resetChecklist();
                setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
              }}>
                Reset Scans
              </button>
              <button className="d-btn d-btn--primary" onClick={handleDoorTest}>
                🚪 Simulate Door Open
              </button>
            </div>

            {lastDoorResult && (
              <div className="d-integration-message" style={{
                borderColor: lastDoorResult.alert_triggered ? 'rgba(245,158,11,0.5)' : 'rgba(81,207,102,0.4)',
                color: lastDoorResult.alert_triggered ? '#fbbf24' : '#51cf66',
              }}>
                {lastDoorResult.message}
              </div>
            )}
          </div>

          {/* Safety Settings & Hardware Pairing */}
          <div className="d-card" style={{ gap: 12 }}>
            <div className="d-card-header"><span>🛡 Non-Strobe Safety &amp; Quiet Hours</span></div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 13 }}>
                <span>Max LED Brightness ({device?.brightness_limit ?? 80}%)</span>
                <input
                  type="range"
                  min="10"
                  max="100"
                  value={device?.brightness_limit ?? 80}
                  onChange={e => updateSafety({ brightness_limit: Number(e.target.value) })}
                />
              </label>
              <label className="d-toggle-row">
                <span>Quiet Hours ({device?.quiet_start || '22:00'} – {device?.quiet_end || '07:00'})</span>
                <input
                  type="checkbox"
                  checked={!!device?.quiet_hours_enabled}
                  onChange={e => updateSafety({ quiet_hours_enabled: e.target.checked })}
                />
              </label>
              <label className="d-toggle-row">
                <span>Silence All Orb Audio Alerts</span>
                <input
                  type="checkbox"
                  checked={!!device?.alerts_muted}
                  onChange={e => updateSafety({ alerts_muted: e.target.checked })}
                />
              </label>
            </div>

            <div className="d-card-header" style={{ marginTop: 8 }}><span>🔌 Pair Hardware Node (ESP32-S3 / Door Node)</span></div>
            <form onSubmit={handlePairDevice} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input
                className="d-input"
                style={{ flex: '1 1 160px' }}
                value={pairName}
                onChange={e => setPairName(e.target.value)}
                placeholder="Device name"
              />
              <select className="d-input" style={{ width: 'auto' }} value={pairType} onChange={e => setPairType(e.target.value)}>
                <option value="focus_orb">Focus Orb</option>
                <option value="door_node">Door Node</option>
              </select>
              <button className="d-btn d-btn--primary" type="submit">Generate Token</button>
            </form>

            {pairedSecret && (
              <div className="orb-token-box">
                <div><strong>Device Token (copy once):</strong> <code>{pairedSecret.device_token}</code></div>
                <div style={{ marginTop: 4 }}><strong>WebSocket URL:</strong> <code>{`${getWsBaseUrl()}/ws/orb?token=${pairedSecret.device_token}`}</code></div>
              </div>
            )}

            <div style={{ fontSize: 12, color: 'var(--text3)' }}>
              Paired devices: {devices.map(d => `${d.name} (${d.device_type}, ${d.token_hint}${d.is_online ? ', online' : ''})`).join(' · ') || 'None'}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
