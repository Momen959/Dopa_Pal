"""Cloud-free TTS & multi-sensory sound synthesis returning 16kHz 16-bit mono WAV/PCM."""

from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
import io
import logging
import math
import os
import secrets
import shutil
import struct
import sys
import tempfile
import time
import wave
from typing import Any, Optional

from pydub import AudioSegment

logger = logging.getLogger(__name__)

ORB_AUDIO_SAMPLE_RATE = 16000
ORB_AUDIO_CHANNELS = 1
ORB_AUDIO_SAMPLE_WIDTH = 2

AUDIO_CLIP_TTL_SECONDS = 60.0  # Short 60-second TTL so audio clips are never long-lived
AUDIO_CLIP_ID_BYTES = 32  # 256-bit cryptographic entropy via secrets.token_urlsafe(32)
_AUDIO_CLIP_CACHE: OrderedDict[str, tuple[bytes, str, Optional[int], Optional[int], float]] = OrderedDict()
_MAX_CACHED_CLIPS = 64


def store_audio_clip(
    wav_bytes: bytes,
    mime_type: str = "audio/wav",
    *,
    account_id: Optional[int] = None,
    device_id: Optional[int] = None,
    ttl_seconds: float = AUDIO_CLIP_TTL_SECONDS,
) -> str:
    """Cache generated audio bytes briefly with 256-bit clip_id, scoped to account & originating device."""
    now = time.monotonic()
    expired = [k for k, v in _AUDIO_CLIP_CACHE.items() if v[4] <= now]
    for k in expired:
        _AUDIO_CLIP_CACHE.pop(k, None)

    clip_id = secrets.token_urlsafe(AUDIO_CLIP_ID_BYTES)
    _AUDIO_CLIP_CACHE[clip_id] = (
        wav_bytes,
        mime_type,
        account_id,
        device_id,
        now + max(1.0, float(ttl_seconds)),
    )
    while len(_AUDIO_CLIP_CACHE) > _MAX_CACHED_CLIPS:
        _AUDIO_CLIP_CACHE.popitem(last=False)
    return clip_id


def get_audio_clip(
    clip_id: str,
    *,
    account_id: Optional[int] = None,
    device_id: Optional[int] = None,
) -> Optional[tuple[bytes, str]]:
    """Retrieve a non-expired audio clip strictly scoped to `account_id` and (for device tokens) `device_id`."""
    entry = _AUDIO_CLIP_CACHE.get(clip_id)
    if entry is None:
        return None
    wav_bytes, mime_type, owner_account_id, owner_device_id, expires_at = entry
    if time.monotonic() > expires_at:
        _AUDIO_CLIP_CACHE.pop(clip_id, None)
        return None
    if owner_account_id is not None and account_id != owner_account_id:
        return None
    if device_id is not None and owner_device_id is not None and device_id != owner_device_id:
        return None
    return wav_bytes, mime_type


def _normalize_to_orb_wav(raw_bytes: bytes, source_format: Optional[str] = None) -> bytes:
    """Convert any audio payload into 16kHz 16-bit mono PCM WAV for MAX98357A / browser."""
    seg = AudioSegment.from_file(io.BytesIO(raw_bytes), format=source_format)
    seg = seg.set_frame_rate(ORB_AUDIO_SAMPLE_RATE).set_channels(ORB_AUDIO_CHANNELS).set_sample_width(ORB_AUDIO_SAMPLE_WIDTH)
    out = io.BytesIO()
    seg.export(out, format="wav")
    return out.getvalue()


