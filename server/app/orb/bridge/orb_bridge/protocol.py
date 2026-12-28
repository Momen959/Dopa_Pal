"""Wire protocol between the device and the bridge.

One JSON object per line, both directions. Device events are documented in
orb/README.md; this module only validates their shape and gives typed access.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = 1

DEVICE_EVENT_TYPES = {
    "hello",
    "heartbeat",
    "button",
    "motion",
    "tag",
    "voice",
    "voice_audio",
    "state",
    "event",
}

BOOT_NOISE_PREFIXES = (
    "ESP-ROM:",
    "Build:",
    "rst:",
    "boot:",
    "SPIWP:",
    "mode:",
    "load:",
    "entry ",
    "ets ",
)


def is_boot_noise(line: str) -> bool:
    """Return True for expected ESP32-S3 ROM bootloader lines printed on COM reset."""
    stripped = line.strip()
    return any(stripped.startswith(prefix) for prefix in BOOT_NOISE_PREFIXES)

DEVICE_STATES = {"idle", "focusing", "paused", "step_complete", "session_complete", "error"}

VOICE_COMMANDS = ("start", "pause", "resume", "next", "done", "help", "more_time", "end")


class ProtocolError(ValueError):
    """A line from the device could not be understood."""


@dataclass(frozen=True)
class DeviceEvent:
    type: str
    raw: Dict[str, Any]

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    def require(self, key: str) -> Any:
        if key not in self.raw:
            raise ProtocolError(f"{self.type} event missing '{key}'")
        return self.raw[key]


def parse_event(line: str) -> Optional[DeviceEvent]:
    """Parse one line. Returns None for blank lines, raises ProtocolError otherwise."""
    line = line.strip()
    if not line:
        return None
    if not line.startswith("{"):
        raise ProtocolError(f"not a JSON object: {line[:40]!r}")
    try:
        raw = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ProtocolError("event is not an object")
    event_type = raw.get("type")
    if event_type not in DEVICE_EVENT_TYPES:
        raise ProtocolError(f"unknown event type {event_type!r}")
    version = raw.get("v", PROTOCOL_VERSION)
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"unsupported protocol version {version!r}")
    if event_type == "state":
        state = raw.get("state")
        if state not in DEVICE_STATES:
            raise ProtocolError(f"unknown state {state!r}")
    return DeviceEvent(type=str(event_type), raw=raw)


def plan_message(task: str, profile: str, steps: List[Dict[str, Any]],
                 auto_start: bool = False) -> Dict[str, Any]:
    """Bridge -> device: the session the device should run."""
    return {
        "v": PROTOCOL_VERSION,
        "type": "session_plan",
        "task": task[:23],
        "profile": profile[:11],
        "auto_start": bool(auto_start),
        "steps": [
            {
                "title": str(step.get("title", ""))[:23],
                "minutes": int(step.get("minutes", 25)),
            }
            for step in steps
        ],
    }


def hint_message(text: str) -> Dict[str, Any]:
    return {"v": PROTOCOL_VERSION, "type": "hint", "text": text[:23]}


def voice_command_message(command: str) -> Dict[str, Any]:
    normalized = str(command or "").strip().lower().replace(" ", "_")
    if normalized not in VOICE_COMMANDS:
        raise ProtocolError(f"unknown voice command {command!r}")
    return {"v": PROTOCOL_VERSION, "type": "voice_command", "command": normalized}
