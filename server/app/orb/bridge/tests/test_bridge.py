import json
import unittest

from orb_bridge import protocol
from orb_bridge.bridge import OrbBridge
from orb_bridge.config import BridgeConfig
from orb_bridge.dopapal import DopapalError

BUBBLE = {
    "state_score": 72.0,
    "mode": "focused",
    "primary_block": {"sub_block_id": 11, "task_title": "Essay",
                      "block_title": "Outline", "duration_minutes": 25,
                      "pinch_score": 9.1, "interest_tag": "writing"},
    "bonus_blocks": [{"sub_block_id": 12, "task_title": "Essay",
                      "block_title": "Draft intro", "duration_minutes": 15,
                      "pinch_score": 7.0}],
}


class FakeClient:
    def __init__(self, bubble=None, fail=False):
        self.calls = []
        self.bubble = bubble if bubble is not None else BUBBLE
        self.fail = fail

    async def next_bubble(self):
        self.calls.append(("next_bubble",))
        if self.fail:
            raise DopapalError("boom")
        return self.bubble

    async def set_focus_mode(self, active, duration_minutes=None):
        self.calls.append(("focus", active, duration_minutes))
        if self.fail:
            raise DopapalError("boom")
        return {"is_active": active}

    async def complete_sub_block(self, sub_block_id):
        self.calls.append(("complete", sub_block_id))
        if self.fail:
            raise DopapalError("boom")
        return {"status": "ok"}

    async def set_sub_block_duration(self, sub_block_id, duration_minutes):
        self.calls.append(("duration", sub_block_id, duration_minutes))
        if self.fail:
            raise DopapalError("boom")
        return {"id": sub_block_id}

    async def summary(self):
        self.calls.append(("summary",))
        if self.fail:
            raise DopapalError("boom")
        return "One small step: open the document."


class BridgeTestBase(unittest.IsolatedAsyncioTestCase):
    def make_bridge(self, client=None, tags=None):
        self.client = client or FakeClient()
        self.sent = []

        async def send(message):
            self.sent.append(message)

        config = BridgeConfig(tags=tags or {}, voice_commands=True)
        return OrbBridge(config, self.client, send)

    async def feed(self, bridge, **event):
        event.setdefault("v", 1)
        await bridge.handle(protocol.parse_event(json.dumps(event)))

    def state(self, bridge, **kw):
        return self.feed(bridge, type="state", **kw)


class PlanLoadingTests(BridgeTestBase):
    async def test_no_plan_loads_and_starts_a_plan(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        plans = [m for m in self.sent if m["type"] == "session_plan"]
        self.assertEqual(len(plans), 1)
        self.assertTrue(plans[0]["auto_start"])
        self.assertEqual(len(plans[0]["steps"]), 2)
        self.assertEqual(plans[0]["steps"][0]["title"], "Outline")

    async def test_empty_backlog_sends_hint(self):
        client = FakeClient(bubble={"primary_block": None, "bonus_blocks": []})
        bridge = self.make_bridge(client)
        await self.feed(bridge, type="event", name="no_plan", detail="")
        hints = [m for m in self.sent if m["type"] == "hint"]
        self.assertEqual(hints[0]["text"], "no tasks queued")

    async def test_tag_selects_profile_and_loads_plan(self):
        bridge = self.make_bridge(tags={"A1B2C3D4": {"profile": "study"}})
        await self.feed(bridge, type="tag", uid="a1b2c3d4")
        plans = [m for m in self.sent if m["type"] == "session_plan"]
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["profile"], "study")

    async def test_unknown_tag_is_reported(self):
        bridge = self.make_bridge(tags={})
        await self.feed(bridge, type="tag", uid="DEADBEEF")
        hints = [m for m in self.sent if m["type"] == "hint"]
        self.assertEqual(hints[0]["text"], "tag not registered")


class TransitionMappingTests(BridgeTestBase):
    async def test_start_turns_focus_mode_on_for_the_step_length(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2,
                         remaining_s=1500, task="Essay", step="Outline")
        self.assertIn(("focus", True, 25), self.client.calls)

    async def test_pause_and_resume_toggle_focus_mode(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2)
        await self.state(bridge, state="paused", **{"from": "focusing"},
                         reason="pause", step_index=1, step_count=2)
        await self.state(bridge, state="focusing", **{"from": "paused"},
                         reason="resume", step_index=1, step_count=2)
        self.assertIn(("focus", False, None), self.client.calls)
        self.assertEqual(self.client.calls[-1], ("focus", True, 25))

    async def test_step_complete_reports_the_right_sub_block(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2)
        await self.state(bridge, state="step_complete", **{"from": "focusing"},
                         reason="done", step_index=1, step_count=2)
        self.assertIn(("complete", 11), self.client.calls)
        hints = [m for m in self.sent if m["type"] == "hint"]
        self.assertEqual(hints[-1]["text"], "Draft intro")

    async def test_second_step_completes_second_sub_block(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2)
        await self.state(bridge, state="step_complete", **{"from": "focusing"},
                         reason="dwell", step_index=1, step_count=2)
        await self.state(bridge, state="focusing", **{"from": "step_complete"},
                         reason="dwell", step_index=2, step_count=2)
        await self.state(bridge, state="step_complete", **{"from": "focusing"},
                         reason="done", step_index=2, step_count=2)
        self.assertIn(("complete", 12), self.client.calls)

    async def test_session_complete_turns_focus_mode_off(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="session_complete", **{"from": "step_complete"},
                         reason="dwell", step_index=2, step_count=2)
        self.assertIn(("focus", False, None), self.client.calls)

    async def test_more_time_patches_the_sub_block(self):
        bridge = self.make_bridge()
        await self.feed(bridge, type="event", name="no_plan", detail="")
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2)
        await self.feed(bridge, type="event", name="more_time", detail="Outline")
        self.assertIn(("duration", 11, 30), self.client.calls)

    async def test_help_requests_a_line_from_the_backend(self):
        bridge = self.make_bridge()
        await self.state(bridge, state="focusing", **{"from": "idle"},
                         reason="start", step_index=1, step_count=2)
        await self.feed(bridge, type="event", name="help_requested", detail="Outline")
        hints = [m for m in self.sent if m["type"] == "hint"]
        self.assertIn("One small step", hints[-1]["text"])


