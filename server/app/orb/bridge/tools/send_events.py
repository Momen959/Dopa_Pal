"""Send orb events to a running bridge, for testing the laptop side alone.

  python tools/send_events.py --port 8787 button ok short
  python tools/send_events.py --port 8787 tag A1B2C3D4
  python tools/send_events.py --port 8787 voice-start
  python tools/send_events.py --port 8787 raw '{"v":1,"type":"state","state":"idle"}'

Anything the bridge sends back is printed, which is the fastest way to see what
the laptop would do without wiring the board.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time


def build_payload(args: argparse.Namespace) -> dict:
    if args.kind == "button":
        return {"v": 1, "type": "button", "btn": args.value, "action": args.action}
    if args.kind == "tag":
        return {"v": 1, "type": "tag", "uid": args.value.upper()}
    if args.kind == "motion":
        return {"v": 1, "type": "motion", "state": args.value or "start"}
    if args.kind == "voice-start":
        return {"v": 1, "type": "voice", "state": "start", "level": 1200.0, "peak": 4000.0}
    if args.kind == "voice-stop":
        return {"v": 1, "type": "voice", "state": "stop", "level": 300.0,
                "peak": 4200.0, "duration_ms": 900, "bins": [0] * 8}
    if args.kind == "raw":
        return json.loads(args.value)
    raise SystemExit(f"unknown kind {args.kind}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("button", "tag", "motion", "voice-start",
                                         "voice-stop", "raw"))
    parser.add_argument("value", nargs="?", default="")
    parser.add_argument("--action", default="short")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--listen", type=float, default=1.0,
                        help="seconds to wait for bridge replies")
    args = parser.parse_args()

    payload = build_payload(args)
    with socket.create_connection((args.host, args.port), timeout=5) as sock:
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        sock.settimeout(args.listen)
        deadline = time.time() + args.listen
        buffer = b""
        while time.time() < deadline:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            buffer += chunk
        for line in buffer.decode("utf-8", "replace").splitlines():
            if line.strip():
                print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
