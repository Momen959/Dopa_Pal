"""Unit and FastAPI integration tests for Momen's Agent, Ask RAG, Memory, Ambient, and Async STT modules."""

from __future__ import annotations

import asyncio
import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import focus_mode
from app.services.ai.ambient_extractor import AmbientExtractor
from app.services.ai.evals import run_benchmark
from app.services.ai.memory import MemoryEngine
from app.services.ai.rag import AskRAG
from app.services.ai.schemas import SourceType
from app.services.ai.service import AIService, IngestOptions
from app.services.speech_to_text import SpeechToTextService, resolve_stt_language


def _isolated_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_ask_rag_english_and_arabic_grounded_retrieval():
    rag = AskRAG()
    en = rag.answer("Why do I get paralyzed starting tasks and how do micro-steps help?", language="en")
    assert en["reply"]
    assert len(en["sources"]) >= 2
    assert any(s["id"] == "activation-micro-steps" for s in en["sources"])

    ar = rag.answer("كيف أتعامل مع التسويف وشلل البدء؟", language="ar")
    assert any("\u0600" <= ch <= "\u06FF" for ch in ar["reply"])
    assert any(s["id"] == "activation-micro-steps" for s in ar["sources"])


def test_memory_engine_tracks_wake_time_chronotype_and_interest():
    SessionLocal = _isolated_session_factory()
    db = SessionLocal()
    try:
        user = User(
            email="momen@dopapal.app",
            name="Momen",
            language="en",
            wake_time_pref=datetime.time(7, 30),
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        engine = MemoryEngine()
        updates = engine.extract_and_persist(
            db,
            user,
            "I work better at night, usually wake up at 9:30 am, and I'm studying cybersecurity.",
        )
        keys = {(u["category"], u["fact_key"]) for u in updates}
        assert ("preference", "chronotype") in keys
        assert ("schedule", "wake_time_pref") in keys
        assert ("interest", "topic_cybersecurity") in keys
        assert user.wake_time_pref == datetime.time(9, 30)

        prompt_summary = engine.format_for_prompt(db, user.id)
        assert "09:30" in prompt_summary
        assert "Evening / Night peak focus" in prompt_summary
    finally:
        db.close()


def test_ambient_extractor_filters_noise_and_extracts_actionable_item():
    extractor = AmbientExtractor(AIService(IngestOptions(use_llm=False)))
    actionable = extractor.extract(
        "Hello,\nPlease finish the API security audit by next Friday (~3 hours).\n\nBest regards,\nTeam\n> On Monday...",
        source_type="gmail",
        subject="Security Audit Due",
    )
    assert actionable.is_actionable is True
    assert "Best regards" not in actionable.cleaned_text
    assert actionable.estimated_hours >= 2.0

    spam = extractor.extract(
        "Weekly Digest: top tech stories. No action required. Manage preferences or Unsubscribe anytime.",
        source_type="gmail",
        subject="Weekly Digest",
    )
    assert spam.is_actionable is False


def test_stt_language_resolution_and_async_whisper(monkeypatch):
    assert resolve_stt_language("ar") == ("ar", "ar-EG")
    assert resolve_stt_language("en") == ("en", "en-US")
    assert resolve_stt_language("ja") == ("ja", "ja-JP")

    svc = SpeechToTextService()
    monkeypatch.setattr(svc, "_decode_and_normalize_wav", lambda raw: b"RIFF_MOCK_WAV")

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"text": "أحتاج مراجعة الأمن السيبراني غداً لمدة ساعتين"}

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)

    with patch("app.services.speech_to_text.settings.STT_PROVIDER", "openai"), \
         patch("app.services.speech_to_text.settings.STT_API_KEY", "sk-test-whisper-key"), \
         patch("app.services.speech_to_text.httpx.AsyncClient", return_value=mock_http):
        transcript = asyncio.run(svc.audio_bytes_to_text_async(b"fake_webm", language="ar"))

    assert "الأمن السيبراني" in transcript


def test_evals_benchmark_passes_all_cases():
    report = run_benchmark()
    assert report["total"] >= 8
    assert report["passed"] == report["total"], f"Failed eval cases: {report}"


