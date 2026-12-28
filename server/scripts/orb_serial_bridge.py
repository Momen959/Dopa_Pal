#!/usr/bin/env python3
"""Primary Focus Orb USB Serial Bridge CLI.

Usage (with DopaPal server running on port 8000):
    uv run --project server python scripts/orb_serial_bridge.py --port COM3
    python server/scripts/orb_serial_bridge.py --port COM3 --baud 115200
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

THIS_FILE = Path(__file__).resolve()
SERVER_DIR = THIS_FILE.parents[1]
ORB_BRIDGE_DIR = SERVER_DIR / "app" / "orb" / "bridge"
DEFAULT_TAGS = ORB_BRIDGE_DIR / "tags.example.json"

for p in (str(ORB_BRIDGE_DIR), str(SERVER_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from orb_bridge.config import BridgeConfig  # noqa: E402
from orb_bridge.dopapal import DopapalClient  # noqa: E402
from orb_bridge.serial_link import SerialTransport  # noqa: E402


def list_available_ports() -> list[str]:
    try:
        from serial.tools import list_ports  # type: ignore
    except ImportError:
        return []
    return [f"{p.device} ({p.description})" for p in list_ports.comports()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orb_serial_bridge.py",
        description="Run the DopaPal Focus Orb USB Serial Bridge with visible event logs.",
    )
    parser.add_argument(
        "--port",
        "--serial-port",
        dest="port",
        default="COM3",
        help="Serial port connected to ESP32-S3 COM UART (default: COM3)",
    )
    parser.add_argument("--baud", type=int, default=115200, help="Serial baud rate (default: 115200)")
    parser.add_argument(
        "--api",
        default="http://127.0.0.1:8000/api/v1",
        help="DopaPal FastAPI base URL (default: %(default)s)",
    )
    parser.add_argument(
        "--tags",
        default=str(DEFAULT_TAGS) if DEFAULT_TAGS.exists() else None,
        help="Path to RFID UID -> profile JSON mapping",
    )
    parser.add_argument("--language", default="en", help="Speech recognition language hint (en or ar)")
    parser.add_argument("--no-console", action="store_true", help="Disable interactive stdin 'say ...' console")
    parser.add_argument("--no-voice", action="store_true", help="Ignore microphone voice commands")
    parser.add_argument(
        "--ingest-unmatched",
        action="store_true",
        help="Forward unmatched spoken phrases to POST /api/v1/orb/voice as new tasks",
    )
    parser.add_argument(
        "--no-reconnect",
        action="store_true",
        help="Exit immediately if COM port is unavailable or disconnects",
    )
    parser.add_argument("--list-ports", action="store_true", help="Print detected COM ports and exit")
    parser.add_argument("--log-level", default="INFO", help="Logging level (INFO, DEBUG, WARNING)")
    return parser


async def run_bridge(args: argparse.Namespace) -> int:
    ports = list_available_ports()
    logger = logging.getLogger("orb_serial_bridge")
    logger.info("DopaPal Focus Orb USB Serial Bridge starting")
    logger.info("Serial target: %s @ %d baud | API: %s", args.port, args.baud, args.api)
    if ports:
        logger.info("Detected COM ports: %s", ", ".join(ports))
    else:
        logger.info("Detected COM ports: none")

    if not args.no_console:
        logger.info("Interactive console enabled — type 'say more time' or raw JSON, or Ctrl+C / 'quit' to exit.")

    config = BridgeConfig(
        api_base=args.api,
        transport="serial",
        serial_port=args.port,
        serial_baud=args.baud,
        tags_path=args.tags,
        voice_commands=not args.no_voice,
        voice_language=args.language,
        ingest_unmatched_voice=args.ingest_unmatched,
    )
    config.load_tags()

    stop_event = asyncio.Event()
    async with DopapalClient(config.api_base, config.http_timeout) as client:
        try:
            await SerialTransport(config, client).run(
                stop_event=stop_event,
                enable_console=not args.no_console,
                reconnect=not args.no_reconnect,
            )
        except Exception as exc:
            logger.error("Could not run serial bridge on %s: %s", args.port, exc)
            if ports:
                logger.info("Available ports on this machine: %s", ", ".join(ports))
            else:
                logger.info("No COM ports detected. Connect the ESP32-S3 'COM' USB-C port and retry.")
            return 1
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_ports:
        ports = list_available_ports()
        if ports:
            for item in ports:
                print(item)
        else:
            print("No serial ports found.")
        return 0

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    try:
        return asyncio.run(run_bridge(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
