"""Paid Cloud TTS Provider Abstraction, Server-Side Disk Cache & 16kHz Mono WAV Synthesis
(Flow 7c Part 3 — no unofficial Read-Aloud endpoints).

Architecture:
- ONE provider interface (`TTSProvider`) covering all 11 shipped languages:
  1. `RecordedAudioProvider`: optional human studio recordings drop-in (`<TTS_RECORDED_DIR>/<lang>/<script_key>.wav`).
  2. `OpenAITTSProvider`: official OpenAI `/v1/audio/speech` paid API (`TTS_PROVIDER=openai`).
  3. `AzureSpeechTTSProvider`: official Azure Cognitive Services Speech REST API (`TTS_PROVIDER=azure`)
     using the official 11-language neural voice map.
  4. `OfflineFallbackProvider`: local dev/CI fallback (`windows_sapi` / `espeak` / soothing `cue_fallback`)
     used ONLY when no commercial API key is configured locally.
- `TTSDiskCache`: deterministic SHA-256 disk cache (`TTS_CACHE_DIR`) storing 16kHz 16-bit mono WAV files
  atomically so every fixed scripted line in all 11 languages is synthesized ONCE and served from disk
  thereafter.
- Zero unofficial endpoints (`edge-tts` is forbidden and absent).
"""

from __future__ import annotations

import asyncio
import base64
from abc import ABC, abstractmethod
from collections import OrderedDict
import hashlib
import io
import logging
import math
import os
from pathlib import Path
import secrets
import shutil
import struct
import sys
import tempfile
import time
import wave
from typing import Any, Optional

import httpx
from pydub import AudioSegment

from app.core.config import settings

logger = logging.getLogger(__name__)

ORB_AUDIO_SAMPLE_RATE = 16000
ORB_AUDIO_CHANNELS = 1
ORB_AUDIO_SAMPLE_WIDTH = 2

AUDIO_CLIP_TTL_SECONDS = 60.0  # Short 60-second TTL so audio clips are never long-lived
AUDIO_CLIP_ID_BYTES = 32  # 256-bit cryptographic entropy via secrets.token_urlsafe(32)
_AUDIO_CLIP_CACHE: OrderedDict[str, tuple[bytes, str, Optional[int], Optional[int], float]] = OrderedDict()
_MAX_CACHED_CLIPS = 64


# ── Short-lived in-memory clip store for authenticated `/orb/audio/{clip_id}` ──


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


# ── Server-Side Persistent Disk Cache for Scripted & Synthesized TTS Clips ──


