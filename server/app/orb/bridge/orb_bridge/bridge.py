"""Maps orb events onto DopaPal focus-session actions.

The device owns the session state machine (it has to work with the laptop
asleep). This side is the translator: it turns the device's transitions into
calls on the existing backend, and turns backend answers into the plan and the
one-line hints the device displays.

Mapping, in one place:

  device event                      DopaPal call
  --------------------------------  ----------------------------------------
  event no_plan                     GET  /bubble/next  -> session_plan
  tag <uid>                         tag table -> GET /bubble/next -> session_plan
  state focusing  (start)           POST /focus-mode/toggle {is_active: true}
  state focusing  (resume/presence) POST /focus-mode/toggle {is_active: true}
  state paused                      POST /focus-mode/toggle {is_active: false}
  state step_complete               POST /sub-blocks/{id}/complete
  state session_complete            POST /focus-mode/toggle {is_active: false}
  event more_time                   PATCH /sub-blocks/{id} {duration_minutes}
  event help_requested              GET  /bubble/summary -> hint
"""

from __future__ import annotations

import base64
import binascii
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

from . import protocol
from . import tags as tags_module
from . import voice as voice_module
from .config import BridgeConfig
from .dopapal import DopapalClient, DopapalError, plan_from_bubble

logger = logging.getLogger("orb_bridge.bridge")

SendFn = Callable[[Dict[str, Any]], Awaitable[None]]


