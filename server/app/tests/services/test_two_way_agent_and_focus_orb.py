"""Comprehensive tests for Two-Way Agent CRUD/Confirmations and Focus Orb (Phase 1 & Phase 2)."""

from __future__ import annotations

import asyncio
import datetime
import io
import json
import struct
import wave
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.integration import IntegrationToken
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import focus_mode, integration_service
from app.services.ai.service import AIService, IngestOptions
from app.services.speech_to_text import SpeechToTextService
from app.services.tts_service import synthesize_cue_wav, synthesize_speech_wav, wav_to_pcm16


def _isolated_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine), engine


def test_ensure_schema_migrations_adds_external_columns_on_legacy_tasks():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, user_id INTEGER, title VARCHAR(255), "
            "raw_source_text TEXT, source_type VARCHAR(50), deadline DATETIME, estimated_hours FLOAT, "
            "interest_tag VARCHAR(100), status VARCHAR(50), created_at DATETIME, pinch_score FLOAT)"
        ))
    ensure_schema_migrations(engine)
    from sqlalchemy import inspect
    cols = {c["name"] for c in inspect(engine).get_columns("tasks")}
    assert {"external_provider", "external_id", "external_url"}.issubset(cols)


def test_tts_16khz_pcm_and_wav_roundtrip():
    cue_wav = synthesize_cue_wav("arcade_fanfare")
    with wave.open(io.BytesIO(cue_wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() > 4000

    pcm = wav_to_pcm16(cue_wav)
    rebuilt = SpeechToTextService.pcm16_bytes_to_wav(pcm, sample_rate=16000)
    with wave.open(io.BytesIO(rebuilt), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnframes() > 4000

    tts = asyncio.run(synthesize_speech_wav("Take one calm micro-step now", language="en"))
    assert tts["sample_rate"] == 16000
    assert tts["audio_url"].startswith("/orb/audio/")
    assert len(tts["audio_wav_base64"]) > 100


def test_oauth_scopes_include_write_permissions():
    SessionLocal, _ = _isolated_session_factory()
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("app.main.Base.metadata.create_all"), \
             patch("app.main.ws_manager.startup", new_callable=AsyncMock), \
             patch("app.main.ws_manager.shutdown", new_callable=AsyncMock), \
             patch("app.main._periodic_google_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_notion_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_jira_sync", new_callable=AsyncMock):
            with make_authenticated_client(app, SessionLocal) as client:
                with patch("app.api.v1.auth_google.GOOGLE_CLIENT_ID", "gid"):
                    g_url = client.get("/api/v1/auth/google/url").json()["url"]
                    assert "calendar.events" in g_url
                    assert "auth%2Ftasks" in g_url or "auth/tasks" in g_url
                with patch("app.api.v1.auth_jira.settings.JIRA_CLIENT_ID", "jid"):
                    j_url = client.get("/api/v1/auth/jira/url").json()["url"]
                    assert "write%3Ajira-work" in j_url or "write:jira-work" in j_url
    finally:
        app.dependency_overrides.clear()


def test_agent_local_crud_and_confirmation_gated_delete_and_external_writes():
    SessionLocal, _ = _isolated_session_factory()

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("app.main.Base.metadata.create_all"), \
             patch("app.main.ws_manager.startup", new_callable=AsyncMock), \
             patch("app.main.ws_manager.shutdown", new_callable=AsyncMock), \
             patch("app.main._periodic_google_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_notion_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_jira_sync", new_callable=AsyncMock):
            # Seed user & Notion/Jira/Google tokens in isolated DB before issuing real session
            db = SessionLocal()
            user = User(email="test@dopapal.app", name="Tester", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            seeded_uid = user.id
            integration_service.save_integration_config(
                db, seeded_uid, "notion", "secret_notion",
                settings={"notion_database_id": "db_123", "property_mapping": {"title": "Name", "deadline": "Due Date", "interest_tag": "Tags"}, "status_field": "Status"},
            )
            integration_service.save_integration_config(
                db, seeded_uid, "jira", "secret_jira",
                settings={"jira_instance_url": "https://team.atlassian.net", "jira_email": "me@team.com", "jira_project_key": "DOP"},
            )
            integration_service.save_integration_config(
                db, seeded_uid, "google", "secret_google",
                expires_in_seconds=7200,
            )
            db.close()

            with make_authenticated_client(app, SessionLocal, user_id=seeded_uid) as client:

                fake_ai = AIService(IngestOptions(use_llm=True))
                mock_llm = MagicMock()
                fake_ai._llm_client = mock_llm

                # 1. SRS v1.2: create_task stages a draft; edit_task & segment_task(apply_to_task=True) stage proposals
                mock_llm.chat_with_tools.side_effect = [
                    {"content": "", "tool_calls": [{"id": "c1", "name": "create_task", "arguments": {"task_text": "Draft Focus Orb docs by Friday 2h"}}]},
                    {"content": "Draft ready for confirmation.", "tool_calls": []},
                ]
                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    r1 = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "Create my spec task"}]})
                assert r1.status_code == 200
                assert client.get("/api/v1/tasks").json() == []
                draft_id = r1.json()["pending_drafts"][0]["id"]
                assert client.post(f"/api/v1/drafts/{draft_id}/confirm").status_code == 200
                assert len(client.get("/api/v1/tasks").json()) == 1

                # Structural edit & segment(apply_to_task=True) MUST require confirmation (FR-AST-01)
                mock_llm.chat_with_tools.side_effect = [
                    {
                        "content": "",
                        "tool_calls": [
                            {"id": "c2", "name": "edit_task", "arguments": {"task_id": 1, "title": "Draft Focus Orb Technical Spec"}},
                            {"id": "c2b", "name": "segment_task", "arguments": {"task_id": 1, "apply_to_task": True}},
                        ],
                    },
                    {"content": "Please confirm rename and split.", "tool_calls": []},
                ]
                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    r_edit = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "Rename and split my spec task"}]})
                assert r_edit.status_code == 200
                edit_actions = r_edit.json()["pending_actions"]
                assert {a["tool_name"] for a in edit_actions} == {"edit_task", "segment_task"}
                for act in edit_actions:
                    assert client.post(f"/api/v1/chat/actions/{act['id']}/confirm").status_code == 200
                tasks = client.get("/api/v1/tasks").json()
                assert tasks[0]["title"] == "Draft Focus Orb Technical Spec"
                assert len(tasks[0]["sub_blocks"]) >= 1

                # 2. Delete task MUST stage confirmation instead of deleting immediately
                mock_llm.chat_with_tools.side_effect = [
                    {"content": "", "tool_calls": [{"id": "c3", "name": "delete_task", "arguments": {"task_id": 1}}]},
                    {"content": "Please confirm deletion of task #1.", "tool_calls": []},
                ]
                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    r_del = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "Delete task #1"}]})
                assert r_del.status_code == 200
                pending = r_del.json()["pending_actions"]
                assert len(pending) == 1
                assert pending[0]["tool_name"] == "delete_task"
                assert len(client.get("/api/v1/tasks").json()) == 1  # Not deleted yet!

                # Confirm via endpoint -> deletes task
                act_id = pending[0]["id"]
                r_confirm = client.post(f"/api/v1/chat/actions/{act_id}/confirm")
                assert r_confirm.status_code == 200
                assert r_confirm.json()["action"]["status"] == "executed"
                assert client.get("/api/v1/tasks").json() == []

                # 3. External create in Jira + Notion stages confirmation, then executes two-way create cleanly
                mock_llm.chat_with_tools.side_effect = [
                    {"content": "", "tool_calls": [{"id": "c4", "name": "create_external_task", "arguments": {"provider": "jira", "title": "Wire ESP32 audio WS", "due_date": "2026-12-20"}}]},
                    {"content": "Confirm creating Jira issue **Wire ESP32 audio WS**?", "tool_calls": []},
                ]
                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    r_ext = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "Create a Jira issue for Wire ESP32 audio WS"}]})
                assert r_ext.status_code == 200
                jira_act = r_ext.json()["pending_actions"][0]
                assert jira_act["tool_name"] == "create_external_task"

                with patch("app.services.jira_service.create_jira_issue", new_callable=AsyncMock, return_value={
                    "success": True,
                    "provider": "jira",
                    "external_id": "DOP-42",
                    "external_url": "https://team.atlassian.net/browse/DOP-42",
                    "title": "Wire ESP32 audio WS",
                }) as mock_jira_create:
                    # Confirm by natural-language chat reply "confirm"
                    r_yes = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "confirm"}]})
                    assert r_yes.status_code == 200
                    assert mock_jira_create.called
                    local_tasks = client.get("/api/v1/tasks").json()
                    assert len(local_tasks) == 1
                    assert local_tasks[0]["external_provider"] == "jira"
                    assert local_tasks[0]["external_id"] == "DOP-42"

                # 4. External update via natural-language cancel leaves Notion untouched
                mock_llm.chat_with_tools.side_effect = [
                    {"content": "", "tool_calls": [{"id": "c5", "name": "update_external_task", "arguments": {"provider": "notion", "external_id": "page_99", "completed": True}}]},
                    {"content": "Confirm marking Notion page_99 Done?", "tool_calls": []},
                ]
                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "Mark Notion page_99 done"}]})
                r_no = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "cancel"}]})
                assert r_no.status_code == 200
                assert "cancelled" in r_no.json()["reply"].lower()
                assert r_no.json()["pending_actions"][0]["status"] == "cancelled"
    finally:
        app.dependency_overrides.clear()


