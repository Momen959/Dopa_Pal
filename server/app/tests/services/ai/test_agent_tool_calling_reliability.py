"""Reliability tests for AgentRunner tool calling, multi-turn resolution, and small-model guards."""

from __future__ import annotations

import asyncio
import datetime
from unittest.mock import MagicMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.task import Task
from app.models.user import User
from app.services.ai.agent import AgentRunner
from app.services.ai.llm.nvidia_client import NvidiaConfig
from app.services.ai.service import AIService, IngestOptions


def _make_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    user = User(
        email="agent-test@dopapal.app",
        name="Tester",
        language="en",
        wake_time_pref=datetime.time(8, 0),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return db, user


def test_multi_turn_contextual_task_creation_when_llm_leaks_tool_name():
    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm.chat_with_tools.return_value = {
            "content": "I'm sorry, you can create it using the `create_task` function.",
            "tool_calls": [],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        result = asyncio.run(runner.run([
            {"role": "user", "content": "I have a science class tomorrow at 2 pm"},
            {"role": "assistant", "content": "Got it — a science class tomorrow at 2 pm."},
            {"role": "user", "content": "make a task for this event"},
        ], db=db, user=user))

        assert "create_task" in result.tools_executed
        # SRS v1.2 FR-CAP-03: creates a TaskDraft first; tasks table remains empty until confirmed
        assert db.query(Task).filter(Task.user_id == user.id).all() == []
        assert len(result.pending_drafts) == 1
        assert "science" in result.pending_drafts[0]["title"].lower()
    finally:
        db.close()


def test_greeting_does_not_trigger_any_tool():
    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm.chat_with_tools.return_value = {
            "content": "Hello! How can I help you focus today?",
            "tool_calls": [],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        result = asyncio.run(runner.run([{"role": "user", "content": "hi how are you?"}], db=db, user=user))
        assert result.tools_executed == []
        assert "Hello" in result.reply
    finally:
        db.close()


def test_pending_confirmation_never_uses_hallucinated_llm_claim():
    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm._config = NvidiaConfig(
            api_key="ollama",
            base_url="http://host.docker.internal:11434/v1",
            model="qwen2.5:0.5b-instruct",
        )
        mock_llm.chat_with_tools.side_effect = [
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "c1",
                        "name": "create_external_task",
                        "arguments": {"provider": "jira", "title": "Fix sensor rail"},
                    }
                ],
            },
            {
                "content": "The Jira issue has been created successfully!",
                "tool_calls": [],
            },
        ]
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        result = asyncio.run(runner.run(
            [{"role": "user", "content": "create a jira issue called Fix sensor rail"}],
            db=db,
            user=user,
        ))
        assert result.tools_executed == ["create_external_task"]
        assert len(result.pending_actions) == 1
        assert result.pending_actions[0]["status"] == "pending"
        assert "confirm" in result.reply.lower()
        assert "created successfully" not in result.reply.lower()
    finally:
        db.close()


def test_small_local_model_normalizes_connected_services_vs_external_items():
    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm._config = NvidiaConfig(
            api_key="ollama",
            base_url="http://host.docker.internal:11434/v1",
            model="qwen2.5:0.5b-instruct",
        )
        mock_llm.chat_with_tools.return_value = {
            "content": "",
            "tool_calls": [
                {"id": "c1", "name": "query_external_items", "arguments": {"provider": "notion"}}
            ],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        res = asyncio.run(runner.run(
            [{"role": "user", "content": "which services are connected?"}],
            db=db,
            user=user,
        ))
        assert res.tools_executed == ["list_connected_services"]
        assert "Connected services:" in res.reply
    finally:
        db.close()


def test_inline_fenced_generic_tool_call_executes():
    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm.chat_with_tools.return_value = {
            "content": '```json\n{"name": "query_tasks", "arguments": {"status": "pending"}}\n```',
            "tool_calls": [],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        res = asyncio.run(runner.run(
            [{"role": "user", "content": "show my tasks"}],
            db=db,
            user=user,
        ))
        assert res.tools_executed == ["query_tasks"]
        assert "0 pending tasks" in res.reply
    finally:
        db.close()


def test_tool_execution_exception_returns_error_json_instead_of_500():
    from unittest.mock import patch

    db, user = _make_db()
    try:
        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm._config = NvidiaConfig(
            api_key="ollama",
            base_url="http://host.docker.internal:11434/v1",
            model="qwen2.5:0.5b-instruct",
        )
        mock_llm.chat_with_tools.return_value = {
            "content": "",
            "tool_calls": [
                {"id": "c1", "name": "query_external_items", "arguments": {"provider": "notion"}}
            ],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        with patch("app.services.ai.agent.execute_tool_now", side_effect=RuntimeError("DNS down")):
            res = asyncio.run(runner.run(
                [{"role": "user", "content": "list my notion pages"}],
                db=db,
                user=user,
            ))
        assert res.tools_executed == ["query_external_items"]
        assert "DNS down" in res.reply
    finally:
        db.close()