class TTSDiskCache:
    """Atomic filesystem WAV cache so every scripted line is synthesized ONCE per language."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = Path(cache_dir)

    def make_key(self, *, provider: str, voice: str, language: str, text: str) -> str:
        payload = f"v1|{provider}|{voice}|{language}|{text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def path_for(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.wav"

    def get(self, cache_key: str) -> Optional[bytes]:
        path = self.path_for(cache_key)
        if not path.is_file():
            return None
        try:
            data = path.read_bytes()
            return data if len(data) > 44 else None
        except OSError:
            return None

    def put(self, cache_key: str, wav_bytes: bytes) -> Path:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.path_for(cache_key)
        tmp = target.with_suffix(f".tmp.{secrets.token_hex(6)}")
        tmp.write_bytes(wav_bytes)
        os.replace(tmp, target)
        return target


# ── Unified Paid Cloud TTS Provider Interface (+ Human Recording Drop-In) ──


class TTSProvider(ABC):
    provider_name: str = "base"

    @abstractmethod
    async def synthesize_wav(
        self,
        *,
        text: str,
        language: str,
        bcp47: str,
        voice_name: str,
        script_key: Optional[str] = None,
    ) -> Optional[bytes]:
        """Return 16kHz mono PCM16 WAV bytes, or None if this provider cannot fulfill the request."""


class RecordedAudioProvider(TTSProvider):
    """Drop-in human voice-actor recording provider (`<TTS_RECORDED_DIR>/<lang>/<script_key>.wav`)."""

    provider_name = "recorded"

    def __init__(self, recorded_dir: Path) -> None:
        self.recorded_dir = Path(recorded_dir)

    async def synthesize_wav(
        self,
        *,
        text: str,
        language: str,
        bcp47: str,
        voice_name: str,
        script_key: Optional[str] = None,
    ) -> Optional[bytes]:
        if not script_key:
            return None
        safe_key = "".join(c for c in script_key if c.isalnum() or c in "._-")
        if not safe_key:
            return None
        candidate = self.recorded_dir / language / f"{safe_key}.wav"
        if not candidate.is_file():
            return None
        raw = await asyncio.to_thread(candidate.read_bytes)
        return await asyncio.to_thread(_normalize_to_orb_wav, raw, "wav")


class OpenAITTSProvider(TTSProvider):
    """Official OpenAI paid TTS REST API (`/v1/audio/speech`) supporting all 11 languages."""

    provider_name = "openai_tts"

    def __init__(self, api_key: str, base_url: str = "https://api.openai.com/v1", model: str = "gpt-4o-mini-tts") -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def synthesize_wav(
        self,
        *,
        text: str,
        language: str,
        bcp47: str,
        voice_name: str,
        script_key: Optional[str] = None,
    ) -> Optional[bytes]:
        if not self.api_key:
            return None
        url = f"{self.base_url}/audio/speech"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "voice": "coral",
            "input": text,
            "response_format": "wav",
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                return await asyncio.to_thread(_normalize_to_orb_wav, resp.content, "wav")
        except Exception as exc:
            logger.warning("OpenAI paid TTS synthesis failed (lang=%s): %s", language, exc)
            return None


class AzureSpeechTTSProvider(TTSProvider):
    """Official Azure Cognitive Services Speech paid REST API using the 11-language Neural voice map."""

    provider_name = "azure_speech"

    def __init__(self, api_key: str, region: str) -> None:
        self.api_key = api_key.strip()
        self.region = region.strip()

    async def synthesize_wav(
        self,
        *,
        text: str,
        language: str,
        bcp47: str,
        voice_name: str,
        script_key: Optional[str] = None,
    ) -> Optional[bytes]:
        if not self.api_key or not self.region:
            return None
        import xml.sax.saxutils as saxutils

        url = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1"
        ssml = (
            f"<speak version='1.0' xml:lang='{saxutils.escape(bcp47)}'>"
            f"<voice name='{saxutils.escape(voice_name)}'>{saxutils.escape(text)}</voice>"
            "</speak>"
        )
        headers = {
            "Ocp-Apim-Subscription-Key": self.api_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
            "User-Agent": "DopaPalServer/1.4",
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, headers=headers, content=ssml.encode("utf-8"))
                resp.raise_for_status()
                return await asyncio.to_thread(_normalize_to_orb_wav, resp.content, "wav")
        except Exception as exc:
            logger.warning("Azure Speech paid TTS synthesis failed (lang=%s): %s", language, exc)
            return None


def _windows_sapi_wav_sync(text: str) -> Optional[bytes]:
    if sys.platform != "win32":
        return None
    ps = shutil.which("powershell")
    if not ps:
        return None

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name

    try:
        import subprocess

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
        proc = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", script], env=env, capture_output=True, timeout=12)
        if proc.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) < 100:
            return None
        with open(out_path, "rb") as f:
            raw_wav = f.read()
        return _normalize_to_orb_wav(raw_wav, source_format="wav")
    except Exception:
        return None
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass


def _espeak_wav_sync(text: str, language: str) -> Optional[bytes]:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return None
    import subprocess

    try:
        proc = subprocess.run([exe, "-v", language, "--stdout", text[:400]], capture_output=True, timeout=10)
        if proc.returncode != 0 or len(proc.stdout) < 100:
            return None
        return _normalize_to_orb_wav(proc.stdout, source_format="wav")
    except Exception:
        return None


class OfflineFallbackProvider(TTSProvider):
    """Local dev/test offline synthesis fallback when no paid cloud TTS key is configured."""

    provider_name = "offline_fallback"

    async def synthesize_wav(
        self,
        *,
        text: str,
        language: str,
        bcp47: str,
        voice_name: str,
        script_key: Optional[str] = None,
    ) -> Optional[bytes]:
        if sys.platform == "win32":
            wav = await asyncio.to_thread(_windows_sapi_wav_sync, text)
            if wav:
                return wav
        return await asyncio.to_thread(_espeak_wav_sync, text, language)


def resolve_active_tts_provider() -> TTSProvider:
    """Resolve the configured paid cloud TTS provider (or offline fallback in dev when no key is set)."""
    kind = (settings.TTS_PROVIDER or "openai").strip().lower()
    api_key = (settings.TTS_API_KEY or settings.OPENAI_API_KEY or "").strip()

    if kind == "azure" and api_key and settings.TTS_AZURE_REGION.strip():
        return AzureSpeechTTSProvider(api_key=api_key, region=settings.TTS_AZURE_REGION)
    if kind == "openai" and api_key:
        return OpenAITTSProvider(
            api_key=api_key,
            base_url=settings.TTS_API_BASE_URL or "https://api.openai.com/v1",
            model=settings.TTS_OPENAI_MODEL or "gpt-4o-mini-tts",
        )
    return OfflineFallbackProvider()


async def synthesize_speech_wav(
    text: str,
    language: str = "en",
    fallback_cue: str = "stuck_calm",
    account_id: Optional[int] = None,
    device_id: Optional[int] = None,
    *,
    script_key: Optional[str] = None,
    provider_override: Optional[TTSProvider] = None,
    cache_dir_override: Optional[Path] = None,
    recorded_dir_override: Optional[Path] = None,
) -> dict[str, Any]:
    """Synthesize or serve cached 16kHz 16-bit mono WAV audio across all 11 languages.

    Resolution order:
    1. Human studio recording drop-in (`RecordedAudioProvider`) if `<recorded_dir>/<lang>/<script_key>.wav` exists.
    2. Persistent server-side WAV disk cache (`TTSDiskCache`) keyed by `(provider, voice, language, text)`.
    3. Configured paid cloud TTS provider (`OpenAITTSProvider` / `AzureSpeechTTSProvider`), stored to disk cache on success.
    4. Offline local fallback / soothing chime WAV when running without a paid API key in local dev/CI.
    """
    from app.services import locale_service

    vmeta = locale_service.voice_for_language(language)
    lang_code = vmeta["language"]
    bcp47 = vmeta["bcp47"]
    voice_name = vmeta["tts_voice"]
    spoken = " ".join((text or "").split()).strip()[:400]

    provider = provider_override or resolve_active_tts_provider()
    disk_cache = TTSDiskCache(cache_dir_override or Path(settings.TTS_CACHE_DIR))
    recorded_provider = RecordedAudioProvider(recorded_dir_override or Path(settings.TTS_RECORDED_DIR))

    wav_bytes: Optional[bytes] = None
    engine_used = "cue_fallback"
    from_cache = False
    cache_key = disk_cache.make_key(
        provider=provider.provider_name,
        voice=voice_name,
        language=lang_code,
        text=spoken,
    )

    if spoken:
        # 1. Human recording drop-in (when present for fixed script_key)
        rec_wav = await recorded_provider.synthesize_wav(
            text=spoken,
            language=lang_code,
            bcp47=bcp47,
            voice_name=voice_name,
            script_key=script_key,
        )
        if rec_wav:
            wav_bytes = rec_wav
            engine_used = "recorded"
            from_cache = True

        # 2. Persistent disk cache lookup (zero API calls on cache hit!)
        if wav_bytes is None:
            cached_wav = await asyncio.to_thread(disk_cache.get, cache_key)
            if cached_wav:
                wav_bytes = cached_wav
                engine_used = provider.provider_name
                from_cache = True

        # 3. Synthesize via active provider and persist to disk cache
        if wav_bytes is None:
            synth_wav = await provider.synthesize_wav(
                text=spoken,
                language=lang_code,
                bcp47=bcp47,
                voice_name=voice_name,
                script_key=script_key,
            )
            if synth_wav:
                wav_bytes = synth_wav
                engine_used = provider.provider_name
                await asyncio.to_thread(disk_cache.put, cache_key, synth_wav)

    if not wav_bytes:
        wav_bytes = synthesize_cue_wav(fallback_cue)
        engine_used = "cue_fallback"

    clip_id = store_audio_clip(wav_bytes, account_id=account_id, device_id=device_id)
    return {
        "clip_id": clip_id,
        "audio_url": f"/orb/audio/{clip_id}",
        "audio_wav_base64": base64.b64encode(wav_bytes).decode("ascii"),
        "sample_rate": ORB_AUDIO_SAMPLE_RATE,
        "channels": ORB_AUDIO_CHANNELS,
        "sample_width": ORB_AUDIO_SAMPLE_WIDTH,
        "engine": engine_used,
        "provider": provider.provider_name,
        "cached": from_cache,
        "cache_key": cache_key,
        "spoken_text": spoken,
        "language": lang_code,
        "bcp47": bcp47,
        "tts_voice": voice_name,
        "direction": vmeta["direction"],
    }