def test_focus_orb_phase1_phase2_and_binary_ws():
    SessionLocal, _ = _isolated_session_factory()

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("app.main.Base.metadata.create_all"), \
             patch("app.main.ws_manager.startup", new_callable=AsyncMock), \
             patch("app.main.ws_manager.shutdown", new_callable=AsyncMock), \
             patch("app.main._periodic_google_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_notion_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_jira_sync", new_callable=AsyncMock):
            with make_authenticated_client(app, SessionLocal) as client:
                # Seed an active task
                created = client.post("/api/v1/tasks/create", json={
                    "title": "Prepare Demo Slides",
                    "deadline": (datetime.datetime.now() + datetime.timedelta(days=2)).isoformat(),
                    "estimated_hours": 1.0,
                    "interest_tag": "design",
                })
                assert created.status_code == 201

                # 1. Pair device & validate auth guard
                pair_resp = client.post("/api/v1/orb/devices/pair", json={"name": "Desk Orb", "device_type": "focus_orb"}).json()
                orb_token = pair_resp["device_token"]
                dev_id = pair_resp["device"]["id"]

                bad_auth = client.get("/api/v1/orb/state", headers={"X-Orb-Token": "invalid_token"})
                assert bad_auth.status_code == 401

                ok_state = client.get("/api/v1/orb/state", headers={"X-Orb-Token": orb_token})
                assert ok_state.status_code == 200
                assert ok_state.json()["orb_state"] == "idle"
                assert ok_state.json()["primary_block"]["task_title"] == "Prepare Demo Slides"

                # 2. Safety settings (brightness cap & silence toggle)
                patched = client.patch(f"/api/v1/orb/devices/{dev_id}", json={"brightness_limit": 55}).json()
                assert patched["snapshot"]["led_profile"]["brightness"] == 55
                assert patched["snapshot"]["led_profile"]["strobe"] is False

                # 3. Connect via real WebSocket /api/v1/ws/orb with device token + binary PCM16 voice stream
                pcm_silence_like = b"".join(struct.pack("<h", 1200 if i % 20 < 10 else -1200) for i in range(8000))  # 0.5s @ 16kHz

                with patch("app.services.orb_service.speech_to_text_service.audio_bytes_to_text_async", new_callable=AsyncMock, return_value="Review hardware BOM by tomorrow 1 hour"):
                    with client.websocket_connect(f"/api/v1/ws/orb?token={orb_token}") as ws:
                        init_msg = json.loads(ws.receive_text())
                        assert init_msg["event"] == "orb_sync"
                        assert init_msg["data"]["device"]["id"] == dev_id

                        ws.send_text(json.dumps({"type": "tap_start"}))
                        started = json.loads(ws.receive_text())
                        assert started["event"] == "orb_state_updated"
                        assert started["data"]["orb_state"] == "surplus_focus"
                        assert started["data"]["led_profile"]["hz"] == 0.2

                        ws.send_text(json.dumps({"type": "voice_start", "format": "pcm16", "sample_rate": 16000}))
                        voice_state = json.loads(ws.receive_text())
                        assert voice_state["data"]["orb_state"] == "voice_ingestion"

                        ws.send_bytes(pcm_silence_like)
                        ws.send_text(json.dumps({"type": "voice_commit"}))

                        # Collect published events until orb_voice_result arrives
                        received = {}
                        for _ in range(5):
                            pkt = json.loads(ws.receive_text())
                            received[pkt["event"]] = pkt["data"]
                            if pkt["event"] == "orb_voice_result":
                                break
                        assert "orb_voice_result" in received
                        assert received["orb_voice_result"]["transcript"] == "Review hardware BOM by tomorrow 1 hour"
                        assert received["orb_voice_result"]["tts"]["audio_url"].startswith("/orb/audio/")

                        # Fetch WAV and raw PCM16 over HTTP clip endpoint
                        clip_url = received["orb_voice_result"]["tts"]["audio_url"]
                        r_wav = client.get(f"/api/v1{clip_url}")
                        assert r_wav.status_code == 200
                        assert r_wav.headers["content-type"].startswith("audio/wav")
                        r_pcm = client.get(f"/api/v1{clip_url}?format=pcm16")
                        assert r_pcm.status_code == 200
                        assert len(r_pcm.content) > 100

                # 4. Double-tap I'm Stuck splits active step into 3 calm steps + spoken coaching WAV
                stuck_resp = client.post("/api/v1/orb/session/stuck", headers={"X-Orb-Token": orb_token}).json()
                assert stuck_resp["rerouted"] is True
                assert len(stuck_resp["new_steps"]) == 3
                assert stuck_resp["tts"]["audio_url"].startswith("/orb/audio/")

                # 5. Physical buttons: focus toggle & complete step
                btn_focus = client.post("/api/v1/orb/button", json={"button": "focus"}, headers={"X-Orb-Token": orb_token}).json()
                assert isinstance(btn_focus["focus_mode_active"], bool)
                if btn_focus["focus_mode_active"]:
                    focus_mode.toggle_focus_mode(False)

                done_resp = client.post("/api/v1/orb/session/complete", headers={"X-Orb-Token": orb_token}).json()
                assert done_resp["snapshot"]["orb_state"] == "arcade_payout"

                # 6. Phase 2: Leave-Home RFID Checklist + Wireless Door Node alert
                client.post("/api/v1/orb/checklist", json={"name": "Keys", "rfid_uid": "04:a1:b2:c3", "is_armed": True})
                client.post("/api/v1/orb/checklist", json={"name": "Wallet", "rfid_uid": "04d4e5f6", "is_armed": True})

                scan_keys = client.post("/api/v1/orb/rfid-scan", json={"rfid_uid": "04A1B2C3"}, headers={"X-Orb-Token": orb_token}).json()
                assert scan_keys["matched"] is True
                assert scan_keys["item"]["name"] == "Keys"

                door_pair = client.post("/api/v1/orb/devices/pair", json={"name": "Front Door", "device_type": "door_node"}).json()
                door_tok = door_pair["device_token"]

                door_alert = client.post("/api/v1/orb/door-event", json={"event_type": "door_opened"}, headers={"X-Orb-Token": door_tok}).json()
                assert door_alert["alert_triggered"] is True
                assert [m["name"] for m in door_alert["missing_items"]] == ["Wallet"]
                assert door_alert["tts"]["audio_url"].startswith("/orb/audio/")

                scan_wallet = client.post("/api/v1/orb/rfid-scan", json={"rfid_uid": "04:D4:E5:F6"}).json()
                assert scan_wallet["checklist"]["all_clear"] is True

                door_ok = client.post("/api/v1/orb/door-event", json={"event_type": "door_opened"}, headers={"X-Orb-Token": door_tok}).json()
                assert door_ok["alert_triggered"] is False
                assert door_ok["missing_items"] == []
    finally:
        app.dependency_overrides.clear()


