"""Run the Focus Orb bridge.

  python -m orb_bridge --api http://127.0.0.1:8000/api/v1 --port 8787
  python -m orb_bridge --transport serial --serial-port COM3
  python -m orb_bridge --transport stdin      # type events, or "say start"
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .config import BridgeConfig
from .dopapal import DopapalClient
from .server import StdinTransport, TcpServer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orb_bridge", description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000/api/v1",
                        help="DopaPal API base URL (default: %(default)s)")
    parser.add_argument("--transport", default="tcp", choices=("tcp", "serial", "stdin"))
    parser.add_argument("--host", default="0.0.0.0", help="listen address for tcp")
    parser.add_argument("--port", type=int, default=8787, help="listen port for tcp")
    parser.add_argument("--serial-port", default=None, help="e.g. COM3 or /dev/ttyUSB0")
    parser.add_argument("--serial-baud", type=int, default=115200)
    parser.add_argument("--tags", default=None, help="JSON file: uid -> profile entry")
    parser.add_argument("--more-time", type=int, default=5, dest="more_time_minutes")
    parser.add_argument("--no-voice", action="store_true", help="ignore voice commands")
    parser.add_argument("--log-level", default="INFO")
    return parser


async def run(args: argparse.Namespace) -> None:
    config = BridgeConfig(
        api_base=args.api,
        transport=args.transport,
        listen_host=args.host,
        listen_port=args.port,
        serial_port=args.serial_port,
        serial_baud=args.serial_baud,
        more_time_minutes=args.more_time_minutes,
        tags_path=args.tags,
        voice_commands=not args.no_voice,
    )
    config.load_tags()

    async with DopapalClient(config.api_base, config.http_timeout) as client:
        if config.transport == "tcp":
            server = TcpServer(config, client)
            await server.start()
            try:
                await asyncio.Event().wait()
            finally:
                await server.stop()
        elif config.transport == "serial":
            from .serial_link import SerialTransport

            await SerialTransport(config, client).run()
        else:
            await StdinTransport(config, client).run()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
