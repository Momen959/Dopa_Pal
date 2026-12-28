"""Optional FastAPI background USB Serial bridge manager (disabled unless ORB_SERIAL_PORT is set)."""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

from app.core.config import settings

logger = logging.getLogger("orb_serial_service")

_STOP_EVENT: Optional[asyncio.Event] = None
_BRIDGE_TASK: Optional[asyncio.Task] = None


def _ensure_orb_bridge_path() -> None:
    bridge_root = str(Path(__file__).resolve().parents[1] / "orb" / "bridge")
    if bridge_root not in sys.path:
        sys.path.insert(0, bridge_root)


async def _serial_auto_attach_loop(port: str, baud: int, stop_event: asyncio.Event) -> None:
    _ensure_orb_bridge_path()
    try:
        from orb_bridge.config import BridgeConfig
        from orb_bridge.dopapal import DopapalClient
        from orb_bridge.serial_link import SerialTransport
    except Exception as exc:  # pragma: no cover - defensive import guard
        logger.warning("ORB_SERIAL_PORT=%s disabled: could not load orb_bridge (%s)", port, exc)
        return

    api_base = f"http://127.0.0.1:8000{settings.API_V1_STR}"
    tags_default = Path(__file__).resolve().parents[1] / "orb" / "bridge" / "tags.example.json"
    config = BridgeConfig(
        api_base=api_base,
        transport="serial",
        serial_port=port,
        serial_baud=baud,
        tags_path=str(tags_default) if tags_default.exists() else None,
        voice_commands=True,
    )
    config.load_tags()

    # Wait briefly so FastAPI/Uvicorn finishes binding HTTP routes before bridge requests start.
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=0.5)
        return
    except asyncio.TimeoutError:
        pass

    logger.info("Optional FastAPI serial bridge enabled on %s @ %d baud", port, baud)
    while not stop_event.is_set():
        try:
            async with DopapalClient(config.api_base, config.http_timeout) as client:
                await SerialTransport(config, client).run(stop_event=stop_event, enable_console=False)
        except asyncio.CancelledError:
            break
        except SystemExit as exc:
            logger.warning("Serial bridge stopped (%s); missing port will never fail FastAPI.", exc)
            break
        except Exception as exc:
            logger.warning("Serial port %s unavailable (%s); retrying in 5s.", port, exc)

        if stop_event.is_set():
            break
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            continue


def start_optional_serial_bridge() -> Optional[asyncio.Task]:
    """Start background serial bridge ONLY when settings.ORB_SERIAL_PORT is configured."""
    global _STOP_EVENT, _BRIDGE_TASK
    port = (settings.ORB_SERIAL_PORT or "").strip()
    if not port:
        return None
    if _BRIDGE_TASK and not _BRIDGE_TASK.done():
        return _BRIDGE_TASK
    _STOP_EVENT = asyncio.Event()
    _BRIDGE_TASK = asyncio.create_task(
        _serial_auto_attach_loop(port, int(settings.ORB_SERIAL_BAUD or 115200), _STOP_EVENT)
    )
    return _BRIDGE_TASK


async def stop_optional_serial_bridge() -> None:
    """Gracefully stop background serial bridge if running."""
    global _STOP_EVENT, _BRIDGE_TASK
    if _STOP_EVENT is not None:
        _STOP_EVENT.set()
    if _BRIDGE_TASK is not None:
        _BRIDGE_TASK.cancel()
        try:
            await _BRIDGE_TASK
        except asyncio.CancelledError:
            pass
    _STOP_EVENT = None
    _BRIDGE_TASK = None