def wav_to_pcm16(wav_bytes: bytes) -> bytes:
    """Extract raw 16kHz little-endian PCM16 samples from a WAV container."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        return wf.readframes(wf.getnframes())


def synthesize_cue_wav(cue_name: str = "wake_blip") -> bytes:
    """Synthesize pure-Python 16kHz mono PCM16 sound cues (zero external deps)."""
    patterns: dict[str, list[tuple[float, float, float]]] = {
        "wake_blip": [(587.33, 0.06, 0.25), (880.0, 0.09, 0.28)],
        "rfid_scan": [(783.99, 0.07, 0.28), (1046.5, 0.11, 0.30)],
        "overtime_chime": [(392.0, 0.22, 0.26), (0.0, 0.05, 0.0), (329.63, 0.28, 0.24)],
        "stuck_calm": [(392.0, 0.18, 0.20), (493.88, 0.18, 0.20), (587.33, 0.26, 0.18)],
        "door_alert": [(659.25, 0.14, 0.34), (0.0, 0.08, 0.0), (523.25, 0.18, 0.34)],
        "arcade_fanfare": [
            (523.25, 0.09, 0.30),
            (659.25, 0.09, 0.30),
            (783.99, 0.09, 0.30),
            (1046.50, 0.22, 0.34),
        ],
    }
    notes = patterns.get(cue_name, patterns["wake_blip"])
    frames = bytearray()

    for freq, duration_s, gain in notes:
        total_samples = max(1, int(ORB_AUDIO_SAMPLE_RATE * duration_s))
        attack = max(1, int(total_samples * 0.08))
        release = max(1, int(total_samples * 0.20))
        for i in range(total_samples):
            if freq <= 0.0 or gain <= 0.0:
                sample = 0
            else:
                env = 1.0
                if i < attack:
                    env = i / float(attack)
                elif i > total_samples - release:
                    env = max(0.0, (total_samples - i) / float(release))
                val = math.sin(2.0 * math.pi * freq * (i / float(ORB_AUDIO_SAMPLE_RATE)))
                sample = int(max(-1.0, min(1.0, val * gain * env)) * 32767)
            frames.extend(struct.pack("<h", sample))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(ORB_AUDIO_CHANNELS)
        wf.setsampwidth(ORB_AUDIO_SAMPLE_WIDTH)
        wf.setframerate(ORB_AUDIO_SAMPLE_RATE)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _windows_sapi_wav_sync(text: str) -> Optional[bytes]:
    """Use Windows built-in System.Speech SpeechSynthesizer offline when available."""
    if sys.platform != "win32":
        return None
    ps = shutil.which("powershell")
    if not ps:
        return None

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name

    try:
        import subprocess
        # Pass text via env var so arbitrary punctuation never breaks PowerShell quoting
        env = dict(os.environ)
        env["DOPAPAL_TTS_TEXT"] = text[:500]
        env["DOPAPAL_TTS_OUT"] = out_path
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 0; "
            "$s.SetOutputToWaveFile($env:DOPAPAL_TTS_OUT); "
            "$s.Speak($env:DOPAPAL_TTS_TEXT); "
            "$s.Dispose()"
        )
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            capture_output=True,
            timeout=12,
        )
        if proc.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) < 100:
            return None
        with open(out_path, "rb") as f:
            raw_wav = f.read()
        return _normalize_to_orb_wav(raw_wav, source_format="wav")
    except Exception as exc:
        logger.debug("Windows SAPI TTS unavailable/failed: %s", exc)
        return None
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass


def _espeak_wav_sync(text: str, language: str) -> Optional[bytes]:
    """Use local espeak-ng / espeak binary if installed (e.g. inside Linux Docker)."""
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return None
    import subprocess
    voice = "ar" if (language or "").lower().startswith("ar") else "en"
    try:
        proc = subprocess.run(
            [exe, "-v", voice, "--stdout", text[:400]],
            capture_output=True,
            timeout=10,
        )
        if proc.returncode != 0 or len(proc.stdout) < 100:
            return None
        return _normalize_to_orb_wav(proc.stdout, source_format="wav")
    except Exception as exc:
        logger.debug("espeak TTS failed: %s", exc)
        return None


async def synthesize_speech_wav(
    text: str,
    language: str = "en",
    fallback_cue: str = "stuck_calm",
    account_id: Optional[int] = None,
    device_id: Optional[int] = None,
) -> dict[str, Any]:
    """
    Generate cloud-free 16kHz 16-bit mono WAV audio for Focus Orb / simulator playback.

    Tries:
      1. edge-tts (if installed)
      2. Windows offline System.Speech (win32)
      3. espeak-ng / espeak binary (Linux/Docker)
      4. Pure-Python soothing chime WAV fallback (always succeeds offline)
    """
    spoken = " ".join((text or "").split()).strip()[:400]
    engine_used = "cue_fallback"
    wav_bytes: Optional[bytes] = None

    if spoken:
        # 1. Windows offline SAPI (instant & reliable on Windows dev hosts)
        if wav_bytes is None and sys.platform == "win32":
            wav_bytes = await asyncio.to_thread(_windows_sapi_wav_sync, spoken)
            if wav_bytes:
                engine_used = "windows_sapi"

        # 2. Local espeak-ng / espeak (Linux/Docker offline fallback)
        if wav_bytes is None:
            wav_bytes = await asyncio.to_thread(_espeak_wav_sync, spoken, language)
            if wav_bytes:
                engine_used = "espeak"

        # 3. Optional edge-tts if installed
        if wav_bytes is None:
            try:
                import edge_tts  # type: ignore

                voice = "ar-EG-SalmaNeural" if (language or "").lower().startswith("ar") else "en-US-JennyNeural"
                communicate = edge_tts.Communicate(spoken, voice)
                mp3_buf = bytearray()
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        mp3_buf.extend(chunk["data"])
                if mp3_buf:
                    wav_bytes = await asyncio.to_thread(_normalize_to_orb_wav, bytes(mp3_buf), "mp3")
                    engine_used = "edge_tts"
            except Exception as exc:
                logger.debug("edge-tts skipped: %s", exc)

    if not wav_bytes:
        wav_bytes = synthesize_cue_wav(fallback_cue)
        engine_used = "cue_fallback"

    clip_id = store_audio_clip(wav_bytes, account_id=account_id, device_id=device_id)
    from app.services import locale_service
    vmeta = locale_service.voice_for_language(language)
    return {
        "clip_id": clip_id,
        "audio_url": f"/orb/audio/{clip_id}",
        "audio_wav_base64": base64.b64encode(wav_bytes).decode("ascii"),
        "sample_rate": ORB_AUDIO_SAMPLE_RATE,
        "channels": ORB_AUDIO_CHANNELS,
        "sample_width": ORB_AUDIO_SAMPLE_WIDTH,
        "engine": engine_used,
        "spoken_text": spoken,
        "language": vmeta["language"],
        "bcp47": vmeta["bcp47"],
        "tts_voice": vmeta["tts_voice"],
        "direction": vmeta["direction"],
    }
