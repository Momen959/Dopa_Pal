"""Bridge configuration."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional


@dataclass
class BridgeConfig:
    # DopaPal backend. These are the routes the existing server already exposes.
    api_base: str = "http://127.0.0.1:8000/api/v1"
    http_timeout: float = 5.0

    # Where the device connects (WiFi) or which serial port to read (USB).
    transport: str = "tcp"  # tcp | serial | stdin
    listen_host: str = "0.0.0.0"
    listen_port: int = 8787
    serial_port: Optional[str] = None
    serial_baud: int = 115200

    # Session shaping.
    more_time_minutes: int = 5
    max_steps: int = 8
    default_step_minutes: int = 25

    # RFID profile table: uid -> {"profile": str, "task": str|None, "auto_start": bool}
    tags_path: Optional[str] = None
    tags: Dict[str, dict] = field(default_factory=dict)

    # Voice: transcripts are matched to commands here, never on the device.
    voice_commands: bool = True
    voice_language: str = "en"
    ingest_unmatched_voice: bool = False
    sync_orb_api: bool = True

    def load_tags(self) -> None:
        if not self.tags_path:
            return
        path = Path(self.tags_path)
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            self.tags = {str(k).upper().replace(" ", ""): v for k, v in data.items()}