def test_external_service_write_adapters_build_valid_payloads():
    from app.services import google_service, jira_service, notion_service

    SessionLocal, _ = _isolated_session_factory()
    db = SessionLocal()
    try:
        user = User(email="ext@dopapal.app", name="ExtUser", language="en", wake_time_pref=datetime.time(7, 30))
        db.add(user)
        db.commit()
        db.refresh(user)
        integration_service.save_integration_config(
            db, user.id, "notion", "ntn_tok",
            settings={
                "notion_database_id": "db_abc",
                "property_mapping": {"title": "Name", "deadline": "Due Date", "interest_tag": "Tags"},
                "status_field": "Status",
                "sync_filters": {"completed_status_value": "Done"},
            },
        )
        integration_service.save_integration_config(
            db, user.id, "jira", "jira_tok",
            settings={"jira_instance_url": "https://org.atlassian.net", "jira_email": "ext@dopapal.app", "jira_project_key": "DP"},
        )
        integration_service.save_integration_config(db, user.id, "google", "goog_tok", expires_in_seconds=7200)

        # 1. Notion create + update
        schema_resp = MagicMock()
        schema_resp.raise_for_status.return_value = None
        schema_resp.json.return_value = {"properties": {"Name": {"type": "title"}, "Due Date": {"type": "date"}, "Tags": {"type": "select"}, "Status": {"type": "status"}}}

        page_resp = MagicMock()
        page_resp.raise_for_status.return_value = None
        page_resp.json.return_value = {"id": "page_111", "url": "https://notion.so/page_111"}

        mock_async_client = AsyncMock()
        mock_async_client.__aenter__.return_value.get = AsyncMock(return_value=schema_resp)
        mock_async_client.__aenter__.return_value.post = AsyncMock(return_value=page_resp)
        mock_async_client.__aenter__.return_value.patch = AsyncMock(return_value=page_resp)

        with patch("app.services.notion_service.httpx.AsyncClient", return_value=mock_async_client):
            created_n = asyncio.run(notion_service.create_notion_page(db, user.id, "Study Distributed Systems", due_iso="2026-12-22", tag="study"))
            assert created_n["success"] is True
            assert created_n["external_id"] == "page_111"

            updated_n = asyncio.run(notion_service.update_notion_page(db, user.id, "page_111", completed=True))
            assert updated_n["success"] is True

        # 2. Jira create + transition
        jira_post_resp = MagicMock()
        jira_post_resp.raise_for_status.return_value = None
        jira_post_resp.json.return_value = {"key": "DP-7", "id": "10007"}

        jira_put_resp = MagicMock()
        jira_put_resp.raise_for_status.return_value = None

        jira_tr_resp = MagicMock()
        jira_tr_resp.raise_for_status.return_value = None
        jira_tr_resp.json.return_value = {"transitions": [{"id": "31", "name": "Done"}]}

        mock_jira_client = AsyncMock()
        mock_jira_client.__aenter__.return_value.post = AsyncMock(side_effect=[jira_post_resp, jira_tr_resp])
        mock_jira_client.__aenter__.return_value.put = AsyncMock(return_value=jira_put_resp)
        mock_jira_client.__aenter__.return_value.get = AsyncMock(return_value=jira_tr_resp)

        with patch("app.services.jira_service.httpx.AsyncClient", return_value=mock_jira_client):
            created_j = asyncio.run(jira_service.create_jira_issue(db, user.id, "Build Focus Orb API", due_iso="2026-12-23"))
            assert created_j["success"] is True
            assert created_j["external_id"] == "DP-7"

            updated_j = asyncio.run(jira_service.update_jira_issue(db, user.id, "DP-7", summary="Build Focus Orb WS", target_status="Done"))
            assert updated_j["success"] is True
            assert updated_j["transitioned_to"] == "Done"

        # 3. Google Tasks + Calendar create/update
        g_task_resp = MagicMock()
        g_task_resp.raise_for_status.return_value = None
        g_task_resp.json.return_value = {"id": "gt_99", "title": "Review Notes", "status": "completed"}

        mock_sync_client = MagicMock()
        mock_sync_client.__enter__.return_value.post.return_value = g_task_resp
        mock_sync_client.__enter__.return_value.patch.return_value = g_task_resp

        with patch("app.services.google_service.httpx.Client", return_value=mock_sync_client):
            created_g = google_service.create_google_task(db, user.id, "Review Notes", due_iso="2026-12-24")
            assert created_g["success"] is True
            assert created_g["external_id"] == "@default:gt_99"

            done_g = google_service.update_google_task(db, user.id, "@default:gt_99", completed=True)
            assert done_g["success"] is True
            assert done_g["status"] == "completed"
    finally:
        db.close()
