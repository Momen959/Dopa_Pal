"""Automated AI evaluation & regression benchmark suite (Momen Track B)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime

from app.services.ai.ambient_extractor import AmbientExtractor
from app.services.ai.rag import AskRAG
from app.services.ai.schemas import SourceType
from app.services.ai.service import AIService, IngestOptions


@dataclass(frozen=True)
class EvalCase:
    name: str
    passed: bool
    latency_ms: float
    detail: str


def run_benchmark() -> dict:
    """Execute deterministic bilingual ingestion, RAG retrieval, and ambient extraction evals."""
    now = datetime(2026, 12, 9, 10, 0)
    ai = AIService(IngestOptions(use_llm=False))
    rag = AskRAG()
    extractor = AmbientExtractor(ai_service=ai)

    cases: list[EvalCase] = []

    # 1. Ingestion golden cases (English & Arabic)
    ingest_golden = [
        ("en_explicit", "Submit Distributed Systems Lab report by Friday, about 4 hours", "writing", 4.0),
        ("en_urgent_bug", "Fix cybersecurity lab authentication timeout by tonight, 30 minutes", "cybersecurity", 0.5),
        ("ar_task", "مراجعة الأمن السيبراني غداً لمدة ساعتين", None, 2.0),
    ]
    for name, raw, exp_tag, exp_hours in ingest_golden:
        t0 = time.perf_counter()
        res = ai.ingest(raw, SourceType.ASSISTANT, now=now)
        dt = round((time.perf_counter() - t0) * 1000, 2)
        ok = bool(res.title) and abs(res.estimated_hours - exp_hours) <= 0.6 and (exp_tag is None or res.interest_tag == exp_tag)
        cases.append(EvalCase(name, ok, dt, f"title={res.title!r}, hrs={res.estimated_hours}, tag={res.interest_tag}"))

    # 2. RAG golden cases (EN & AR)
    rag_golden = [
        ("rag_pinch_en", "Why do ADHD brains ignore boring urgent tasks and need PINCH?", "pinch-nervous-system"),
        ("rag_overwhelm_ar", "كيف أبدأ عندما أشعر بشلل المهام والتسويف؟", "activation-micro-steps"),
        ("rag_burnout_en", "What should happen on low energy burnout shield days?", "burnout-shield"),
    ]
    for name, query, expected_doc in rag_golden:
        t0 = time.perf_counter()
        hits = rag.retrieve(query, top_k=3)
        dt = round((time.perf_counter() - t0) * 1000, 2)
        hit_ids = [h["id"] for h in hits]
        cases.append(EvalCase(name, expected_doc in hit_ids, dt, f"top_hits={hit_ids}"))

    # 3. Ambient extractor precision cases (obligation vs newsletter noise)
    t0 = time.perf_counter()
    email_task = extractor.extract(
        "Hi Momen,\nPlease submit the final AI Summit proposal draft by tomorrow 5pm.\nBest regards,\nDr. Ahmed\nUnsubscribe",
        source_type="gmail",
        subject="AI Summit Proposal Action Item",
        now=now,
    )
    dt1 = round((time.perf_counter() - t0) * 1000, 2)
    cases.append(EvalCase("ambient_actionable", email_task.is_actionable and "Best regards" not in email_task.cleaned_text, dt1, email_task.title))

    t0 = time.perf_counter()
    newsletter = extractor.extract(
        "Weekly Digest from TechNews. No action required. Manage preferences or Unsubscribe here.",
        source_type="gmail",
        subject="Weekly Digest",
        now=now,
    )
    dt2 = round((time.perf_counter() - t0) * 1000, 2)
    cases.append(EvalCase("ambient_noise_reject", not newsletter.is_actionable, dt2, newsletter.reason))

    passed_count = sum(1 for c in cases if c.passed)
    return {
        "total": len(cases),
        "passed": passed_count,
        "pass_rate": round(passed_count / max(1, len(cases)), 3),
        "cases": [c.__dict__ for c in cases],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(run_benchmark(), indent=2, ensure_ascii=False))
