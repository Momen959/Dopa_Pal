import json
import unittest

from orb_bridge import protocol


class ParseEventTests(unittest.TestCase):
    def test_blank_line_is_ignored(self):
        self.assertIsNone(protocol.parse_event("   \n"))

    def test_valid_state_event(self):
        line = json.dumps({"v": 1, "type": "state", "state": "focusing",
                           "from": "idle", "reason": "start", "step_index": 1,
                           "step_count": 2, "remaining_s": 1500,
                           "task": "Essay", "step": "Outline", "profile": "study"})
        event = protocol.parse_event(line)
        self.assertEqual(event.type, "state")
        self.assertEqual(event.get("state"), "focusing")
        self.assertEqual(event.get("step_index"), 1)

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_event('{"v":1,"type":"nope"}')

    def test_unknown_state_is_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_event('{"v":1,"type":"state","state":"dancing"}')

    def test_wrong_version_is_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_event('{"v":2,"type":"heartbeat"}')

    def test_garbage_is_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_event("EVT hello")
        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_event("{not json}")


class OutgoingMessageTests(unittest.TestCase):
    def test_plan_truncates_and_keeps_step_order(self):
        message = protocol.plan_message(
            task="A very long task title that will not fit",
            profile="study",
            steps=[{"title": "Read the chapter carefully", "minutes": 25},
                   {"title": "Write notes", "minutes": 10}],
            auto_start=True,
        )
        self.assertEqual(message["type"], "session_plan")
        self.assertTrue(message["auto_start"])
        self.assertLessEqual(len(message["task"]), 23)
        self.assertEqual(message["steps"][0]["minutes"], 25)
        self.assertEqual(message["steps"][1]["title"], "Write notes")

    def test_voice_command_whitelist(self):
        self.assertEqual(protocol.voice_command_message("start")["command"], "start")
        with self.assertRaises(protocol.ProtocolError):
            protocol.voice_command_message("shutdown")


if __name__ == "__main__":
    unittest.main()
