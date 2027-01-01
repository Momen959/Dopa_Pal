import React, { useCallback, useEffect, useRef, useState } from 'react';
import './FocusOrb.css';
import api from '../../services/api';
import { useLanguage } from '../../contexts/LanguageContext';
import { useTheme } from '../../contexts/ThemeContext';
import { connectDopaPalSocket, getWsBaseUrl, playOrbTtsPayload } from '../../services/wsClient';
import {
  OrbLeaveHomeEmptySurface,
  OrbLeaveHomeSurface,
  OrbPrototypeSurface,
  OrbRoundViewSurface,
  OrbStatesSurface,
} from './OrbSurfaces7a';
import {
  OrbDisplaySurface,
  OrbLocalModeSurface,
  OrbSafetyPairingSurface,
} from './OrbSurfaces7b';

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

export default function FocusOrbPanel({ onSyncDashboard, pushToast }) {
  const { t, dir, direction } = useLanguage();
  const { orbMaterial, orbPalette, reducedMotion } = useTheme();
  const effectiveDir = dir || direction || 'ltr';
  const [snapshot, setSnapshot] = useState(null);
  const [devices, setDevices] = useState([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [displaySeconds, setDisplaySeconds] = useState(null);
  const [busy, setBusy] = useState(false);
  const [holdingVoice, setHoldingVoice] = useState(false);
  const [pairedSecret, setPairedSecret] = useState(null);
  const [pairName, setPairName] = useState('Focus Orb ESP32');
  const [pairType, setPairType] = useState('focus_orb');
  const [subView, setSubView] = useState('prototype'); // 'prototype' | 'round' | 'states' | 'leave-home' | 'safety'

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
          pushToastRef.current?.(data?.transcript || '', 'success', 3800);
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

  useEffect(() => {
    if (!snapshot?.session?.is_running) return;
    const timerId = setInterval(() => {
      setDisplaySeconds(prev => (prev === null || prev === undefined ? null : prev - 1));
    }, 1000);
    return () => clearInterval(timerId);
  }, [snapshot?.session?.is_running, snapshot?.session?.active_sub_block_id]);

  const orbState = snapshot?.orb_state || 'idle';
  const fwState = snapshot?.firmware_state || 'idle';
  const oled = snapshot?.oled || {};
  const led = snapshot?.led_profile || { pattern: 'off_dim', brightness: 80, alerts_muted: false };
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

  const handleImStuck = async () => {
    setBusy(true);
    try {
      const res = await api.triggerOrbStuck();
      setSnapshot(res.snapshot);
      setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
      playTtsPayload(res.tts);
      syncDashboardRef.current?.();
    } catch (err) {
      pushToast?.(err?.response?.data?.detail || t('orb.doubleTapStuck'), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleScreenTapGesture = async () => {
    tapCountRef.current += 1;
    if (tapCountRef.current === 1) {
      tapTimerRef.current = setTimeout(async () => {
        tapCountRef.current = 0;
        setBusy(true);
        try {
          if (orbState === 'surplus_focus' || orbState === 'overtime_alarm') {
            const res = await api.completeOrbStep();
            setSnapshot(res.snapshot);
            playTtsPayload(res.fanfare || res.tts);
            onSyncDashboard?.();
          } else {
            const res = await api.startOrbSession();
            setSnapshot(res.snapshot);
            setDisplaySeconds(res.snapshot?.session?.remaining_seconds ?? null);
            playTtsPayload(res.tts);
          }
        } catch (err) {
          pushToast?.(err?.response?.data?.detail || t('orb.oledReady'), 'error');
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
      pushToast?.(t('orb.holdVoice'), 'error');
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
      cap.stream.getTracks().forEach(track => track.stop());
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
      pushToast?.(t('orb.safetyTitle'), 'error');
    }
  };

  const handlePairDevice = async (e) => {
    e.preventDefault();
    try {
      const res = await api.pairOrbDevice(pairName, pairType);
      setPairedSecret(res);
      setDevices(prev => [...prev, res.device]);
    } catch {
      pushToast?.(t('orb.pairTitle'), 'error');
    }
  };

  const handleAddChecklist = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (!itemName.trim()) return;
    try {
      const res = await api.createChecklistItem({ name: itemName.trim(), rfid_uid: itemUid.trim() || null, is_armed: true });
      setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
      setItemName('');
      setItemUid('');
    } catch {
      pushToast?.(t('orb.addItem'), 'error');
    }
  };

  const handleScanUid = async (uid) => {
    if (!uid || !uid.trim()) return;
    try {
      const res = await api.scanRfidTag(uid.trim());
      setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
      playTtsPayload(res.tts);
      if (res.matched) {
        setUnknownScannedUid(null);
      } else {
        setUnknownScannedUid(res.rfid_uid);
      }
      setManualScanUid('');
    } catch {
      pushToast?.(t('orb.scanRfid'), 'error');
    }
  };

  const handleDoorTest = async () => {
    try {
      const res = await api.sendDoorEvent('door_opened');
      setLastDoorResult(res);
      if (res?.snapshot) setSnapshot(res.snapshot);
      playTtsPayload(res.tts);
    } catch {
      pushToast?.(t('orb.simulateDoorOpen'), 'error');
    }
  };

  const resolvedClock = fwState === 'step_complete'
    ? t('orb.oledDone')
    : fwState === 'session_complete'
      ? t('orb.oledEnd')
      : (fwState === 'idle' && (displaySeconds === null || displaySeconds === undefined))
        ? t('orb.oledReady')
        : formatTimer(displaySeconds);

  const ringTone = orbState === 'overtime_alarm'
    ? 'overtime'
    : orbState === 'paused' || orbState === 'idle'
      ? 'muted'
      : 'plum';

  return (
    <div className="dp-orb-shell" dir={effectiveDir}>
      <nav className="dp-orb-subnav" aria-label={t('orb.title')}>
        {[
          { id: 'prototype', label: t('orb.viewPrototype') },
          { id: 'round', label: t('orb.viewRound') },
          { id: 'states', label: t('orb.tabStates') },
          { id: 'leave-home', label: t('orb.tabLeaveHome') },
          { id: 'safety', label: t('orb.tabSafety') },
          { id: 'local', label: t('orb.tabLocalMode') },
          { id: 'display', label: t('orb.tabDisplay') },
        ].map((item) => (
          <button
            key={item.id}
            type="button"
            className={`dp-orb-subnav-tab${subView === item.id ? ' is-active' : ''}`}
            onClick={() => setSubView(item.id)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {snapshot?.orb_local_mode_notice && (
        <div className="dp-orb-banner-blush" style={{ margin: '12px 56px 0 28px' }}>
          <span className="dp-orb-pill-clay">{t('orb.localModeNoticeTitle')}</span>
          <span className="dp-orb-banner-text" dir="auto">{snapshot.orb_local_mode_notice}</span>
        </div>
      )}

      {subView === 'prototype' && (
        <OrbPrototypeSurface
          busyState={holdingVoice || orbState === 'voice_ingestion'}
          wsConnected={wsConnected}
          stateTag={t(`orb.state.${orbState}`)}
          taskTitle={block ? (block.task_title || block.block_title) : (oled.profile || t('orb.oledReady'))}
          timerText={resolvedClock}
          progressPct={oledProgressPct}
          micActive={holdingVoice || orbState === 'voice_ingestion'}
          pirAwake={device?.presence_active ?? true}
          rfidActive={checklist.scanned_count > 0}
          lastSpokenTip={snapshot?.last_spoken_tip || t('orb.oledReady')}
          alertsMuted={Boolean(led.alerts_muted)}
          subView="prototype"
          onSelectSubView={(v) => setSubView(v)}
          onTapScreen={handleScreenTapGesture}
          onVoiceStart={startVoiceHold}
          onVoiceEnd={stopVoiceHold}
          onStuck={handleImStuck}
          onPlus5={async () => {
            const res = await api.extendOrbTime({ extra_minutes: 5 });
            applyOrbActionResponse(res);
          }}
          onDone={async () => applyOrbActionResponse(await api.sendOrbButton('done'))}
          onNext={async () => applyOrbActionResponse(await api.sendOrbButton('next'))}
          onFocus={async () => applyOrbActionResponse(await api.sendOrbButton('focus'))}
          onToggleSilence={async () => applyOrbActionResponse(await api.sendOrbButton('mode'))}
          onEndSession={async () => applyOrbActionResponse(await api.endOrbSession())}
          onTogglePir={async () => {
            const res = await api.sendOrbPresence(!(device?.presence_active ?? true));
            setSnapshot(res.snapshot);
          }}
          t={t}
          dir={effectiveDir}
        />
      )}

      {subView === 'round' && (
        <OrbRoundViewSurface
          progress={oledProgressPct / 100}
          ringTone={ringTone}
          tag={snapshot?.mode === 'focused' ? t('orb.tagFocused') : t('orb.tagChill')}
          tagTone={orbState === 'overtime_alarm' ? 'clay' : snapshot?.mode === 'focused' ? 'sage' : 'sand'}
          timer={formatTimer(displaySeconds)}
          stepTitle={
            block
              ? t('orb.stepOfTotal', { index: block.step_index, total: block.total_steps, title: block.block_title || block.task_title })
              : t('orb.queueEmptyHold')
          }
          meta={`PINCH ${block ? block.pinch_score : '—'}`}
          onTapDial={busy ? undefined : handleScreenTapGesture}
          onPressButton={async (btnId) => {
            try {
              applyOrbActionResponse(await api.sendOrbButton(btnId));
            } catch (err) {
              pushToast?.(err?.response?.data?.detail || btnId, 'error');
            }
          }}
          onRunVoiceCommand={async (cmdId) => {
            try {
              applyOrbActionResponse(await api.sendOrbVoiceCommand({ command: cmdId }));
            } catch (err) {
              pushToast?.(err?.response?.data?.detail || cmdId, 'error');
            }
          }}
          t={t}
          dir={effectiveDir}
        />
      )}

      {subView === 'states' && (
        <OrbStatesSurface t={t} dir={effectiveDir} />
      )}

      {subView === 'leave-home' && (
        checklist.items.length === 0 ? (
          <OrbLeaveHomeEmptySurface
            itemName={itemName}
            itemUid={itemUid}
            onChangeItemName={setItemName}
            onChangeItemUid={setItemUid}
            onAddItem={handleAddChecklist}
            doorMessage={lastDoorResult?.message || ''}
            t={t}
            dir={effectiveDir}
          />
        ) : (
          <OrbLeaveHomeSurface
            items={checklist.items}
            scannedCount={checklist.scanned_count}
            armedCount={checklist.armed_count}
            itemName={itemName}
            itemUid={itemUid}
            onChangeItemName={setItemName}
            onChangeItemUid={setItemUid}
            onAddItem={handleAddChecklist}
            unknownScannedUid={unknownScannedUid}
            manualScanUid={manualScanUid}
            onChangeManualScanUid={setManualScanUid}
            onScanUid={handleScanUid}
            onToggleMark={async (item) => {
              const res = await api.updateChecklistItem(item.id, { is_scanned: !item.is_scanned });
              setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
            }}
            onRemoveItem={async (id) => {
              const res = await api.deleteChecklistItem(id);
              setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
            }}
            onResetScans={async () => {
              const res = await api.resetChecklist();
              setSnapshot(prev => (prev ? { ...prev, checklist: res.checklist } : prev));
            }}
            onSimulateDoorOpen={handleDoorTest}
            doorAlertTriggered={Boolean(lastDoorResult?.alert_triggered)}
            doorMessage={lastDoorResult?.message || ''}
            t={t}
            dir={effectiveDir}
          />
        )
      )}

      {subView === 'safety' && (
        <OrbSafetyPairingSurface
          brightness={device?.brightness_limit ?? 80}
          quietEnabled={Boolean(device?.quiet_hours_enabled)}
          quietStart={device?.quiet_start || '22:00'}
          quietEnd={device?.quiet_end || '07:00'}
          alertsMuted={Boolean(device?.alerts_muted)}
          onChangeBrightness={(v) => updateSafety({ brightness_limit: v })}
          onChangeQuietEnabled={(v) => updateSafety({ quiet_hours_enabled: v })}
          onChangeAlertsMuted={(v) => updateSafety({ alerts_muted: v })}
          pairName={pairName}
          pairType={pairType}
          onChangePairName={setPairName}
          onChangePairType={setPairType}
          onGenerateToken={handlePairDevice}
          tokenValue={pairedSecret?.device_token || ''}
          wsUrl={pairedSecret ? `${getWsBaseUrl()}/ws/orb?token=${pairedSecret.device_token}` : ''}
          pairedSummary={
            devices.length > 0
              ? `${t('orb.pairedDevices')} ${devices.map(d => `${d.name} (${d.device_type}, ${d.token_hint})`).join(' · ')}`
              : `${t('orb.pairedDevices')} ${t('common.none')}`
          }
          t={t}
          dir={effectiveDir}
        />
      )}

      {subView === 'local' && (
        <OrbLocalModeSurface
          noticeHeadline={snapshot?.orb_local_mode_notice || ''}
          timer={formatTimer(displaySeconds)}
          stepTitle={
            block
              ? t('orb.stepOfTotal', { index: block.step_index, total: block.total_steps, title: block.block_title || block.task_title })
              : t('orb.queueEmptyHold')
          }
          lastSeenLabel={t('orb.lastSeenAt', { time: device?.last_seen_at ? String(device.last_seen_at).slice(11, 16) : '--:--' })}
          progress={oledProgressPct / 100}
          onPressButton={async (btnId) => {
            try {
              applyOrbActionResponse(await api.sendOrbButton(btnId));
            } catch (err) {
              pushToast?.(err?.response?.data?.detail || btnId, 'error');
            }
          }}
          onRunVoiceCommand={async (cmdId) => {
            try {
              applyOrbActionResponse(await api.sendOrbVoiceCommand({ command: cmdId }));
            } catch (err) {
              pushToast?.(err?.response?.data?.detail || cmdId, 'error');
            }
          }}
          t={t}
          dir={effectiveDir}
        />
      )}

      {subView === 'display' && (
        <OrbDisplaySurface
          playMode={orbState === 'surplus_focus' || orbState === 'overtime_alarm'}
          micMuted={Boolean(led.alerts_muted)}
          progress={oledProgressPct / 100}
          timerText={formatTimer(displaySeconds)}
          orbMaterial={orbMaterial}
          orbPalette={orbPalette}
          reducedMotion={reducedMotion}
          t={t}
          dir={effectiveDir}
        />
      )}
    </div>
  );
}
