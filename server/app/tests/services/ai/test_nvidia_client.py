import json
from unittest.mock import MagicMock, patch

import pytest
from openai import APIError

from app.services.ai.llm.nvidia_client import NvidiaClient, NvidiaConfig, NvidiaUnavailableError


@pytest.fixture
def mock_openai():
    with patch("app.services.ai.llm.nvidia_client.OpenAI") as mock:
        yield mock


@pytest.fixture
def dummy_config():
    return NvidiaConfig(api_key="test-key")


def test_enrich_task_success(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_response = MagicMock()
    mock_response.choices[0].message.content = json.dumps({"refined_title": "Draft the proposal", "difficulty": "medium"})
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    result = client.enrich_task("write the proposal", "Write the proposal")

    assert result["refined_title"] == "Draft the proposal"
    assert result["difficulty"] == "medium"


def test_enrich_task_unreachable_raises(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_client.chat.completions.create.side_effect = APIError("API Error", request=MagicMock(), body=None)

    client = NvidiaClient(config=dummy_config)
    with pytest.raises(NvidiaUnavailableError):
        client.enrich_task("anything", "Anything")


def test_enrich_task_bad_json_raises(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "not valid json"
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    with pytest.raises(NvidiaUnavailableError):
        client.enrich_task("anything", "Anything")


def test_enrich_task_strips_unexpected_keys(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_response = MagicMock()
    mock_response.choices[0].message.content = json.dumps({"refined_title": "ok", "malicious_key": "ignored", "difficulty": "low"})
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    result = client.enrich_task("x", "x")
    assert "malicious_key" not in result


def test_is_available_false_on_connection_error(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_client.models.list.side_effect = APIError("error", request=MagicMock(), body=None)

    client = NvidiaClient(config=dummy_config)
    assert client.is_available() is False

def test_is_available_false_without_key():
    client = NvidiaClient(config=NvidiaConfig(api_key=""))
    assert client.is_available() is False


def test_chat_strips_thinking_tags(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_response = MagicMock()
    mock_response.choices[0].message.content = "<think>internal reasoning</think>\nStart with Step 1!"
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    reply = client.chat([{"role": "user", "content": "help"}], system_prompt="coach")
    assert reply == "Start with Step 1!"
    assert "<think>" not in reply


def test_chat_with_tools_parses_function_calls(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    tc = MagicMock()
    tc.id = "call_abc"
    tc.function.name = "create_task"
    tc.function.arguments = json.dumps({"task_text": "Write lab report by Friday 2h"})
    msg = MagicMock()
    msg.content = ""
    msg.tool_calls = [tc]
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=msg)]
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    res = client.chat_with_tools(
        messages=[{"role": "user", "content": "Add lab report"}],
        system_prompt="agent",
        tools=[{"type": "function", "function": {"name": "create_task", "parameters": {}}}],
    )
    assert len(res["tool_calls"]) == 1
    assert res["tool_calls"][0]["name"] == "create_task"
    assert res["tool_calls"][0]["arguments"]["task_text"] == "Write lab report by Friday 2h"


def test_generate_micro_steps_validates_and_filters_cjk(mock_openai, dummy_config):
    mock_client = mock_openai.return_value
    mock_response = MagicMock()
    mock_response.choices[0].message.content = (
        "```json\n"
        + json.dumps([
            {"action_title": "Open project folder", "estimated_minutes": 15, "behavioral_tip": "Low friction", "day_index": 1},
            {"action_title": "交朋友的任务", "estimated_minutes": 25, "behavioral_tip": "bad", "day_index": 1},
        ])
        + "\n```"
    )
    mock_client.chat.completions.create.return_value = mock_response

    client = NvidiaClient(config=dummy_config)
    steps = client.generate_micro_steps("finish project", "Finish project", 45, 2)
    assert len(steps) == 1
    assert steps[0]["action_title"] == "Open project folder"
