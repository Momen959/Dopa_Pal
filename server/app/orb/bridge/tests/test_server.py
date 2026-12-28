import asyncio
import json
import unittest

from orb_bridge.config import BridgeConfig
from orb_bridge.server import TcpServer
from tests.test_bridge import FakeClient


class TcpServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_round_trip_over_tcp(self):
        config = BridgeConfig(listen_host="127.0.0.1", listen_port=0)
        client = FakeClient()
        server = TcpServer(config, client)
        server._server = await asyncio.start_server(
            server._handle_client, "127.0.0.1", 0
        )
        port = server._server.sockets[0].getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write((json.dumps({"v": 1, "type": "event", "name": "no_plan",
                                  "detail": ""}) + "\n").encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=2)
        message = json.loads(line)
        self.assertEqual(message["type"], "session_plan")
        self.assertTrue(message["auto_start"])
        writer.close()
        await writer.wait_closed()
        server._server.close()
        await server._server.wait_closed()


if __name__ == "__main__":
    unittest.main()
