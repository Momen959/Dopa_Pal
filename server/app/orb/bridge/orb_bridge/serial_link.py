"""USB serial transport (pyserial).

Same line protocol as TCP. Used when the board is on the bench over USB and the
laptop has no WiFi route to it. Untested without the board.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

from . import protocol
from .bridge import OrbBridge
from .config import BridgeConfig
from .dopapal import DopapalClient

logger = logging.getLogger("orb_bridge.serial")


class SerialTransport:
    def __init__(self, config: BridgeConfig, client: DopapalClient) -> None:
        self.config = config
        self.client = client

    async def run(
        self,
        stop_event: Optional[asyncio.Event] = None,
        enable_console: bool = False,
        reconnect: bool = True,
        reconnect_delay: float = 3.0,
    ) -> None:
        try:
            import serial  # type: ignore
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise SystemExit("pyserial is not installed: pip install pyserial") from exc

        if not self.config.serial_port:
            raise SystemExit("--serial-port is required for the serial transport")

        loop = asyncio.get_running_loop()
        write_lock = asyncio.Lock()
        active_port: list[Any] = [None]

        async def send(message: Dict[str, Any]) -> None:
            port = active_port[0]
            if port is None:
                logger.debug("[ORB -> Device] skipped (serial port %s reconnecting)", self.config.serial_port)
                return
            payload = (json.dumps(message) + "\n").encode("utf-8")
            async with write_lock:
                await loop.run_in_executor(None, port.write, payload)
                await loop.run_in_executor(None, port.flush)
            logger.info("[ORB -> Device] %s", json.dumps(message))

        bridge = OrbBridge(self.config, self.client, send)

        async def console_reader() -> None:
            while stop_event is None or not stop_event.is_set():
                line = await loop.run_in_executor(None, _read_console_line)
                if line is None:
                    break
                text = line.strip()
                if not text:
                    continue
                if text.lower() in {"quit", "exit"}:
                    if stop_event:
                        stop_event.set()
                    break
                if text.lower().startswith("say "):
                    await bridge.say(text[4:])
                elif text.startswith("{"):
                    await _dispatch(bridge, text)
                else:
                    await bridge.say(text)

        console_task = asyncio.create_task(console_reader()) if enable_console else None
        try:
            while stop_event is None or not stop_event.is_set():
                port = None
                try:
                    port = await loop.run_in_executor(
                        None,
                        lambda: serial.Serial(self.config.serial_port, self.config.serial_baud, timeout=0.2),
                    )
                    active_port[0] = port
                    logger.info("[ORB] Serial open on %s @ %d baud", self.config.serial_port, self.config.serial_baud)

                    while stop_event is None or not stop_event.is_set():
                        raw = await loop.run_in_executor(None, port.readline)
                        if not raw:
                            continue
                        await _dispatch(bridge, raw.decode("utf-8", "replace"))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not reconnect:
                        raise
                    logger.warning(
                        "[ORB] Serial port %s unavailable/disconnected (%s). Retrying in %.1fs...",
                        self.config.serial_port,
                        exc,
                        reconnect_delay,
                    )
                finally:
                    active_port[0] = None
                    if port is not None:
                        try:
                            port.close()
                        except Exception:  # noqa: BLE001
                            pass

                if not reconnect or (stop_event is not None and stop_event.is_set()):
                    break
                try:
                    if stop_event is not None:
                        await asyncio.wait_for(stop_event.wait(), timeout=reconnect_delay)
                    else:
                        await asyncio.sleep(reconnect_delay)
                except asyncio.TimeoutError:
                    continue
        finally:
            if console_task is not None:
                console_task.cancel()


def _read_console_line() -> Optional[str]:
    try:
        return input()
    except (EOFError, KeyboardInterrupt):
        return None


async def _dispatch(bridge: OrbBridge, line: str) -> None:
    if protocol.is_boot_noise(line):
        logger.debug("ESP32 boot: %s", line.strip())
        return
    try:
        event = protocol.parse_event(line)
    except protocol.ProtocolError as exc:
        logger.warning("bad line from device: %s", exc)
        return
    if event is None:
        return
    try:
        await bridge.handle(event)
    except Exception:  # noqa: BLE001
        logger.exception("handler failed for %s", event.type)


def run_serial_stream(
    text_stream: Any,
    bridge_factory: Callable[[Callable[[Dict[str, Any]], Awaitable[None]]], OrbBridge],
) -> None:
    """Synchronous line-feed helper for deterministic unit tests and tools."""
    raise NotImplementedError("Use async feed_serial_lines() instead")


async def feed_serial_lines(bridge: OrbBridge, lines: list[str]) -> None:
    """Feed raw serial lines (including ESP32 boot chatter) into an OrbBridge instance."""
    for line in lines:
        await _dispatch(bridge, line)
