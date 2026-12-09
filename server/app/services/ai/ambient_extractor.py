"""Ambient NLP Candidate Extractor for passive Gmail, Jira, Notion, and LMS feeds."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Optional

from app.services.ai.ingestion import IngestionPipeline
from app.services.ai.schemas import SourceType
from app.services.ai.service import AIService, IngestOptions

_SIGNOFF_RE = re.compile(
    r"^\s*(?:--|___|best(?:\s+regards)?|regards|thanks|sincerely|cheers|sent from my|تحياتي|مع تحياتي|شكراً)\b.*$",
    re.IGNORECASE,
)
_QUOTED_HEADER_RE = re.compile(r"^\s*(?:on .+wrote:|from:|sent:|subject:|>)", re.IGNORECASE)
_FOOTER_NOISE_RE = re.compile(
    r"(unsubscribe|manage preferences|view in jira|no action required|weekly digest|automated notification|do not reply)",
    re.IGNORECASE,
)
_ACTION_SIGNAL_RE = re.compile(
    r"\b(submit|complete|finish|review|prepare|fix|send|email|reply|upload|update|schedule|meet|due|deadline|by|assigned|implement|deliver|test|تسليم|إرسال|مراجعة|تعديل|موعد|مطلوب|واجب)\b",
    re.IGNORECASE,
)


@dataclass
class AmbientCandidateDraft:
    is_actionable: bool
    title: str
    cleaned_text: str
    source_type: str
    deadline: Optional[str]
    estimated_hours: float
    interest_tag: Optional[str]
    confidence: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def strip_boilerplate(raw_text: str) -> str:
    """Remove email signatures, reply quotes, and notification footers."""
    kept: list[str] = []
    for line in (raw_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _QUOTED_HEADER_RE.match(stripped) or _SIGNOFF_RE.match(stripped):
            break
        if _FOOTER_NOISE_RE.search(stripped):
            continue
        kept.append(stripped)
    return " ".join(kept).strip()


class AmbientExtractor:
    """Converts noisy passive notifications into clean actionable task candidate drafts."""

    def __init__(self, ai_service: Optional[AIService] = None):
        self._ai = ai_service or AIService(IngestOptions(use_llm=False))

    def extract(
        self,
        raw_text: str,
        source_type: str = "highlight",
        subject: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> AmbientCandidateDraft:
        combined = f"{subject.strip()}. {raw_text}" if subject and subject.strip() else (raw_text or "")
        cleaned = strip_boilerplate(combined)

        if not cleaned or _FOOTER_NOISE_RE.search(combined) and not _ACTION_SIGNAL_RE.search(cleaned):
            return AmbientCandidateDraft(
                is_actionable=False,
                title="",
                cleaned_text=cleaned,
                source_type=source_type,
                deadline=None,
                estimated_hours=0.0,
                interest_tag=None,
                confidence=0.1,
                reason="Detected newsletter/digest or boilerplate with no actionable obligation.",
            )

        action_hits = len(_ACTION_SIGNAL_RE.findall(cleaned))
        valid_source = source_type if source_type in {s.value for s in SourceType} else SourceType.HIGHLIGHT.value
        pipeline = IngestionPipeline(
            reference_time=now,
            llm_client=getattr(self._ai, "_llm_client", None),
            use_llm=bool(getattr(getattr(self._ai, "_options", None), "use_llm", False)),
        )
        parsed = pipeline.parse(cleaned, valid_source)
        base_conf = float(getattr(parsed, "confidence", 0.5))

        confidence = min(0.95, round(base_conf + (0.25 if action_hits > 0 else 0.0), 3))
        is_actionable = bool(parsed.title and (action_hits > 0 or base_conf >= 0.45))

        return AmbientCandidateDraft(
            is_actionable=is_actionable,
            title=parsed.title,
            cleaned_text=cleaned,
            source_type=valid_source,
            deadline=parsed.deadline.isoformat() if parsed.deadline else None,
            estimated_hours=parsed.estimated_hours,
            interest_tag=parsed.interest_tag,
            confidence=confidence,
            reason="Actionable obligation extracted." if is_actionable else "Weak action signal; hold as low-priority observation.",
        )