def test_chat_agent_ask_history_ambient_and_summary_endpoints():
    SessionLocal = _isolated_session_factory()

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
             patch("app.api.v1.chat.ws_manager.publish", new_callable=AsyncMock), \
             patch("app.main._periodic_google_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_notion_sync", new_callable=AsyncMock), \
             patch("app.main._periodic_jira_sync", new_callable=AsyncMock):
            with make_authenticated_client(app, SessionLocal) as client:
                # 1. Mock tool-calling LLM response on /chat agent turn
                fake_ai = AIService(IngestOptions(use_llm=True))
                mock_llm = MagicMock()
                mock_llm.chat_with_tools.side_effect = [
                    {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "name": "create_task",
                                "arguments": {"task_text": "Prepare AI Summit slides by Friday 2h"},
                            },
                            {
                                "id": "call_2",
                                "name": "toggle_focus_mode",
                                "arguments": {"is_active": True, "duration_minutes": 45},
                            },
                        ],
                    },
                    {
                        "content": "Done! Added **Prepare AI Summit slides** and turned on Focus Mode.",
                        "tool_calls": [],
                    },
                ]
                fake_ai._llm_client = mock_llm

                with patch("app.api.v1.chat.get_ai_service", return_value=fake_ai):
                    r_agent = client.post(
                        "/api/v1/chat",
                        json={"messages": [{"role": "user", "content": "I work better at night. Add Prepare AI Summit slides by Friday 2h and enable focus mode."}]},
                    )
                assert r_agent.status_code == 200
                data_agent = r_agent.json()
                assert data_agent["mode"] == "agent"
                assert "create_task" in data_agent["tools_executed"]
                assert "toggle_focus_mode" in data_agent["tools_executed"]
                assert "Prepare AI Summit slides" in data_agent["reply"]
                assert focus_mode.is_focus_mode_active() is True
                focus_mode.toggle_focus_mode(False)

                # SRS v1.2 FR-CAP-03: create_task stages a draft; task list stays empty until confirmed
                assert client.get("/api/v1/tasks").json() == []
                assert len(data_agent["pending_drafts"]) == 1
                draft_id = data_agent["pending_drafts"][0]["id"]
                r_conf_draft = client.post(f"/api/v1/drafts/{draft_id}/confirm")
                assert r_conf_draft.status_code == 200
                tasks_resp = client.get("/api/v1/tasks").json()
                assert any(t["source_type"] == SourceType.ASSISTANT.value for t in tasks_resp)

                # 2. Ask Mode (read-only RAG)
                det_ai = AIService(IngestOptions(use_llm=False))
                with patch("app.api.v1.chat.get_ai_service", return_value=det_ai):
                    r_ask = client.post(
                        "/api/v1/chat",
                        json={"mode": "ask", "messages": [{"role": "user", "content": "What is PINCH and why does it help ADHD motivation?"}]},
                    )
                    assert r_ask.status_code == 200
                    data_ask = r_ask.json()
                    assert data_ask["mode"] == "ask"
                    assert data_ask["tools_executed"] == []
                    assert len(data_ask["sources"]) >= 1

                    # 3. Chat history & continuous memory persisted
                    hist = client.get("/api/v1/chat/history").json()["messages"]
                    assert len(hist) >= 4
                    mems = client.get("/api/v1/memory").json()["memories"]
                    assert any(m["fact_key"] == "chronotype" for m in mems)

                    # 4. Ambient extract endpoint
                    r_amb = client.post(
                        "/api/v1/ambient/extract",
                        json={
                            "subject": "Database Lab 4",
                            "source_type": "canvas",
                            "raw_text": "Please upload Lab 4 ER diagram by Thursday, 3 hours.\nThanks,\nTA",
                        },
                    )
                    assert r_amb.status_code == 200
                    assert r_amb.json()["is_actionable"] is True

                # 5. Localized failure-neutral /bubble/summary (EN + AR)
                with patch("app.services.task_service.get_ai_service", return_value=det_ai):
                    r_sum_en = client.get("/api/v1/bubble/summary")
                    assert r_sum_en.status_code == 200
                    assert "pending task" in r_sum_en.json()["text"].lower()

                    db = SessionLocal()
                    u = db.query(User).first()
                    u.language = "ar"
                    # Add a missed past sub-block to verify calibration message
                    t = db.query(Task).first()
                    db.add(SubBlock(task_id=t.id, sequence=99, title="Missed step", duration_minutes=20, scheduled_date=datetime.date.today() - datetime.timedelta(days=1), status="pending"))
                    db.commit()
                    db.close()

                    r_sum_ar = client.get("/api/v1/bubble/summary")
                    assert r_sum_ar.status_code == 200
                    assert "بهدوء" in r_sum_ar.json()["text"]
    finally:
        app.dependency_overrides.clear()