class FailureTests(BridgeTestBase):
    async def test_backend_down_does_not_raise(self):
        bridge = self.make_bridge(FakeClient(fail=True))
        await self.feed(bridge, type="event", name="no_plan", detail="")
        hints = [m for m in self.sent if m["type"] == "hint"]
        self.assertEqual(hints[-1]["text"], "backend offline")

    async def test_bad_line_is_ignored_by_the_server_dispatch(self):
        from orb_bridge.server import TcpServer

        bridge = self.make_bridge()
        await TcpServer.dispatch(bridge, "not json")
        self.assertEqual(self.sent, [])


class VoiceTests(BridgeTestBase):
    async def test_transcript_becomes_a_voice_command(self):
        bridge = self.make_bridge()
        command = await bridge.say("okay, more time please")
        self.assertEqual(command, "more_time")
        messages = [m for m in self.sent if m["type"] == "voice_command"]
        self.assertEqual(messages[0]["command"], "more_time")

    async def test_unknown_transcript_sends_nothing(self):
        bridge = self.make_bridge()
        self.assertIsNone(await bridge.say("nice weather"))
        self.assertEqual(self.sent, [])

    async def test_vad_audio_stream_recognizes_command_on_stop(self):
        import base64
        import struct
        from unittest.mock import AsyncMock, patch

        bridge = self.make_bridge()
        await self.feed(bridge, type="voice", state="start", sr=8000, level=1200, peak=1600)
        pcm = struct.pack("<1600h", *([500] * 1600))  # 200 ms @ 8 kHz
        await self.feed(
            bridge,
            type="voice_audio",
            sr=8000,
            fmt="pcm16",
            pcm=base64.b64encode(pcm).decode("ascii"),
        )
        with patch(
            "orb_bridge.voice.transcribe_wav_async",
            new=AsyncMock(return_value="please give me more time"),
        ):
            await self.feed(bridge, type="voice", state="stop", sr=8000, level=300, peak=1600, duration_ms=420)

        commands = [m for m in self.sent if m["type"] == "voice_command"]
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0]["command"], "more_time")

    async def test_serial_feed_skips_esp32_boot_chatter_cleanly(self):
        from orb_bridge.serial_link import feed_serial_lines

        bridge = self.make_bridge()
        await feed_serial_lines(bridge, [
            "ESP-ROM:esp32s3-20210327",
            "Build:Mar 27 2021",
            "rst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)",
            '{"v":1,"type":"hello","fw":"0.2.0","board":"esp32s3"}',
            '{"v":1,"type":"event","name":"no_plan","detail":""}',
        ])
        plans = [m for m in self.sent if m["type"] == "session_plan"]
        self.assertEqual(len(plans), 1)

    async def test_serial_transport_reconnects_after_disconnect(self):
        import asyncio
        import sys
        import types
        from unittest.mock import patch
        from orb_bridge.config import BridgeConfig
        from orb_bridge.serial_link import SerialTransport

        attempts = 0
        stop_ev = asyncio.Event()

        class FakeSerialPort:
            def __init__(self):
                self._lines = [
                    b'{"v":1,"type":"event","name":"no_plan","detail":""}\n',
                ]

            def readline(self):
                if self._lines:
                    return self._lines.pop(0)
                stop_ev.set()
                return b""

            def write(self, data):
                return len(data)

            def flush(self):
                return None

            def close(self):
                return None

        def fake_serial_ctor(*args, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("COM3 unplugged")
            return FakeSerialPort()

        fake_serial_mod = types.SimpleNamespace(Serial=fake_serial_ctor)
        cfg = BridgeConfig(transport="serial", serial_port="COM3")
        client = FakeClient()
        with patch.dict(sys.modules, {"serial": fake_serial_mod}):
            await SerialTransport(cfg, client).run(
                stop_event=stop_ev, enable_console=False, reconnect=True, reconnect_delay=0.05
            )
        self.assertEqual(attempts, 2)
        self.assertIn(("next_bubble",), client.calls)


if __name__ == "__main__":
    unittest.main()
