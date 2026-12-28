/**
 * Reusable WebSocket helper for real-time Desktop <-> Backend <-> Focus Orb mirror sync
 * and binary PCM16 voice streaming over `/api/v1/ws/orb`.
 */

import { getAuthToken, getStoredAccount } from './api';

export function getApiBaseUrl() {
  if (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL) {
    return import.meta.env.VITE_API_BASE_URL.replace(/\/$/, '');
  }
  return 'http://localhost:8000/api/v1';
}

export function getWsBaseUrl() {
  const apiBase = getApiBaseUrl();
  if (apiBase.startsWith('https://')) {
    return 'wss://' + apiBase.slice('https://'.length);
  }
  if (apiBase.startsWith('http://')) {
    return 'ws://' + apiBase.slice('http://'.length);
  }
  return 'ws://localhost:8000/api/v1';
}

export function resolveOrbAudioUrl(relativeOrAbsoluteUrl) {
  if (!relativeOrAbsoluteUrl) return '';
  if (relativeOrAbsoluteUrl.startsWith('http://') || relativeOrAbsoluteUrl.startsWith('https://') || relativeOrAbsoluteUrl.startsWith('data:')) {
    return relativeOrAbsoluteUrl;
  }
  const base = getApiBaseUrl();
  return relativeOrAbsoluteUrl.startsWith('/') ? `${base}${relativeOrAbsoluteUrl}` : `${base}/${relativeOrAbsoluteUrl}`;
}

export function connectDopaPalSocket({
  path = '/ws/1',
  onEvent,
  onOpen,
  onClose,
  reconnectMs = 2500,
}) {
  let ws = null;
  let closedByUser = false;
  let reconnectTimer = null;

  const connect = () => {
    if (closedByUser) return;
    const token = getAuthToken();
    const account = getStoredAccount();
    let effectivePath = path.startsWith('/') ? path : `/${path}`;
    if (effectivePath === '/ws/1' && account?.account_id) {
      effectivePath = `/ws/${account.account_id}`;
    }
    const hasInlineToken = /[?&]token=/.test(effectivePath);
    if (!hasInlineToken && !token) {
      return;
    }
    const sep = effectivePath.includes('?') ? '&' : '?';
    const authSuffix = hasInlineToken ? '' : `${sep}token=${encodeURIComponent(token)}`;
    const url = `${getWsBaseUrl()}${effectivePath}${authSuffix}`;
    try {
      ws = new WebSocket(url);
      ws.binaryType = 'arraybuffer';
    } catch (err) {
      if (!closedByUser) {
        reconnectTimer = setTimeout(connect, reconnectMs);
      }
      return;
    }

    ws.onopen = () => {
      onOpen?.(ws);
    };

    ws.onmessage = (evt) => {
      if (typeof evt.data !== 'string') return;
      try {
        const parsed = JSON.parse(evt.data);
        const eventName = parsed?.event || parsed?.type || 'message';
        const data = parsed?.data !== undefined ? parsed.data : parsed;
        onEvent?.(eventName, data, parsed);
      } catch {
        // Ignore malformed text frames safely
      }
    };

    ws.onclose = (evt) => {
      onClose?.();
      if (evt?.code === 4001 || evt?.code === 4004) {
        return;
      }
      if (!closedByUser) {
        reconnectTimer = setTimeout(connect, reconnectMs);
      }
    };

    ws.onerror = () => {
      try {
        ws?.close();
      } catch {
        // Ignore close error
      }
    };
  };

  connect();

  return {
    sendJson(payload) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(payload));
        return true;
      }
      return false;
    },
    sendBinary(buffer) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(buffer);
        return true;
      }
      return false;
    },
    isOpen() {
      return !!ws && ws.readyState === WebSocket.OPEN;
    },
    close() {
      closedByUser = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      try {
        ws?.close();
      } catch {
        // Ignore
      }
    },
  };
}

/**
 * Play Focus Orb TTS/cue WAV payloads globally in Desktop/Browser or fall back to SpeechSynthesis.
 * Uses authenticated `Authorization: Bearer` fetch (or inline base64 WAV) so `/orb/audio/{clip_id}`
 * never relies on unauthenticated playback or query-string tokens.
 */
export function playOrbTtsPayload(tts) {
  if (!tts || typeof window === 'undefined') return;
  if (tts.audio_wav_base64) {
    try {
      const audio = new Audio(`data:audio/wav;base64,${tts.audio_wav_base64}`);
      audio.play().catch(() => {});
      if (tts.engine !== 'cue_fallback') return;
    } catch {
      // fall through
    }
  } else if (tts.audio_url) {
    const token = getAuthToken();
    const url = resolveOrbAudioUrl(tts.audio_url);
    fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!blob) return;
        const objUrl = URL.createObjectURL(blob);
        const audio = new Audio(objUrl);
        audio.onended = () => URL.revokeObjectURL(objUrl);
        audio.onerror = () => URL.revokeObjectURL(objUrl);
        audio.play().catch(() => URL.revokeObjectURL(objUrl));
      })
      .catch(() => {});
    if (tts.engine !== 'cue_fallback') return;
  }
  if (tts.spoken_text && 'speechSynthesis' in window && (tts.engine === 'cue_fallback' || (!tts.audio_url && !tts.audio_wav_base64))) {
    try {
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(tts.spoken_text));
    } catch {
      // ignore SpeechSynthesis failure
    }
  }
}
