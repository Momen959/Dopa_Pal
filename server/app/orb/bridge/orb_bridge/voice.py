"""Spoken commands.

The device streams VAD-gated audio chunks on speech onset and endpoints on
trailing silence (`ORB_STREAM_AUDIO=1`). This module transcribes the
reassembled 16 kHz WAV on the laptop and matches commands in English and
Egyptian Arabic, degrading cleanly when offline or without local STT models.
"""

from __future__ import annotations

import array
import asyncio
import io
import logging
import re
import sys
import wave
from typing import Iterable, Optional, Tuple

logger = logging.getLogger("orb_bridge.voice")
_WARNED_STT_OFFLINE = False

# Phrases are matched as whole words, longest first, so "more time" wins over
# "time" and "not done" does not read as "done".
PHRASES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("more_time", ("more time", "add time", "five more", "5 more", "extend",
                   "وقت اكتر", "وقت أكثر", "زود وقت", "دقيقة كمان")),
    ("pause", ("pause", "hold on", "wait", "استنى", "استني", "وقف", "بريك")),
    ("resume", ("resume", "continue", "keep going", "كمل", "نكمل", "ارجع")),
    ("next", ("next", "next step", "skip", "بعده", "التالي", "عدي")),
    ("done", ("done", "finished", "complete", "خلصت", "تم", "انتهيت")),
    ("help", ("help", "i'm stuck", "im stuck", "stuck", "help me",
              "ساعدني", "مش عارف", "وقفت")),
    ("end", ("end session", "stop session", "end", "finish session", "stop",
             "اقفل", "انهي", "خلص الجلسة")),
    ("start", ("start", "begin", "focus", "let's go", "lets go",
               "ابدأ", "ابدا", "يلا", "نبدأ")),
)

WORD_RE = re.compile(r"[\w']+", re.UNICODE)


def normalise(text: str) -> str:
    lowered = text.strip().lower()
    lowered = re.sub(r"[أإآ]", "ا", lowered)
    lowered = lowered.replace("ى", "ي").replace("ة", "ه")
    lowered = re.sub(r"[^\w\s\u0600-\u06FF']", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def match_command(transcript: str, phrases: Iterable[Tuple[str, Tuple[str, ...]]] = PHRASES
                  ) -> Optional[str]:
    """Return the command a transcript asks for, or None.

    Longest phrase wins; ties go to the earlier entry in PHRASES.
    """
    text = normalise(transcript)
    if not text:
        return None
    best: Optional[Tuple[int, str]] = None
    for command, options in phrases:
        for phrase in options:
            needle = normalise(phrase)
            if not needle:
                continue
            if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", text):
                length = len(needle)
                if best is None or length > best[0]:
                    best = (length, command)
    return best[1] if best else None


def transcribe_wav(wav_bytes: bytes, language: str = "en-US") -> Optional[str]:
    """Transcribe a WAV buffer with speech_recognition, if installed and reachable."""
    try:
        import speech_recognition as sr  # type: ignore
    except ImportError:
        return None
    recognizer = sr.Recognizer()
    try:
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio = recognizer.record(source)
        return recognizer.recognize_google(audio, language=language)
    except Exception:  # noqa: BLE001 - any STT failure means "no transcript"
        return None


def upsample_pcm16_8k_to_16k(pcm8_bytes: bytes) -> bytes:
    """Linearly interpolate 8 kHz signed 16-bit mono PCM to 16 kHz PCM16."""
    usable = len(pcm8_bytes) - (len(pcm8_bytes) % 2)
    if usable < 2:
        return b""
    samples = array.array("h")
    samples.frombytes(pcm8_bytes[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    out = array.array("h")
    n = len(samples)
    for i in range(n):
        cur = samples[i]
        nxt = samples[i + 1] if (i + 1) < n else cur
        out.append(cur)
        out.append((cur + nxt) // 2)
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 8000) -> bytes:
    """Wrap raw PCM16 mono bytes in a 16 kHz WAV container for STT engines."""
    if not pcm_bytes:
        return b""
    pcm16k = upsample_pcm16_8k_to_16k(pcm_bytes) if sample_rate == 8000 else pcm_bytes
    usable = len(pcm16k) - (len(pcm16k) % 2)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000 if sample_rate in (8000, 16000) else sample_rate)
        wf.writeframes(pcm16k[:usable])
    return buf.getvalue()


class UtteranceAudioBuffer:
    """Accumulates VAD-gated audio chunks from an utterance until speech ends."""

    def __init__(self, max_bytes: int = 160_000) -> None:
        self.max_bytes = max_bytes
        self.sample_rate = 8000
        self.chunks = bytearray()

    def reset(self, sample_rate: int = 8000) -> None:
        self.sample_rate = int(sample_rate or 8000)
        self.chunks.clear()

    def append(self, raw_pcm: bytes, sample_rate: Optional[int] = None) -> None:
        if sample_rate:
            self.sample_rate = int(sample_rate)
        if not raw_pcm:
            return
        remaining = self.max_bytes - len(self.chunks)
        if remaining > 0:
            self.chunks.extend(raw_pcm[:remaining])

    def finalize_wav(self, min_ms: int = 160) -> bytes:
        min_bytes = int((self.sample_rate * 2 * min_ms) / 1000)
        if len(self.chunks) < min_bytes:
            self.chunks.clear()
            return b""
        wav = pcm16_to_wav(bytes(self.chunks), sample_rate=self.sample_rate)
        self.chunks.clear()
        return wav


async def transcribe_wav_async(wav_bytes: bytes, language: str = "en") -> Optional[str]:
    """Transcribe WAV via DopaPal SpeechToTextService, falling back across EN/AR safely."""
    global _WARNED_STT_OFFLINE
    if not wav_bytes:
        return None
    try:
        from app.services.speech_to_text import speech_to_text_service

        text = await speech_to_text_service.audio_bytes_to_text_async(
            wav_bytes,
            language=language or "en",
            audio_format="wav",
            sample_rate=16000,
        )
        if text and text.strip():
            return text.strip()
    except Exception as exc:  # noqa: BLE001 - standalone bridge env or missing STT model/offline
        if not _WARNED_STT_OFFLINE:
            _WARNED_STT_OFFLINE = True
            logger.info("[ORB] Primary STT unavailable (%s); trying bilingual SpeechRecognition fallback.", exc)

    loop = asyncio.get_running_loop()
    raw_lang = str(language or "en").lower()
    langs = ("ar-EG", "en-US") if raw_lang.startswith("ar") else ("en-US", "ar-EG")
    for sr_lang in langs:
        text = await loop.run_in_executor(None, transcribe_wav, wav_bytes, sr_lang)
        if text and text.strip():
            return text.strip()
    return None
