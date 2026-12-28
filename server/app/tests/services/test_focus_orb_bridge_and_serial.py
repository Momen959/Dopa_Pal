"""Tests for additive Focus Orb 7-button, pause/resume/end, voice commands, and optional serial bridge."""

from __future__ import annotations

import asyncio
import datetime
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import focus_mode, orb_serial_service


def _isolated_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_seven_buttons_pause_resume_end_and_eight_voice_commands():
    SessionLocal = _isolated_session()

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    seed = SessionLocal()
    user = User(email="orb7@dopapal.app", name="Orb7", language="en", wake_time_pref=datetime.time(7, 30))
    seed.add(user)
    seed.commit()
    seed.refresh(user)
    task = Task(
        user_id=user.id,
        title="Build Focus Orb Prototype",
        raw_source_text="Build Focus Orb Prototype",
        source_type="manual",
        deadline=datetime.datetime.now() + datetime.timedelta(days=1),
        status="pending",
        pinch_score=90.0,
        estimated_hours=1.0,
    )
    seed.add(task)
    seed.commit()
    seed.refresh(task)
    sb1 = SubBlock(task_id=task.id, sequence=1, title="Wire OLED 0x3C", duration_minutes=15, scheduled_date=datetime.date.today(), status="pending")
    sb2 = SubBlock(task_id=task.id, sequence=2, title="Test Buzzer GPIO17", duration_minutes=10, scheduled_date=datetime.date.today(), status="pending")
    seed.add_all([sb1, sb2])
    seed.commit()
    seed.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("app.main.Base.metadata.create_all"), \
             patch("app.main.ws_manager.startup", new_callable=AsyncMock), \
             patch("app.main.ws_manager.shutdown", new_callable=AsyncMock), \
             patch("app.main._periodic_google_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_notion_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_jira_sync", new_callable=AsyncMock):
            with make_authenticated_client(app, SessionLocal) as client:
                # 1. Start via OK button
                r_start = client.post("/api/v1/orb/button", json={"button": "ok"})
                assert r_start.status_code == 200
                snap = r_start.json()["snapshot"]
                assert snap["orb_state"] == "surplus_focus"
                assert snap["firmware_state"] == "focusing"
                assert snap["oled"]["screen"] == "focusing"

                # 2. Pause via OK button -> Resume via OK button
                r_pause = client.post("/api/v1/orb/button", json={"button": "ok"})
                assert r_pause.status_code == 200
                assert r_pause.json()["snapshot"]["orb_state"] == "paused"
                assert r_pause.json()["snapshot"]["firmware_state"] == "paused"
                assert r_pause.json()["snapshot"]["session"]["is_paused"] is True

                r_resume = client.post("/api/v1/orb/button", json={"button": "ok"})
                assert r_resume.status_code == 200
                assert r_resume.json()["snapshot"]["orb_state"] == "surplus_focus"
                assert r_resume.json()["snapshot"]["firmware_state"] == "focusing"

                # 3. Up button adds +5m; Right selects next step
                before_sec = r_resume.json()["snapshot"]["session"]["remaining_seconds"]
                r_up = client.post("/api/v1/orb/button", json={"button": "up"})
                assert r_up.status_code == 200
                assert r_up.json()["snapshot"]["session"]["remaining_seconds"] >= before_sec + 240

                r_right = client.post("/api/v1/orb/button", json={"button": "right"})
                assert r_right.status_code == 200

                # 4. Down requests help (splits current block into 3 steps)
                r_down = client.post("/api/v1/orb/button", json={"button": "down"})
                assert r_down.status_code == 200
                assert r_down.json()["rerouted"] is True
                assert len(r_down.json()["new_steps"]) == 3

                # 5. Left completes current step
                r_left = client.post("/api/v1/orb/button", json={"button": "left"})
                assert r_left.status_code == 200
                assert r_left.json()["snapshot"]["firmware_state"] == "step_complete"

                # 6. Voice commands via natural transcripts & explicit WS commands
                r_v_start = client.post("/api/v1/orb/voice-command", json={"transcript": "okay let's start"})
                assert r_v_start.status_code == 200
                assert r_v_start.json()["snapshot"]["firmware_state"] == "focusing"

                r_v_pause = client.post("/api/v1/orb/voice-command", json={"transcript": "pause please"})
                assert r_v_pause.json()["snapshot"]["firmware_state"] == "paused"

                r_v_resume = client.post("/api/v1/orb/voice-command", json={"transcript": "كمل"})
                assert r_v_resume.json()["snapshot"]["firmware_state"] == "focusing"

                r_v_more = client.post("/api/v1/orb/voice-command", json={"transcript": "more time"})
                assert r_v_more.status_code == 200

                with client.websocket_connect(f"/api/v1/ws/orb?token={client.auth_token}") as ws:
                    _ = json.loads(ws.receive_text())  # orb_sync
                    ws.send_text(json.dumps({"type": "voice_command", "transcript": "end session"}))
                    packets = [json.loads(ws.receive_text()) for _ in range(2)]
                    assert any(
                        pkt["event"] == "orb_state_updated" and pkt["data"]["firmware_state"] == "session_complete"
                        for pkt in packets
                    )

                # 7. Dedicated /orb/session/next, /orb/session/help, /orb/session/sync & GET /orb/door-state
                client.post("/api/v1/orb/session/start")
                r_next = client.post("/api/v1/orb/session/next")
                assert r_next.status_code == 200
                assert r_next.json()["command"] == "next"

                r_help = client.post("/api/v1/orb/session/help")
                assert r_help.status_code == 200
                assert r_help.json()["rerouted"] is True

                r_sync = client.post("/api/v1/orb/session/sync", json={"orb_state": "paused", "remaining_seconds": 420})
                assert r_sync.status_code == 200
                assert r_sync.json()["snapshot"]["firmware_state"] == "paused"
                assert r_sync.json()["snapshot"]["oled"]["remaining_seconds"] == 420

                r_door_state_0 = client.get("/api/v1/orb/door-state")
                assert r_door_state_0.status_code == 200
                assert r_door_state_0.json()["is_clear"] is True

                client.post("/api/v1/orb/checklist", json={"name": "Badge", "rfid_uid": "AA:BB:CC:DD", "is_armed": True})
                client.post("/api/v1/orb/door-event", json={"event_type": "door_opened"})
                r_door_state_1 = client.get("/api/v1/orb/door-state")
                assert r_door_state_1.status_code == 200
                assert r_door_state_1.json()["door_open"] is True
                assert r_door_state_1.json()["alert_active"] is True
                assert [m["name"] for m in r_door_state_1.json()["missing_items"]] == ["Badge"]

                # 8. Back button returns finished session to idle; Menu ends session cleanly
                r_back = client.post("/api/v1/orb/button", json={"button": "back"})
                assert r_back.json()["snapshot"]["firmware_state"] == "idle"
                client.post("/api/v1/orb/session/start")
                r_menu = client.post("/api/v1/orb/button", json={"button": "menu"})
                assert r_menu.json()["snapshot"]["firmware_state"] == "session_complete"
    finally:
        focus_mode.toggle_focus_mode(False)
        app.dependency_overrides.clear()


def test_optional_serial_port_disabled_by_default_and_never_blocks_startup():
    with patch.object(orb_serial_service.settings, "ORB_SERIAL_PORT", ""):
        assert orb_serial_service.start_optional_serial_bridge() is None

    async def _run_with_missing_port():
        with patch.object(orb_serial_service.settings, "ORB_SERIAL_PORT", "COM99_MISSING_DEMO"):
            task = orb_serial_service.start_optional_serial_bridge()
            assert task is not None
            await asyncio.sleep(0.1)
            await orb_serial_service.stop_optional_serial_bridge()

    asyncio.run(_run_with_missing_port())


def test_scripts_orb_serial_bridge_cli_help_and_list_ports():
    repo_root = Path(__file__).resolve().parents[4]
    script_path = repo_root / "scripts" / "orb_serial_bridge.py"
    assert script_path.exists()
    res_help = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_help.returncode == 0
    assert "--port" in res_help.stdout
    res_ports = subprocess.run(
        [sys.executable, str(script_path), "--list-ports"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ports.returncode == 0
