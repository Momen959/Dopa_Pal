import json
import unittest

import httpx

from orb_bridge.dopapal import DopapalClient, DopapalError, plan_from_bubble


def make_client(handler):
    transport = httpx.MockTransport(handler)
    raw = httpx.AsyncClient(base_url="http://test/api/v1", transport=transport)
    return DopapalClient("http://test/api/v1", client=raw)


class DopapalClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_focus_mode_toggle_payload(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["body"] = request.content.decode()
            return httpx.Response(200, json={"is_active": True, "priority_boost": 1.0})

        client = make_client(handler)
        data = await client.set_focus_mode(True, 25)
        self.assertTrue(data["is_active"])
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["path"], "/api/v1/focus-mode/toggle")
        body = json.loads(seen["body"])
        self.assertIs(body["is_active"], True)
        self.assertEqual(body["duration_minutes"], 25)

    async def test_complete_sub_block_path(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            return httpx.Response(200, json={"status": "ok"})

        client = make_client(handler)
        await client.complete_sub_block(7)
        self.assertEqual(seen["path"], "/api/v1/sub-blocks/7/complete")

    async def test_add_time_uses_patch_duration(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["body"] = request.content.decode()
            return httpx.Response(200, json={"id": 7, "duration_minutes": 30})

        client = make_client(handler)
        await client.set_sub_block_duration(7, 30)
        self.assertEqual(seen["method"], "PATCH")
        self.assertEqual(seen["path"], "/api/v1/sub-blocks/7")
        self.assertEqual(json.loads(seen["body"])["duration_minutes"], 30)

    async def test_http_error_becomes_dopapal_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"detail": "Task not found"})

        client = make_client(handler)
        with self.assertRaises(DopapalError) as ctx:
            await client.complete_sub_block(999)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertIn("Task not found", str(ctx.exception))


class PlanFromBubbleTests(unittest.TestCase):
    def test_builds_steps_from_primary_and_bonus(self):
        bubble = {
            "state_score": 70,
            "mode": "focused",
            "primary_block": {"sub_block_id": 3, "task_title": "Essay",
                              "block_title": "Outline", "duration_minutes": 25},
            "bonus_blocks": [{"sub_block_id": 4, "task_title": "Essay",
                              "block_title": "Draft intro", "duration_minutes": 15}],
        }
        plan = plan_from_bubble(bubble)
        self.assertEqual(plan["task"], "Essay")
        self.assertEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["steps"][0]["sub_block_id"], 3)
        self.assertEqual(plan["steps"][1]["minutes"], 15)

    def test_empty_bubble(self):
        plan = plan_from_bubble({"primary_block": None, "bonus_blocks": []})
        self.assertEqual(plan["steps"], [])


if __name__ == "__main__":
    unittest.main()
