import unittest

from orb_bridge.voice import match_command, transcribe_wav


class MatchCommandTests(unittest.TestCase):
    def test_english_commands(self):
        cases = {
            "start": "start",
            "okay let's start": "start",
            "pause please": "pause",
            "resume": "resume",
            "next": "next",
            "done with this": "done",
            "i'm stuck": "help",
            "more time": "more_time",
            "end session": "end",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(match_command(text), expected)

    def test_longest_phrase_wins(self):
        self.assertEqual(match_command("add time"), "more_time")
        self.assertEqual(match_command("end session"), "end")

    def test_arabic_commands(self):
        self.assertEqual(match_command("كمل"), "resume")
        self.assertEqual(match_command("خلصت"), "done")
        self.assertEqual(match_command("ساعدني"), "help")
        self.assertEqual(match_command("وقت اكتر"), "more_time")

    def test_no_command(self):
        self.assertIsNone(match_command(""))
        self.assertIsNone(match_command("the weather is nice today"))

    def test_transcribe_without_library_is_none(self):
        # speech_recognition is not installed here, so the hook must degrade to
        # None instead of raising.
        self.assertIsNone(transcribe_wav(b"RIFF"))

    def test_utterance_audio_buffer_upsamples_8k_to_16k_wav(self):
        import io
        import struct
        import wave
        from orb_bridge.voice import UtteranceAudioBuffer

        buf = UtteranceAudioBuffer()
        buf.reset(sample_rate=8000)
        # 200 ms @ 8 kHz = 1600 samples = 3200 bytes
        pcm = struct.pack("<1600h", *([400] * 1600))
        buf.append(pcm, sample_rate=8000)
        wav_bytes = buf.finalize_wav(min_ms=150)
        self.assertGreater(len(wav_bytes), 3200)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnframes(), 3200)

    def test_arabic_alef_variants_and_bilingual_offline_fallback(self):
        import asyncio
        from unittest.mock import patch
        from orb_bridge.voice import transcribe_wav_async

        self.assertEqual(match_command("أبدأ"), "start")
        self.assertEqual(match_command("استني"), "pause")
        self.assertEqual(match_command("وقفت"), "help")

        async def _offline_run():
            with patch("orb_bridge.voice.transcribe_wav", return_value=None):
                res = await transcribe_wav_async(b"RIFF....", language="en")
            self.assertIsNone(res)

        asyncio.run(_offline_run())


if __name__ == "__main__":
    unittest.main()
