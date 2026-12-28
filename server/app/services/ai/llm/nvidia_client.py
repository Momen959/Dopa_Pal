from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Optional

from openai import OpenAI, APIError, APIConnectionError, APITimeoutError

logger = logging.getLogger(__name__)


class _RedactSdkPayloadFilter(logging.Filter):
    """FR-CAP-13 / NFR-PRIV-01: prevent OpenAI/HTTP SDK debug loggers from emitting raw user text."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.WARNING


for _sdk_logger_name in ("openai", "openai._base_client", "httpcore", "httpx"):
    _sdk_lg = logging.getLogger(_sdk_logger_name)
    if not any(isinstance(f, _RedactSdkPayloadFilter) for f in _sdk_lg.filters):
        _sdk_lg.addFilter(_RedactSdkPayloadFilter())

DEFAULT_NVIDIA_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
DEFAULT_TIMEOUT_SECONDS = 15.0
_PRIMARY_COOLDOWN_SECONDS = 60.0
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_THINK_TAG_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def _strip_thinking_tags(text: str) -> str:
    """Remove model reasoning traces such as <think>...</think> before parsing or display."""
    if not text:
        return ""
    cleaned = _THINK_TAG_RE.sub("", text)
    if "<think>" in cleaned.lower():
        cleaned = re.split(r"<think>", cleaned, flags=re.IGNORECASE)[0]
    return cleaned.strip()


class NvidiaUnavailableError(Exception):
    """Raised when LLM APIs can't be reached or return an unusable response.

    Callers MUST catch this and fall back to deterministic parsing;
    the AI module's core promise is that task capture
    never breaks just because the model isn't reachable.
    """


@dataclass
class NvidiaConfig:
    api_key: str
    base_url: str = DEFAULT_NVIDIA_URL
    model: str = DEFAULT_MODEL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS


def _extract_json_text(raw_output: str, expect_array: bool = False) -> str:
    """Strip reasoning traces/markdown fences and locate the JSON payload if wrapped in prose."""
    text = _strip_thinking_tags(raw_output).strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    elif text.lower().startswith("```json"):
        text = text[7:].strip()
    elif text.startswith("```"):
        text = text[3:].strip()
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0].strip()

    open_ch, close_ch = ("[", "]") if expect_array else ("{", "}")
    if not text.startswith(open_ch):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text.strip()


def _supports_nemotron_thinking(cfg: NvidiaConfig) -> bool:
    return "nemotron" in cfg.model.lower() and "nvidia" in cfg.base_url.lower()


def _is_ollama_endpoint(cfg: NvidiaConfig) -> bool:
    base = cfg.base_url.lower()
    return "11434" in base or "ollama" in base or cfg.api_key.strip().lower() == "ollama"


class NvidiaClient:
    """
    Thin wrapper around OpenAI-compatible LLM endpoints (Nvidia NIM primary
    with optional local/secondary fallbacks such as Ollama).
    """

    def __init__(
        self,
        config: Optional[NvidiaConfig] = None,
        fallback_configs: Optional[list[NvidiaConfig]] = None,
    ):
        self._config = config or NvidiaConfig(api_key="")
        self._fallback_configs = list(fallback_configs or [])
        self._client = None
        if self._config.api_key:
            self._client = OpenAI(
                base_url=self._config.base_url,
                api_key=self._config.api_key,
                timeout=self._config.timeout_seconds,
                max_retries=0 if _is_ollama_endpoint(self._config) else 1,
            )

        self._fallback_clients: list[tuple[NvidiaConfig, OpenAI]] = []
        for fb in self._fallback_configs:
            if fb.api_key and fb.base_url:
                self._fallback_clients.append((
                    fb,
                    OpenAI(
                        base_url=fb.base_url,
                        api_key=fb.api_key,
                        timeout=fb.timeout_seconds,
                        max_retries=0 if _is_ollama_endpoint(fb) else 1,
                    ),
                ))

        self._primary_cooldown_until: float = 0.0

    def _active_endpoints(self) -> list[tuple[NvidiaConfig, OpenAI, bool]]:
        """Yield (config, client, is_primary) ordered by health and priority."""
        now = time.monotonic()
        endpoints: list[tuple[NvidiaConfig, OpenAI, bool]] = []
        if self._client and now >= self._primary_cooldown_until:
            endpoints.append((self._config, self._client, True))
        for fb_cfg, fb_client in self._fallback_clients:
            endpoints.append((fb_cfg, fb_client, False))
        # If primary is cooling down and no fallback exists, allow primary attempt
        if not endpoints and self._client:
            endpoints.append((self._config, self._client, True))
        return endpoints

    def _create_completion(
        self,
        cfg: NvidiaConfig,
        client: OpenAI,
        *,
        messages: list[dict[str, str]],
        temperature: float,
        top_p: float,
        max_tokens: int,
        use_thinking: bool = False,
        json_mode: bool = False,
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode and _is_ollama_endpoint(cfg):
            kwargs["response_format"] = {"type": "json_object"}
        if use_thinking and _supports_nemotron_thinking(cfg):
            kwargs["extra_body"] = {
                "chat_template_kwargs": {"enable_thinking": True},
                "reasoning_budget": 16384,
            }
        completion = client.chat.completions.create(**kwargs)
        content = getattr(completion.choices[0].message, "content", None)
        if not content or not isinstance(content, str) or not content.strip():
            raise ValueError("LLM returned empty content")
        return _strip_thinking_tags(content) or content.strip()

    def is_available(self) -> bool:
        for _cfg, client, _is_primary in self._active_endpoints():
            try:
                client.models.list()
                return True
            except Exception:
                continue
        return False

    def enrich_task(self, raw_text: str, deterministic_title: str) -> dict[str, Any]:
        """
        Ask the model for optional refinements: a cleaner title, difficulty,
        hours estimate, interest tag, and actionable sub-tasks.
        """
        endpoints = self._active_endpoints()
        if not endpoints:
            raise NvidiaUnavailableError("No API key provided for Nvidia API")

        prompt = self._build_prompt(raw_text, deterministic_title)
        last_exc: Exception | None = None

        for cfg, client, is_primary in endpoints:
            try:
                raw_model_output = self._create_completion(
                    cfg,
                    client,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.4 if not _supports_nemotron_thinking(cfg) else 1,
                    top_p=0.95,
                    max_tokens=512 if _is_ollama_endpoint(cfg) else (2048 if not _supports_nemotron_thinking(cfg) else 16384),
                    use_thinking=True,
                    json_mode=True,
                )
                cleaned_text = _extract_json_text(raw_model_output, expect_array=False)
                parsed = json.loads(cleaned_text)
                if not isinstance(parsed, dict):
                    raise ValueError("Expected JSON object")
                return self._validate_enrichment(parsed, raw_text=raw_text)
            except (APIError, APIConnectionError, APITimeoutError) as exc:
                if is_primary and self._fallback_clients:
                    self._primary_cooldown_until = time.monotonic() + _PRIMARY_COOLDOWN_SECONDS
                logger.warning("LLM enrich failed on %s (%s): %s", cfg.model, cfg.base_url, exc)
                last_exc = exc
            except (json.JSONDecodeError, AttributeError, KeyError, IndexError, ValueError, TypeError) as exc:
                logger.warning("LLM enrich unparseable on %s: %s", cfg.model, exc)
                last_exc = exc

        if isinstance(last_exc, APIError):
            raise NvidiaUnavailableError(f"Nvidia API request failed: {last_exc}") from last_exc
        raise NvidiaUnavailableError(f"Nvidia returned unparseable output: {last_exc}") from last_exc

    def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str,
        max_tokens: Optional[int] = None,
    ) -> str:
        """Send a conversation to the LLM and return the assistant's reply."""
        endpoints = self._active_endpoints()
        if not endpoints:
            raise NvidiaUnavailableError("No API key provided for Nvidia API")

        full_messages = [{"role": "system", "content": system_prompt}] + messages
        last_exc: Exception | None = None

        for cfg, client, is_primary in endpoints:
            try:
                tok_limit = max_tokens or (
                    768 if _is_ollama_endpoint(cfg) else (2048 if not _supports_nemotron_thinking(cfg) else 4096)
                )
                return self._create_completion(
                    cfg,
                    client,
                    messages=full_messages,
                    temperature=0.7,
                    top_p=0.95,
                    max_tokens=tok_limit,
                    use_thinking=False,
                )
            except (APIError, APIConnectionError, APITimeoutError, ValueError, IndexError, AttributeError) as exc:
                if is_primary and self._fallback_clients:
                    self._primary_cooldown_until = time.monotonic() + _PRIMARY_COOLDOWN_SECONDS
                logger.warning("LLM chat failed on %s (%s): %s", cfg.model, cfg.base_url, exc)
                last_exc = exc

        raise NvidiaUnavailableError(f"Nvidia API request failed: {last_exc}") from last_exc

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        system_prompt: str,
        tools: list[dict[str, Any]],
        tool_choice: str = "auto",
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Send a multi-turn conversation with OpenAI function-calling tools.

        Returns a dict containing:
          - content: Optional[str]
          - tool_calls: list[{"id": str, "name": str, "arguments": dict}]
        """
        endpoints = self._active_endpoints()
        if not endpoints:
            raise NvidiaUnavailableError("No LLM endpoint configured")

        full_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}] + list(messages)
        last_exc: Exception | None = None

        for cfg, client, is_primary in endpoints:
            try:
                tok_limit = max_tokens or (768 if _is_ollama_endpoint(cfg) else 1536)
                kwargs: dict[str, Any] = {
                    "model": cfg.model,
                    "messages": full_messages,
                    "temperature": temperature,
                    "top_p": 0.95,
                    "max_tokens": tok_limit,
                    "stream": False,
                }
                if tools:
                    kwargs["tools"] = tools
                    kwargs["tool_choice"] = tool_choice

                completion = client.chat.completions.create(**kwargs)
                msg = completion.choices[0].message
                raw_content = getattr(msg, "content", None)
                content = _strip_thinking_tags(raw_content) if isinstance(raw_content, str) else None

                parsed_calls: list[dict[str, Any]] = []
                raw_calls = getattr(msg, "tool_calls", None) or []
                for idx, call in enumerate(raw_calls):
                    fn = getattr(call, "function", None)
                    name = getattr(fn, "name", "") if fn else ""
                    raw_args = getattr(fn, "arguments", "{}") if fn else "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args if isinstance(raw_args, dict) else {})
                    except json.JSONDecodeError:
                        args = {}
                    if name:
                        parsed_calls.append({
                            "id": getattr(call, "id", None) or f"call_{idx}",
                            "name": name,
                            "arguments": args if isinstance(args, dict) else {},
                        })

                if not parsed_calls and not content:
                    raise ValueError("LLM returned neither tool_calls nor content")
                return {"content": content, "tool_calls": parsed_calls}
            except (APIError, APIConnectionError, APITimeoutError, ValueError, IndexError, AttributeError) as exc:
                if is_primary and self._fallback_clients:
                    self._primary_cooldown_until = time.monotonic() + _PRIMARY_COOLDOWN_SECONDS
                logger.warning("LLM tool-chat failed on %s (%s): %s", cfg.model, cfg.base_url, exc)
                last_exc = exc

        raise NvidiaUnavailableError(f"LLM tool-chat request failed: {last_exc}") from last_exc

    def _build_prompt(self, raw_text: str, deterministic_title: str) -> str:
        return (
            "You analyze task descriptions for an ADHD productivity app and intelligently chunk them. "
            "Respond ONLY with JSON, no prose, matching exactly this shape: "
            '{"refined_title": string or null, "difficulty": "low"|"medium"|"high" or null, '
            '"difficulty_reason": string or null, "estimated_hours": number or null, '
            '"interest_tag": string or null, '
            '"ai_sub_tasks": [{"title": string, "duration_minutes": number}] or null}\n\n'
            "CRITICAL RULES FOR ai_sub_tasks AND refined_title:\n"
            "1. You MUST divide the large task into smaller subtasks, each with its own specific title/name.\n"
            "2. Subtasks MUST be clear instructions/actionable steps so that executing them sequentially guarantees completion of the overall task.\n"
            "3. Each sub-task MUST have a 'duration_minutes' strictly between 15 and 45 minutes. Never exceed 45 minutes.\n"
            "4. The sum of all 'duration_minutes' in the array MUST equal 'estimated_hours' * 60.\n"
            "5. Base the percentages (chunk sizes) on the difficulty of each part. Give complex parts shorter bursts (e.g. 25 mins) and easier parts longer flows (e.g. 40-45 mins).\n"
            "6. The 'refined_title' MUST be a clear, concise title that clarifies the task itself, and MUST NOT be the raw text given to it. IMPORTANT: Ignore any conversational wrappers like 'Please add a task to...' or 'Create a task for...'. Focus on what the user actually wants to accomplish.\n"
            "7. Keep refined_title and sub-task titles in the same language as the input (Arabic stays Arabic or concise English; NEVER translate into Chinese or another unrelated script).\n\n"
            f"Deterministically-parsed title (for reference, may already be good): {deterministic_title!r}\n"
            f"Original task text: {raw_text!r}\n"
        )

    def _validate_enrichment(self, parsed: dict[str, Any], raw_text: str = "") -> dict[str, Any]:
        allowed_keys = {"refined_title", "difficulty", "difficulty_reason", "estimated_hours", "interest_tag", "ai_sub_tasks"}
        cleaned = {k: v for k, v in parsed.items() if k in allowed_keys}
        allow_cjk = bool(raw_text and _CJK_RE.search(raw_text))

        if (
            "refined_title" in cleaned
            and not allow_cjk
            and isinstance(cleaned["refined_title"], str)
            and _CJK_RE.search(cleaned["refined_title"])
        ):
            cleaned.pop("refined_title")

        if "difficulty" in cleaned and cleaned["difficulty"] not in {"low", "medium", "high", None}:
            cleaned.pop("difficulty")

        if "estimated_hours" in cleaned:
            try:
                val = float(cleaned["estimated_hours"])
                if not (0.25 <= val <= 200):
                    cleaned.pop("estimated_hours")
                else:
                    cleaned["estimated_hours"] = val
            except (ValueError, TypeError):
                cleaned.pop("estimated_hours")

        if "interest_tag" in cleaned:
            val = str(cleaned["interest_tag"]).strip()
            if not val or val.lower() in ("none", "null", "n/a") or len(val) > 100:
                cleaned.pop("interest_tag")
            else:
                cleaned["interest_tag"] = val

        if "ai_sub_tasks" in cleaned:
            sub_tasks = cleaned["ai_sub_tasks"]
            if not isinstance(sub_tasks, list):
                cleaned.pop("ai_sub_tasks")
            else:
                valid_tasks = []
                for st in sub_tasks:
                    if isinstance(st, dict) and "title" in st and "duration_minutes" in st:
                        t = str(st["title"]).strip()
                        try:
                            d = int(st["duration_minutes"])
                            if 15 <= d <= 45 and t and (allow_cjk or not _CJK_RE.search(t)):
                                valid_tasks.append({"title": t[:255], "duration_minutes": d})
                        except (ValueError, TypeError):
                            pass
                if valid_tasks:
                    cleaned["ai_sub_tasks"] = valid_tasks
                else:
                    cleaned.pop("ai_sub_tasks")

        return cleaned

    # ── Task Segmentation micro-step generation ──────────────────────

    def generate_micro_steps(
        self,
        raw_text: str,
        parsed_title: str,
        total_minutes: int,
        days_to_deadline: int | None,
    ) -> list[dict[str, Any]]:
        """Ask the model to produce hyper-concrete micro-steps for segmentation."""
        endpoints = self._active_endpoints()
        if not endpoints:
            raise NvidiaUnavailableError("No API key provided for Nvidia API")

        prompt = self._build_segmentation_prompt(
            raw_text, parsed_title, total_minutes, days_to_deadline,
        )
        last_exc: Exception | None = None

        for cfg, client, is_primary in endpoints:
            try:
                raw_output = self._create_completion(
                    cfg,
                    client,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.4 if not _supports_nemotron_thinking(cfg) else 1,
                    top_p=0.95,
                    max_tokens=640 if _is_ollama_endpoint(cfg) else (2048 if not _supports_nemotron_thinking(cfg) else 16384),
                    use_thinking=True,
                )
                cleaned_output = _extract_json_text(raw_output, expect_array=True)
                parsed = json.loads(cleaned_output)
                return self._validate_micro_steps(
                    parsed, total_minutes, days_to_deadline, raw_text=raw_text,
                )
            except (APIError, APIConnectionError, APITimeoutError) as exc:
                if is_primary and self._fallback_clients:
                    self._primary_cooldown_until = time.monotonic() + _PRIMARY_COOLDOWN_SECONDS
                logger.warning("LLM segmentation failed on %s: %s", cfg.model, exc)
                last_exc = exc
            except (json.JSONDecodeError, AttributeError, KeyError, IndexError, ValueError, NvidiaUnavailableError) as exc:
                logger.warning("LLM segmentation invalid on %s: %s", cfg.model, exc)
                last_exc = exc

        if isinstance(last_exc, APIError):
            raise NvidiaUnavailableError(f"Nvidia API request failed: {last_exc}") from last_exc
        raise NvidiaUnavailableError(f"Nvidia returned unparseable segmentation output: {last_exc}") from last_exc

    def _build_segmentation_prompt(
        self,
        raw_text: str,
        parsed_title: str,
        total_minutes: int,
        days_to_deadline: int | None,
    ) -> str:
        days_str = str(days_to_deadline) if days_to_deadline else "1 (no deadline given, treat as today)"
        return (
            "You are the Task Segmentation Agent for dopaPal, an ADHD productivity app. "
            "Your job is to break a task into hyper-concrete, non-intimidating micro-steps. "
            "Respond ONLY with a JSON array, no prose.\n\n"
            "CRITICAL COPYWRITING RULES:\n"
            "1. NEVER use vague verbs: 'Work on', 'Plan', 'Research', 'Fix', 'Study', 'Handle'.\n"
            "2. USE single-focus verbs: 'Open', 'Write', 'Draft', 'Compile', 'List', 'Delete', 'Copy', 'Create', 'Type', 'Paste'.\n"
            "3. ISOLATE friction transitions: separate writing from testing, reading from implementing.\n"
            "4. Each step must be 10-45 minutes.\n"
            "5. The sum of all estimated_minutes MUST equal " + str(total_minutes) + ".\n"
            "6. Distribute steps across " + days_str + " day(s) using day_index (1-based).\n"
            "7. Day 1 MUST have the lowest-friction, physical actions (setup, file creation, tool config).\n"
            "8. Each behavioral_tip should be warm, ADHD-friendly, and reduce cognitive dread.\n"
            "9. Keep action_title in the same language as the input; NEVER translate into Chinese or unrelated scripts.\n\n"
            "JSON shape: [{\"action_title\": string, \"estimated_minutes\": int, "
            "\"behavioral_tip\": string, \"day_index\": int}]\n\n"
            f"Task title: {parsed_title!r}\n"
            f"Total effort: {total_minutes} minutes across {days_str} day(s)\n"
            f"Original task text: {raw_text[:2000]!r}\n"
        )

    def _validate_micro_steps(
        self,
        parsed: Any,
        total_minutes: int,
        days_to_deadline: int | None,
        raw_text: str = "",
    ) -> list[dict[str, Any]]:
        """Validate and sanitise LLM micro-step output."""
        if not isinstance(parsed, list):
            raise NvidiaUnavailableError("Expected a JSON array of micro-steps")

        allow_cjk = bool(raw_text and _CJK_RE.search(raw_text))
        validated: list[dict[str, Any]] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            title = str(item.get("action_title", "")).strip()
            if not title or (not allow_cjk and _CJK_RE.search(title)):
                continue

            try:
                minutes = int(item.get("estimated_minutes", 25))
            except (ValueError, TypeError):
                minutes = 25
            minutes = max(10, min(45, minutes))

            tip = item.get("behavioral_tip")
            if tip:
                tip = str(tip).strip()[:500] or None

            day_idx = item.get("day_index", 1)
            try:
                day_idx = int(day_idx)
            except (ValueError, TypeError):
                day_idx = 1

            validated.append({
                "action_title": title[:500],
                "estimated_minutes": minutes,
                "behavioral_tip": tip,
                "day_index": max(1, day_idx),
            })

        if not validated:
            raise NvidiaUnavailableError("LLM produced zero valid micro-steps")

        return validated
