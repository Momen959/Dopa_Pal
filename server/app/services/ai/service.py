from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from app.services.ai.chunking import ChunkingEngine
from app.services.ai.ingestion import IngestionPipeline
from app.services.ai.llm.nvidia_client import NvidiaClient, NvidiaConfig, NvidiaUnavailableError
from app.services.ai.parsers.challenge_estimator import estimate_challenge
from app.services.ai.pinch import PinchEngine, PinchScoreBreakdown
from app.services.ai.schemas import IngestResult, ParsedTask, PinchInput, SegmentationInput, SegmentationOutput, SourceType
from app.services.ai.segmentation import SegmentationEngine

logger = logging.getLogger(__name__)

_PLACEHOLDER_KEYS = {
    "",
    "your_nvidia_api_key_here",
    "your_api_key_here",
    "your-api-key-here",
    "changeme",
    "none",
}


def _has_real_api_key(value: Optional[str]) -> bool:
    """Return True if an API key is populated and not a template placeholder."""
    cleaned = (value or "").strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    return lowered not in _PLACEHOLDER_KEYS and not lowered.startswith("your_")


def _resolve_ollama_config(cfg: Any, in_container: bool) -> Optional[NvidiaConfig]:
    """Build local Ollama config, rewriting host.docker.internal outside Docker."""
    raw_url = (
        getattr(cfg, "OLLAMA_BASE_URL", "")
        or getattr(cfg, "LLM_FALLBACK_BASE_URL", "")
        or "http://host.docker.internal:11434/v1"
    ).strip()
    model = (
        getattr(cfg, "OLLAMA_MODEL", "")
        or getattr(cfg, "LLM_FALLBACK_MODEL", "")
        or "qwen2.5:0.5b-instruct"
    ).strip()
    if not raw_url or not model:
        return None
    resolved_url = raw_url if in_container else raw_url.replace("host.docker.internal", "127.0.0.1")
    api_key = (
        getattr(cfg, "OLLAMA_API_KEY", "")
        or getattr(cfg, "LLM_FALLBACK_API_KEY", "")
        or "ollama"
    ).strip() or "ollama"
    return NvidiaConfig(
        api_key=api_key,
        base_url=resolved_url,
        model=model,
        timeout_seconds=15.0,
    )


def _resolve_api_config(cfg: Any) -> Optional[NvidiaConfig]:
    """Build external OpenAI-compatible API config from LLM_API_*, NVIDIA_*, or OPENAI_*."""
    api_key = (getattr(cfg, "LLM_API_KEY", "") or "").strip()
    nvidia_key = (getattr(cfg, "NVIDIA_API_KEY", "") or "").strip()
    openai_key = (getattr(cfg, "OPENAI_API_KEY", "") or "").strip()
    custom_url = (getattr(cfg, "LLM_API_BASE_URL", "") or "").strip()
    custom_model = (getattr(cfg, "LLM_API_MODEL", "") or "").strip()

    if _has_real_api_key(api_key):
        default_url = (
            "https://api.openai.com/v1"
            if api_key.startswith("sk-") and not api_key.startswith("sk-or-")
            else (getattr(cfg, "NVIDIA_BASE_URL", "") or "https://integrate.api.nvidia.com/v1")
        )
        base_url = custom_url or default_url
        default_model = (
            "gpt-4o-mini"
            if "api.openai.com" in base_url
            else (getattr(cfg, "NVIDIA_MODEL", "") or "nvidia/nemotron-3.5-lightning-30b-a3b")
        )
        return NvidiaConfig(
            api_key=api_key,
            base_url=base_url.strip(),
            model=custom_model or default_model,
        )

    if _has_real_api_key(nvidia_key):
        return NvidiaConfig(
            api_key=nvidia_key,
            base_url=custom_url or (getattr(cfg, "NVIDIA_BASE_URL", "") or "https://integrate.api.nvidia.com/v1").strip(),
            model=custom_model or (getattr(cfg, "NVIDIA_MODEL", "") or "nvidia/nemotron-3.5-lightning-30b-a3b").strip(),
        )

    if _has_real_api_key(openai_key):
        return NvidiaConfig(
            api_key=openai_key,
            base_url=custom_url or "https://api.openai.com/v1",
            model=custom_model or "gpt-4o-mini",
        )

    return None


