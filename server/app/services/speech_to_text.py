"""
Async multilingual Speech-to-Text service (Whisper API / faster-whisper / non-blocking fallback).

Supports all 11 dopaPal languages (`en`, `ar`, `fr`, `es`, `de`, `tr`, `fa`, `ur`, `hi`, `ja`, `zh`)
with optional LLM voice-dump distillation while preserving sync backwards-compatible helpers.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import tempfile
import wave
from typing import Any, Optional

import httpx
import speech_recognition as sr
from pydub import AudioSegment

from app.core.config import settings

logger = logging.getLogger(__name__)

_ISO_LANG_MAP: dict[str, str] = {
    "en": "en",
    "ar": "ar",
    "fr": "fr",
    "es": "es",
    "de": "de",
    "tr": "tr",
    "fa": "fa",
    "ur": "ur",
    "hi": "hi",
    "ja": "ja",
    "zh": "zh",
}

_BCP47_FALLBACK_MAP: dict[str, str] = {
    "en": "en-US",
    "ar": "ar-EG",
    "fr": "fr-FR",
    "es": "es-ES",
    "de": "de-DE",
    "tr": "tr-TR",
    "fa": "fa-IR",
    "ur": "ur-PK",
    "hi": "hi-IN",
    "ja": "ja-JP",
    "zh": "zh-CN",
}


def resolve_stt_language(language: Optional[str]) -> tuple[str, str]:
    """Return `(whisper_iso_code, google_bcp47_code)` for a dopaPal language code."""
    raw = (language or "en").strip().lower()
    base = raw.split("-")[0].split("_")[0]
    iso = _ISO_LANG_MAP.get(base, "en")
    bcp47 = raw if "-" in raw else _BCP47_FALLBACK_MAP.get(iso, "en-US")
    return iso, bcp47


def _is_real_key(key: Optional[str]) -> bool:
    cleaned = (key or "").strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    return not low.startswith("your_") and low not in {"changeme", "none", "ollama"}


def _run_coro_sync(coro: Any) -> Any:
    """Execute an async coroutine safely from synchronous wrappers."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class SpeechToTextService:
    """Converts voice audio streams/base64 payloads into clean multilingual text."""

    def __init__(self):
        self.recognizer = sr.Recognizer()
        self._local_whisper_model: Any = None

    @staticmethod
    def pcm16_bytes_to_wav(
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        channels: int = 1,
        sample_width: int = 2,
    ) -> bytes:
        """Wrap raw little-endian PCM16 frames (e.g. from ESP32-S3 INMP441) in a WAV header."""
        if not pcm_bytes:
            raise ValueError("Uploaded PCM audio is empty")
        duration_sec = len(pcm_bytes) / float(sample_rate * channels * sample_width)
        if duration_sec < 0.3:
            raise ValueError(f"Recording too short ({duration_sec:.1f}s). Please speak longer.")
        if pcm_bytes[:4] == b"RIFF" and pcm_bytes[8:12] == b"WAVE":
            return pcm_bytes
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sample_width)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return buf.getvalue()

    @staticmethod
    def _decode_and_normalize_wav(audio_bytes: bytes) -> bytes:
        """Validate audio duration/signal and convert raw media bytes into PCM WAV."""
        if not audio_bytes:
            raise ValueError("Uploaded audio is empty")

        audio_segment = AudioSegment.from_file(io.BytesIO(audio_bytes))
        if audio_segment.duration_seconds < 0.3:
            raise ValueError(f"Recording too short ({audio_segment.duration_seconds:.1f}s). Please speak longer.")

        if audio_segment.max_dBFS < -75:
            logger.warning("Received audio stream appears near silence (%.2f dBFS).", audio_segment.max_dBFS)

        wav_io = io.BytesIO()
        audio_segment.export(wav_io, format="wav")
        return wav_io.getvalue()

    @staticmethod
    def _resolve_whisper_endpoint() -> tuple[str, str, str]:
        base_url = (settings.STT_API_BASE_URL or "").strip()
        api_key = (settings.STT_API_KEY or "").strip()
        if not _is_real_key(api_key):
            if _is_real_key(settings.OPENAI_API_KEY):
                api_key = settings.OPENAI_API_KEY.strip()
                base_url = base_url or "https://api.openai.com/v1"
            elif _is_real_key(settings.LLM_API_KEY) and "openai.com" in (settings.LLM_API_BASE_URL or "https://api.openai.com"):
                api_key = settings.LLM_API_KEY.strip()
                base_url = base_url or (settings.LLM_API_BASE_URL or "https://api.openai.com/v1")
        else:
            base_url = base_url or "https://api.openai.com/v1"

        return base_url.rstrip("/"), api_key, (settings.WHISPER_MODEL or "whisper-1").strip()

    async def _transcribe_whisper_api(self, wav_bytes: bytes, iso_lang: str) -> str:
        base_url, api_key, model = self._resolve_whisper_endpoint()
        if not _is_real_key(api_key):
            raise ValueError("No Whisper API key configured")

        endpoint = f"{base_url}/audio/transcriptions"
        files = {"file": ("voice_note.wav", wav_bytes, "audio/wav")}
        data = {"model": model, "language": iso_lang}
        headers = {"Authorization": f"Bearer {api_key}"}

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(endpoint, headers=headers, data=data, files=files)
            resp.raise_for_status()
            payload = resp.json()
            text = (payload.get("text") or "").strip()
            if not text:
                raise ValueError("Whisper API returned empty transcript")
            return text

    def _transcribe_faster_whisper_sync(self, wav_bytes: bytes, iso_lang: str) -> str:
        from faster_whisper import WhisperModel  # type: ignore

        if self._local_whisper_model is None:
            model_name = os.getenv("LOCAL_WHISPER_SIZE", "base")
            self._local_whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(wav_bytes)
            tmp_path = tmp.name
        try:
            segments, _info = self._local_whisper_model.transcribe(tmp_path, language=iso_lang)
            text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
            if not text:
                raise ValueError("Local Whisper did not detect speech")
            return text
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _transcribe_google_sync(self, wav_bytes: bytes, bcp47_lang: str) -> str:
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio = self.recognizer.record(source)
        return self.recognizer.recognize_google(audio, language=bcp47_lang)

    @staticmethod
    def distill_voice_transcript(text: str, llm_client: Optional[Any] = None, language: str = "en") -> str:
        """Distill messy spoken brain-dumps into crisp task text without losing deadline/effort signals."""
        cleaned = " ".join((text or "").split()).strip()
        if not cleaned or llm_client is None or len(cleaned) < 28:
            return cleaned

        prompt = (
            "Clean up this raw voice transcription into one concise actionable task sentence "
            "keeping every deadline, time estimate, and key topic intact. "
            f"Keep the original language ({language}). Return ONLY the cleaned sentence:\n{cleaned!r}"
        )
        try:
            refined = llm_client.chat(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You distill voice memos into clean task sentences without adding new facts.",
                max_tokens=160,
            ).strip().strip('"').strip("'")
            return refined or cleaned
        except Exception:
            return cleaned

    async def audio_bytes_to_text_async(
        self,
        audio_bytes: bytes,
        language: Optional[str] = "en",
        cleanup_llm: Optional[Any] = None,
        audio_format: str = "auto",
        sample_rate: int = 16000,
    ) -> str:
        """Non-blocking multilingual audio-to-text transcription (supports encoded files or raw PCM16)."""
        try:
            if audio_format.lower() == "pcm16":
                wav_bytes = self.pcm16_bytes_to_wav(audio_bytes, sample_rate=sample_rate)
            else:
                wav_bytes = await asyncio.to_thread(self._decode_and_normalize_wav, audio_bytes)
        except ValueError:
            raise
        except Exception as exc:
            logger.error("Failed decoding audio stream: %s", exc)
            raise ValueError(f"Media translation engine failure: {exc}") from exc

        iso_lang, bcp47_lang = resolve_stt_language(language)
        provider = (settings.STT_PROVIDER or "auto").strip().lower()
        _base_url, api_key, _model = self._resolve_whisper_endpoint()

        transcribed: Optional[str] = None
        last_err: Optional[Exception] = None

        # 1. Whisper HTTP API (OpenAI-compatible)
        if provider in {"openai", "whisper", "api"} or (provider == "auto" and _is_real_key(api_key)):
            try:
                transcribed = await self._transcribe_whisper_api(wav_bytes, iso_lang)
            except Exception as exc:
                logger.warning("Whisper API transcription failed (%s), trying fallback", exc)
                last_err = exc
                if provider in {"openai", "whisper", "api"}:
                    raise ValueError(f"Whisper API transcription failed: {exc}") from exc

        # 2. Local faster-whisper (if installed)
        if transcribed is None and provider in {"local", "faster-whisper", "auto"}:
            try:
                transcribed = await asyncio.to_thread(self._transcribe_faster_whisper_sync, wav_bytes, iso_lang)
            except ImportError:
                if provider in {"local", "faster-whisper"}:
                    raise ValueError("faster-whisper is not installed for local STT mode.")
            except Exception as exc:
                logger.warning("Local faster-whisper failed (%s), falling back to Google STT", exc)
                last_err = exc
                if provider in {"local", "faster-whisper"}:
                    raise ValueError(f"Local Whisper transcription failed: {exc}") from exc

        # 3. Non-blocking SpeechRecognition Google fallback with user's language
        if transcribed is None:
            try:
                transcribed = await asyncio.to_thread(self._transcribe_google_sync, wav_bytes, bcp47_lang)
            except sr.UnknownValueError as exc:
                raise ValueError("Speech not understood. Please speak more clearly or record longer.") from exc
            except sr.RequestError as exc:
                raise ValueError("Upstream speech processing service temporarily unavailable.") from exc
            except Exception as exc:
                raise ValueError(f"Voice transcription failed: {last_err or exc}") from exc

        if cleanup_llm is not None:
            transcribed = await asyncio.to_thread(
                self.distill_voice_transcript,
                transcribed,
                cleanup_llm,
                iso_lang,
            )

        # FR-CAP-13 / NFR-PRIV-01: never log captured speech text.
        logger.info("Transcribed voice (lang=%s, length=%d)", iso_lang, len(transcribed or ""))
        return transcribed

    async def audio_to_text_async(
        self,
        audio_data: str,
        source_type: str = "voice",
        language: Optional[str] = "en",
        cleanup_llm: Optional[Any] = None,
    ) -> str:
        """Async base64 audio-to-text transcription."""
        if not audio_data:
            raise ValueError("Received empty audio data")
        if "," in audio_data:
            audio_data = audio_data.split(",", 1)[1]
        try:
            audio_bytes = base64.b64decode(audio_data)
        except Exception as exc:
            raise ValueError("Payload is not valid base64 encoding") from exc
        return await self.audio_bytes_to_text_async(audio_bytes, language=language, cleanup_llm=cleanup_llm)

    def audio_bytes_to_text(self, audio_bytes: bytes, language: Optional[str] = "en") -> str:
        """Synchronous compatibility wrapper around `audio_bytes_to_text_async`."""
        return _run_coro_sync(self.audio_bytes_to_text_async(audio_bytes, language=language))

    def audio_to_text(self, audio_data: str, source_type: str = "voice", language: Optional[str] = "en") -> str:
        """Synchronous compatibility wrapper around `audio_to_text_async`."""
        return _run_coro_sync(self.audio_to_text_async(audio_data, source_type=source_type, language=language))


speech_to_text_service = SpeechToTextService()


def convert_audio_to_text(audio_data: str, source_type: str = "voice", language: Optional[str] = "en") -> str:
    """Module-level sync voice-to-text helper."""
    return speech_to_text_service.audio_to_text(audio_data, source_type=source_type, language=language)


async def convert_audio_to_text_async(
    audio_data: str,
    source_type: str = "voice",
    language: Optional[str] = "en",
    cleanup_llm: Optional[Any] = None,
) -> str:
    """Module-level async multilingual voice-to-text helper."""
    return await speech_to_text_service.audio_to_text_async(
        audio_data,
        source_type=source_type,
        language=language,
        cleanup_llm=cleanup_llm,
    )
