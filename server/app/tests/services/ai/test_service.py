from datetime import timedelta
from types import SimpleNamespace

from app.services.ai.schemas import PinchInput, SourceType
from app.services.ai.service import AIService, IngestOptions, resolve_llm_configs


def test_ingest_returns_full_payload_matching_api_contract(fixed_now):
    service = AIService(IngestOptions(use_llm=False))
    raw = "Need to complete the system specification document by next Friday night, should take about 6 hours total."

    result = service.ingest(raw, SourceType.HIGHLIGHT, now=fixed_now)

    assert result.title == "Complete the system specification document"
    assert result.estimated_hours == 6.0
    assert len(result.sub_blocks) == 4
    # The logic intelligently splits 6 hours into 4 chunks based on title complexity
    assert result.sub_blocks[0].sequence == 1
    assert 0.0 <= result.pinch_score <= 100.0


def test_ingest_without_llm_never_touches_nvidia(fixed_now, mocker):
    service = AIService(IngestOptions(use_llm=False))
    spy = mocker.patch("app.services.ai.service.NvidiaClient")
    service.ingest("write the report by friday", SourceType.MANUAL, now=fixed_now)
    spy.assert_not_called()


def test_score_for_bubble_ranks_candidates(fixed_now):
    service = AIService()
    urgent = PinchInput(
        deadline=fixed_now + timedelta(hours=3), created_at=fixed_now,
        interest_tag=None, estimated_hours=1.0, raw_source_text="finish urgent fix",
    )
    distant = PinchInput(
        deadline=fixed_now + timedelta(days=60), created_at=fixed_now,
        interest_tag=None, estimated_hours=1.0, raw_source_text="someday maybe task",
    )
    ranked = service.score_for_bubble({1: distant, 2: urgent}, state_score=80.0, now=fixed_now)
    assert ranked[0][0] == 2


def test_ingest_is_deterministic_for_same_input(fixed_now):
    service = AIService()
    raw = "Refactor the auth module by next Friday, about 4 hours"
    first = service.ingest(raw, SourceType.MANUAL, now=fixed_now)
    second = service.ingest(raw, SourceType.MANUAL, now=fixed_now)
    assert first.title == second.title
    assert first.deadline == second.deadline
    assert first.sub_blocks == second.sub_blocks


def test_resolve_llm_configs_ollama_vs_api_modes():
    base_cfg = SimpleNamespace(
        AI_USE_LLM=True,
        LLM_PROVIDER="ollama",
        LLM_API_BASE_URL="https://api.openai.com/v1",
        LLM_API_KEY="sk-real-test-key",
        LLM_API_MODEL="gpt-4o-mini",
        OLLAMA_BASE_URL="http://host.docker.internal:11434/v1",
        OLLAMA_API_KEY="ollama",
        OLLAMA_MODEL="qwen2.5:0.5b-instruct",
        NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1",
        NVIDIA_API_KEY="your_nvidia_api_key_here",
        NVIDIA_MODEL="nvidia/nemotron-3.5-lightning-30b-a3b",
        LLM_FALLBACK_BASE_URL="",
        LLM_FALLBACK_API_KEY="ollama",
        LLM_FALLBACK_MODEL="",
        OPENAI_API_KEY="",
    )

    use_llm, primary, fallbacks = resolve_llm_configs(base_cfg, in_container=False)
    assert use_llm is True
    assert primary is not None
    assert primary.base_url == "http://127.0.0.1:11434/v1"
    assert primary.model == "qwen2.5:0.5b-instruct"
    assert fallbacks == []

    use_llm_docker, primary_docker, _ = resolve_llm_configs(base_cfg, in_container=True)
    assert use_llm_docker is True
    assert primary_docker is not None
    assert primary_docker.base_url == "http://host.docker.internal:11434/v1"

    base_cfg.LLM_PROVIDER = "api"
    use_api, api_primary, api_fallbacks = resolve_llm_configs(base_cfg, in_container=False)
    assert use_api is True
    assert api_primary is not None
    assert api_primary.base_url == "https://api.openai.com/v1"
    assert api_primary.api_key == "sk-real-test-key"
    assert api_fallbacks == []

    base_cfg.LLM_PROVIDER = "auto"
    use_auto, auto_primary, auto_fallbacks = resolve_llm_configs(base_cfg, in_container=True)
    assert use_auto is True
    assert auto_primary is not None and auto_primary.base_url == "https://api.openai.com/v1"
    assert len(auto_fallbacks) == 1
    assert auto_fallbacks[0].base_url == "http://host.docker.internal:11434/v1"

    base_cfg.LLM_API_KEY = "your_api_key_here"
    use_auto_fallback, fb_primary, fb_fallbacks = resolve_llm_configs(base_cfg, in_container=False)
    assert use_auto_fallback is True
    assert fb_primary is not None and fb_primary.base_url == "http://127.0.0.1:11434/v1"
    assert fb_fallbacks == []

    base_cfg.LLM_PROVIDER = "off"
    assert resolve_llm_configs(base_cfg, in_container=False) == (False, None, [])
