"""Transports: the device reaches the bridge over WiFi (TCP) or USB serial."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

from . import protocol
from .bridge import OrbBridge
from .config import BridgeConfig
from .dopapal import DopapalClient

logger = logging.getLogger("orb_bridge.server")


class TcpServer:
    """Newline-delimited JSON over TCP. One bridge instance per connection."""

    def __init__(self, config: BridgeConfig, client: DopapalClient) -> None:
        self.config = config
        self.client = client
        self.bridges: list[OrbBridge] = []
        self._server: Optional[asyncio.AbstractServer] = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client, self.config.listen_host, self.config.listen_port
        )
        logger.info("listening on %s:%d", self.config.listen_host, self.config.listen_port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(self, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        logger.info("device connected from %s", peer)

        async def send(message: Dict[str, Any]) -> None:
            writer.write((json.dumps(message) + "\n").encode("utf-8"))
            await writer.drain()

        bridge = OrbBridge(self.config, self.client, send)
        self.bridges.append(bridge)

        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                await self.dispatch(bridge, line.decode("utf-8", "replace"))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if bridge in self.bridges:
                self.bridges.remove(bridge)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001 - closing a dead socket
                pass
            logger.info("device disconnected")

    @staticmethod
    async def dispatch(bridge: OrbBridge, line: str) -> None:
        if protocol.is_boot_noise(line):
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
        except Exception:  # noqa: BLE001 - one bad event must not drop the device
            logger.exception("handler failed for %s", event.type)


class StdinTransport:
    """Reads events from stdin and writes bridge messages to stdout.

    The quickest way to drive the bridge without hardware, and what the
    simulator uses. Lines starting with "say " are treated as voice transcripts.
    """

    def __init__(self, config: BridgeConfig, client: DopapalClient) -> None:
        self.config = config
        self.client = client

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        out_lock = asyncio.Lock()

        async def send(message: Dict[str, Any]) -> None:
            async with out_lock:
                print(json.dumps(message), flush=True)

        bridge = OrbBridge(self.config, self.client, send)
        while True:
            line = await loop.run_in_executor(None, _read_stdin_line)
            if line is None:
                break
            text = line.strip()
            if not text:
                continue
            if text.lower().startswith("say "):
                await bridge.say(text[4:])
                continue
            await TcpServer.dispatch(bridge, text)


def _read_stdin_line() -> Optional[str]:
    try:
        return input()
    except EOFError:
        return None
