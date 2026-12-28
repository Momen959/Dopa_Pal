#!/usr/bin/env python3
"""Convenience entrypoint so `python scripts/orb_serial_bridge.py --port COM3` works from repo root."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "server" / "scripts" / "orb_serial_bridge.py"

if __name__ == "__main__":
    sys.argv[0] = str(TARGET)
    runpy.run_path(str(TARGET), run_name="__main__")