def resolve_llm_configs(
    cfg: Any,
    in_container: Optional[bool] = None,
) -> tuple[bool, Optional[NvidiaConfig], list[NvidiaConfig]]:
    """
    Resolve `(use_llm, primary_config, fallback_configs)` from app settings.

    Supports `LLM_PROVIDER`:
      - `off` / `none` / `disabled` / `deterministic`: disable LLM enrichment
      - `ollama` / `local`: force local Ollama only
      - `api` / `nvidia` / `openai` / `cloud` / `remote`: force external API only
      - `auto`: prefer external API when a real key is configured, falling back to Ollama
    """
    if not getattr(cfg, "AI_USE_LLM", False):
        return (False, None, [])

    container_mode = os.path.exists("/.dockerenv") if in_container is None else in_container
    provider = (getattr(cfg, "LLM_PROVIDER", "auto") or "auto").strip().lower()

    if provider in {"off", "none", "disabled", "deterministic"}:
        return (False, None, [])

    ollama_cfg = _resolve_ollama_config(cfg, container_mode)
    api_cfg = _resolve_api_config(cfg)

    if provider in {"ollama", "local"}:
        if ollama_cfg is None:
            logger.warning("LLM_PROVIDER=%s requested, but no Ollama URL/model configured", provider)
            return (False, None, [])
        return (True, ollama_cfg, [])

    if provider in {"api", "nvidia", "openai", "cloud", "remote"}:
        if api_cfg is None:
            logger.warning("LLM_PROVIDER=%s requested, but no valid API key is configured", provider)
            return (False, None, [])
        return (True, api_cfg, [])

    if api_cfg is not None:
        return (True, api_cfg, [ollama_cfg] if ollama_cfg is not None else [])
    if ollama_cfg is not None:
        return (True, ollama_cfg, [])
    return (False, None, [])


@dataclass
class IngestOptions:
    use_llm: bool = False
    block_minutes: int = 120