class OrbBridge:
    def __init__(self, config: BridgeConfig, client: DopapalClient,
                 send: SendFn) -> None:
        self.config = config
        self.client = client
        self._send = send
        self.plan: List[Dict[str, Any]] = []
        self.task: str = ""
        self.profile: str = ""
        self.state: str = "idle"
        self.step_index: int = 0
        self._audio_buf = voice_module.UtteranceAudioBuffer()

    # ------------------------------------------------------------- utilities
    async def send(self, message: Dict[str, Any]) -> None:
        await self._send(message)

    async def hint(self, text: str) -> None:
        if not text:
            return
        await self.send(protocol.hint_message(text))

    def current_step(self) -> Optional[Dict[str, Any]]:
        if 1 <= self.step_index <= len(self.plan):
            return self.plan[self.step_index - 1]
        return None

    # ----------------------------------------------------------- plan loading
    async def load_plan(self, profile: str = "", auto_start: bool = False) -> bool:
        try:
            bubble = await self.client.next_bubble()
        except DopapalError as exc:
            logger.warning("plan fetch failed: %s", exc)
            await self.hint("backend offline")
            return False

        built = plan_from_bubble(bubble, max_steps=self.config.max_steps,
                                 default_minutes=self.config.default_step_minutes)
        if not built["steps"]:
            await self.hint("no tasks queued")
            return False

        self.plan = built["steps"]
        self.task = built["task"] or "Focus"
        self.profile = profile
        self.step_index = 0
        await self.send(protocol.plan_message(self.task, profile, self.plan,
                                              auto_start=auto_start))
        logger.info("plan loaded: %d step(s), task=%r profile=%r",
                    len(self.plan), self.task, profile)
        return True

    # ---------------------------------------------------------------- events
    async def handle(self, event: protocol.DeviceEvent) -> None:
        handler = {
            "hello": self._on_hello,
            "heartbeat": self._on_heartbeat,
            "button": self._on_button,
            "motion": self._on_motion,
            "voice": self._on_voice,
            "voice_audio": self._on_voice_audio,
            "tag": self._on_tag,
            "state": self._on_state,
            "event": self._on_event,
        }.get(event.type)
        if handler is None:
            return
        await handler(event)

    async def _sync_orb_optional(self, label: str, coro_fn: Callable[[], Awaitable[Any]]) -> Optional[Any]:
        if not self.config.sync_orb_api:
            return None
        try:
            return await coro_fn()
        except DopapalError as exc:
            logger.debug("optional orb sync (%s) skipped: %s", label, exc)
            return None

    async def _on_hello(self, event: protocol.DeviceEvent) -> None:
        logger.info("[ORB] Device connected: fw=%s board=%s", event.get("fw", "?"), event.get("board", "esp32s3"))

    async def _on_heartbeat(self, event: protocol.DeviceEvent) -> None:
        return

    async def _on_button(self, event: protocol.DeviceEvent) -> None:
        btn = str(event.get("btn", ""))
        action = str(event.get("action", "short"))
        logger.info("[ORB] Button pressed: %s (%s)", btn, action)

    async def _on_motion(self, event: protocol.DeviceEvent) -> None:
        state = str(event.get("state", ""))
        detected = state == "start"
        logger.info("[ORB] PIR motion: %s (presence=%s)", state, detected)
        if hasattr(self.client, "orb_presence"):
            await self._sync_orb_optional("presence", lambda: self.client.orb_presence(detected))

    async def _on_voice_audio(self, event: protocol.DeviceEvent) -> None:
        raw_b64 = str(event.get("pcm") or event.get("data") or "")
        if not raw_b64:
            return
        sr = int(event.get("sr") or 8000)
        try:
            pcm_bytes = base64.b64decode(raw_b64, validate=False)
        except (binascii.Error, ValueError):
            logger.warning("[ORB] Dropped malformed base64 voice_audio chunk")
            return
        self._audio_buf.append(pcm_bytes, sample_rate=sr)

    async def _on_voice(self, event: protocol.DeviceEvent) -> None:
        state = str(event.get("state", ""))
        if state == "start":
            sr = int(event.get("sr") or 8000)
            self._audio_buf.reset(sample_rate=sr)
            logger.info("[ORB] Mic VAD speech started (level=%s peak=%s)", event.get("level"), event.get("peak"))
            return

        dur_ms = int(event.get("duration_ms") or 0)
        wav = self._audio_buf.finalize_wav()
        logger.info("[ORB] Mic VAD speech ended (dur=%dms wav_bytes=%d)", dur_ms, len(wav))
        if wav and self.config.voice_commands:
            await self._process_voice_wav(wav)

    async def _process_voice_wav(self, wav_bytes: bytes) -> Optional[str]:
        transcript = await voice_module.transcribe_wav_async(wav_bytes, language=self.config.voice_language)
        if not transcript:
            logger.info("[ORB] Voice STT returned no intelligible speech")
            return None
        # FR-CAP-13 / NFR-PRIV-01: never log captured speech transcript text.
        logger.info("[ORB] Voice STT succeeded (length=%d)", len(transcript))
        cmd = await self.say(transcript)
        if cmd:
            return cmd
        if self.config.ingest_unmatched_voice and hasattr(self.client, "orb_voice_upload"):
            res = await self._sync_orb_optional("voice_upload", lambda: self.client.orb_voice_upload(wav_bytes))
            if isinstance(res, dict) and res.get("task", {}).get("title"):
                await self.hint(str(res["task"]["title"]))
        return None

    async def _on_tag(self, event: protocol.DeviceEvent) -> None:
        uid = str(event.get("uid", ""))
        rfid_res = None
        if hasattr(self.client, "orb_rfid_scan"):
            rfid_res = await self._sync_orb_optional("rfid_scan", lambda: self.client.orb_rfid_scan(uid))
        entry = tags_module.lookup(self.config.tags, uid)
        if entry is None:
            if isinstance(rfid_res, dict) and rfid_res.get("matched") and rfid_res.get("item"):
                item_name = str(rfid_res["item"].get("name") or "Item")
                logger.info("[ORB] RFID tag %s verified checklist item %r", uid, item_name)
                await self.hint(f"Checked: {item_name}")
                return
            logger.info("[ORB] Unknown RFID tag %s", uid)
            await self.hint("tag not registered")
            return
        profile = str(entry.get("profile", uid[-4:]))
        auto_start = bool(entry.get("auto_start", True))
        logger.info("[ORB] RFID tag %s -> profile %r", uid, profile)
        await self.load_plan(profile=profile, auto_start=auto_start)

    async def _on_state(self, event: protocol.DeviceEvent) -> None:
        state = str(event.get("state", ""))
        reason = str(event.get("reason", ""))
        previous = self.state
        self.state = state
        step_index = event.get("step_index")
        if isinstance(step_index, int) and step_index > 0:
            self.step_index = step_index

        logger.info("[ORB] State %s -> %s (reason=%s, step=%s/%s)",
                    previous, state, reason, self.step_index, event.get("step_count", len(self.plan)))

        if state == "focusing":
            await self._focus_on()
            step = self.current_step()
            sub_block_id = step.get("sub_block_id") if step else None
            minutes = int(step["minutes"]) if step and step.get("minutes") else None
            if hasattr(self.client, "orb_session_action"):
                if reason in ("resume", "presence"):
                    await self._sync_orb_optional("resume", lambda: self.client.orb_session_action("resume"))
                else:
                    await self._sync_orb_optional(
                        "start",
                        lambda: self.client.orb_session_action(
                            "start",
                            sub_block_id=sub_block_id,
                            duration_minutes=minutes,
                        ),
                    )
        elif state == "paused":
            await self._set_focus(False)
            if hasattr(self.client, "orb_session_action"):
                await self._sync_orb_optional("pause", lambda: self.client.orb_session_action("pause"))
        elif state == "step_complete":
            await self._complete_step()
            if hasattr(self.client, "orb_sync_state"):
                await self._sync_orb_optional(
                    "step_complete",
                    lambda: self.client.orb_sync_state("arcade_payout"),
                )
        elif state == "session_complete":
            await self._set_focus(False)
            if hasattr(self.client, "orb_session_action"):
                await self._sync_orb_optional("end", lambda: self.client.orb_session_action("end"))
        elif state == "idle" and reason == "back":
            if hasattr(self.client, "orb_button"):
                await self._sync_orb_optional("back", lambda: self.client.orb_button("back"))
        elif state == "error":
            await self.hint("laptop lost")

    async def _on_event(self, event: protocol.DeviceEvent) -> None:
        name = str(event.get("name", ""))
        detail = str(event.get("detail", ""))
        if name == "no_plan":
            await self.load_plan(profile=self.profile, auto_start=True)
        elif name == "help_requested":
            await self._help(detail)
        elif name == "more_time":
            await self._add_time()
        elif name == "time_up":
            logger.info("[ORB] Device alert event: %s (%s)", name, detail)
            if hasattr(self.client, "orb_session_action"):
                await self._sync_orb_optional("overtime", lambda: self.client.orb_session_action("overtime"))
        elif name == "nudge":
            logger.info("[ORB] Device alert event: %s (%s)", name, detail)
        else:
            logger.debug("[ORB] Device event %s (%s)", name, detail)

    # ---------------------------------------------------------------- actions
    async def _focus_on(self) -> None:
        step = self.current_step()
        minutes = int(step["minutes"]) if step else self.config.default_step_minutes
        await self._set_focus(True, minutes)

    async def _set_focus(self, active: bool, minutes: Optional[int] = None) -> None:
        try:
            await self.client.set_focus_mode(active, minutes)
        except DopapalError as exc:
            logger.warning("focus-mode toggle failed: %s", exc)
            await self.hint("backend offline")

    async def _complete_step(self) -> None:
        step = self.current_step()
        next_step = self.plan[self.step_index] if self.step_index < len(self.plan) else None
        if next_step:
            await self.hint(str(next_step.get("title", "")))
        if not step or step.get("sub_block_id") is None:
            return
        try:
            await self.client.complete_sub_block(int(step["sub_block_id"]))
        except DopapalError as exc:
            logger.warning("complete sub-block failed: %s", exc)
            await self.hint("backend offline")

    async def _add_time(self) -> None:
        step = self.current_step()
        if not step:
            return
        step["minutes"] = int(step.get("minutes", 0)) + self.config.more_time_minutes
        if step.get("sub_block_id") is None:
            return
        try:
            await self.client.set_sub_block_duration(int(step["sub_block_id"]),
                                                     int(step["minutes"]))
        except DopapalError as exc:
            logger.warning("add time failed: %s", exc)
            await self.hint("backend offline")
        if hasattr(self.client, "orb_session_action"):
            await self._sync_orb_optional(
                "extend",
                lambda: self.client.orb_session_action("extend", extra_minutes=self.config.more_time_minutes),
            )

    async def _help(self, detail: str) -> None:
        if self.config.sync_orb_api and hasattr(self.client, "orb_stuck"):
            try:
                res = await self.client.orb_stuck()
                tip = str(res.get("spoken_tip") or "")
                if tip:
                    logger.info("[ORB] Help/Stuck rerouted (%r): %s", detail, tip)
                    await self.hint(tip)
                    return
            except DopapalError as exc:
                logger.debug("orb/session/stuck fallback to summary: %s", exc)

        try:
            text = await self.client.summary()
        except DopapalError as exc:
            logger.warning("help request failed: %s", exc)
            await self.hint("backend offline")
            return
        logger.info("[ORB] Help for %r: %s", detail, text)
        await self.hint(text)

    # ----------------------------------------------------------------- voice
    async def say(self, transcript: str) -> Optional[str]:
        """Map a transcript to a command and forward it to the device."""
        from .voice import match_command

        if not self.config.voice_commands:
            return None
        command = match_command(transcript)
        if command is None:
            logger.info("no voice command matched (length=%d)", len(transcript or ""))
            return None
        logger.info("voice command matched: %s", command)
        await self.send(protocol.voice_command_message(command))
        return command