class AIService:
    """
    Single entry point for the AI module. This is the only class outside
    of services/ai/ that anyone (FastAPI routes, BE1/BE2's services) should
    ever import directly.

    Two responsibilities, matching the two API contracts in the README:
      1. ingest()        -> POST /api/v1/tasks/ingest
      2. score_for_bubble() -> the ranking step behind GET /api/v1/bubble/next

    Plus the new segmentation pipeline:
      3. segment()       -> POST /api/v1/tasks/segment
    """

    def __init__(
        self,
        options: Optional[IngestOptions] = None,
        nvidia_config: Optional[NvidiaConfig] = None,
        fallback_configs: Optional[list[NvidiaConfig]] = None,
    ):
        self._options = options or IngestOptions()

        # If no explicit config is passed and LLM is enabled, resolve from settings
        if self._options.use_llm and nvidia_config is None and fallback_configs is None:
            from app.core.config import settings
            resolved_use_llm, nvidia_config, fallback_configs = resolve_llm_configs(settings)
            if not resolved_use_llm:
                nvidia_config = None
                fallback_configs = []

        self._llm_client = (
            NvidiaClient(config=nvidia_config, fallback_configs=fallback_configs)
            if self._options.use_llm and (nvidia_config or fallback_configs)
            else None
        )
        self._chunker = ChunkingEngine(block_minutes=self._options.block_minutes)
        self._pinch = PinchEngine()
        self._segmenter = SegmentationEngine()

    def ingest(
        self,
        raw_text: str,
        source_type: SourceType | str,
        now: Optional[datetime] = None,
    ) -> IngestResult:
        """
        Full ingestion: parse raw text -> ParsedTask -> chunk into sub-blocks
        -> compute an initial PINCH score (state-neutral, since the task
        doesn't have a daily energy context yet at creation time).

        This does NOT touch the database. The caller (task service) is
        responsible for persisting the `tasks` and `sub_blocks` rows using
        the values on the returned IngestResult.
        """
        now = now or datetime.now()
        pipeline = IngestionPipeline(reference_time=now, llm_client=self._llm_client, use_llm=self._options.use_llm)

        parsed = pipeline.parse(raw_text, source_type)
        llm_challenge_hint = parsed.difficulty if self._options.use_llm else None

        chunk_result = self._chunker.plan_sub_blocks(
            estimated_hours=parsed.estimated_hours,
            deadline=parsed.deadline,
            reference_time=now,
            title=parsed.title,
            interest_tag=parsed.interest_tag or "",
            raw_source_text=parsed.raw_source_text,
            ai_sub_tasks=parsed.ai_sub_tasks,
        )

        pinch_input = PinchInput(
            deadline=parsed.deadline,
            created_at=now,
            interest_tag=parsed.interest_tag,
            user_interest_tags=[],  # caller can re-score later once user profile is loaded
            user_passion_tags=[],   # caller can re-score later once user profile is loaded
            is_novel=True,           # freshly ingested task is novel by definition
            challenge_hint=llm_challenge_hint,
            estimated_hours=parsed.estimated_hours,
            raw_source_text=parsed.raw_source_text,
        )
        
        # Use a more dynamic default state score based on task characteristics
        # Higher complexity tasks get higher initial scores to ensure they don't get buried
        default_state_score = 60.0
        if parsed.interest_tag:
            # Tasks with interest tags might be more engaging, give them a boost
            default_state_score = min(75.0, default_state_score + 10.0)
        if parsed.estimated_hours >= 8.0:
            # Complex, long tasks need more initial priority
            default_state_score = min(80.0, default_state_score + 15.0)
        
        breakdown = self._pinch.score(pinch_input, state_score=default_state_score, now=now)

        return IngestResult(
            title=parsed.title,
            deadline=parsed.deadline,
            estimated_hours=parsed.estimated_hours,
            interest_tag=parsed.interest_tag,
            sub_blocks=chunk_result.sub_blocks,
            ai_sub_tasks=parsed.ai_sub_tasks,
            pinch_score=breakdown.total,
        )

    def score_for_bubble(
        self,
        candidates: dict[int, PinchInput],
        state_score: float,
        now: Optional[datetime] = None,
    ) -> list[tuple[int, PinchScoreBreakdown]]:
        """
        Rank candidate task/sub-block IDs against today's real state_score.
        Returns highest-priority first. The caller (BE2's bubble endpoint)
        decides how many bonus_blocks to surface based on Design Rule #1
        (only show bonus blocks when state_score >= 50) that's a display
        policy, not an AI scoring concern, so it stays out of this module.
        """
        now = now or datetime.now()
        return self._pinch.rank(candidates, state_score, now)

    # ── Task Segmentation Pipeline ────────────────────────────────────

    def segment(self, payload: SegmentationInput) -> SegmentationOutput:
        """
        Task segmentation pipeline: parse raw input → estimate/validate
        duration → apply 2-hour threshold → generate micro-steps → apply
        fog-of-war.

        Uses the LLM for ADHD-optimised micro-step copywriting when
        available; falls back to the deterministic engine otherwise.
        """
        # Attempt LLM-powered micro-step generation
        llm_steps: list[dict] | None = None

        if self._options.use_llm and self._llm_client is not None:
            try:
                title = self._segmenter._extract_title(payload.raw_input)
                total_minutes = self._segmenter._resolve_total_minutes(payload)
                days = self._segmenter._calculate_days_to_deadline(
                    payload.current_timestamp, payload.deadline_timestamp,
                )
                llm_steps = self._llm_client.generate_micro_steps(
                    raw_text=payload.raw_input,
                    parsed_title=title,
                    total_minutes=total_minutes,
                    days_to_deadline=days,
                )
                logger.info(
                    "LLM generated %d micro-steps for segmentation of %r",
                    len(llm_steps), title[:60],
                )
            except NvidiaUnavailableError as exc:
                logger.warning("LLM segmentation skipped (unavailable): %s", exc)
                llm_steps = None

        return self._segmenter.segment(payload, llm_steps=llm_steps)

    # ── Private helpers ───────────────────────────────────────────────

    def _llm_challenge_hint(self, parsed: ParsedTask) -> Optional[str]:
        """
        Best-effort LLM difficulty call, used only to set PINCH's
        challenge_hint at ingest time. Falls back to None on any failure,
        letting PinchEngine's own estimate_challenge() heuristic take over
        instead - ingestion never blocks or errors because of this.
        """
        if self._llm_client is None:
            return None
        try:
            enrichment = self._llm_client.enrich_task(
                raw_text=parsed.raw_source_text, deterministic_title=parsed.title
            )
            return enrichment.get("difficulty")
        except NvidiaUnavailableError:
            return None
