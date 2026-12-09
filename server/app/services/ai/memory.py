"""Continuous Memory Engine and chat history persistence."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.memory import ChatHistoryMessage, UserMemory
from app.models.user import User


@dataclass
class MemoryUpdate:
    category: str
    fact_key: str
    fact_value: str
    confidence: float


_WAKE_TIME_RE = re.compile(
    r"(?:wake\s*(?:up)?(?:\s*around|\s*at)?|get\s+up\s+at|أصحى|أستيقظ(?:\s+الساعة)?)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|صباحاً|صباحا|مساءً|مساء)?",
    re.IGNORECASE,
)

_INTEREST_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("ai_ml", re.compile(r"\b(ai|machine learning|deep learning|llm|artificial intelligence|ذكاء اصطناعي)\b", re.I), "AI & Machine Learning"),
    ("cybersecurity", re.compile(r"\b(cyber\s*security|infosec|pentest|ctf|أمن سيبراني)\b", re.I), "Cybersecurity"),
    ("programming", re.compile(r"\b(python|react|fastapi|coding|programming|software|برمجة)\b", re.I), "Software Engineering"),
    ("language_learning", re.compile(r"\b(arabic|spanish|japanese|language learning|vocabulary|تعلم لغة)\b", re.I), "Language Learning"),
    ("design", re.compile(r"\b(ui/ux|figma|design|product design|تصميم)\b", re.I), "Design & UX"),
]


def save_chat_turn(
    db: Session,
    user_id: int,
    role: str,
    content: str,
    mode: str = "agent",
    tools_used: Optional[list[str]] = None,
) -> ChatHistoryMessage:
    """Persist a single chat turn for a user."""
    entry = ChatHistoryMessage(
        user_id=user_id,
        role=role,
        content=content,
        mode=mode,
        tools_used_json=tools_used or None,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def load_chat_history(db: Session, user_id: int, limit: int = 30) -> list[ChatHistoryMessage]:
    """Load recent chat history in chronological order."""
    rows = (
        db.query(ChatHistoryMessage)
        .filter(ChatHistoryMessage.user_id == user_id)
        .order_by(ChatHistoryMessage.created_at.desc(), ChatHistoryMessage.id.desc())
        .limit(max(1, limit))
        .all()
    )
    rows.reverse()
    return rows


def clear_chat_history(db: Session, user_id: int) -> int:
    """Delete all stored chat history messages for a user and return deleted count."""
    count = (
        db.query(ChatHistoryMessage)
        .filter(ChatHistoryMessage.user_id == user_id)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(count or 0)


class MemoryEngine:
    """Extracts and reconciles dynamic user identity, schedule, and preference signals."""

    @staticmethod
    def _upsert_memory(
        db: Session,
        user_id: int,
        category: str,
        fact_key: str,
        fact_value: str,
        confidence: float,
        source_excerpt: str,
    ) -> MemoryUpdate:
        existing = (
            db.query(UserMemory)
            .filter(
                UserMemory.user_id == user_id,
                UserMemory.category == category,
                UserMemory.fact_key == fact_key,
            )
            .first()
        )
        if existing:
            existing.fact_value = fact_value[:500]
            existing.confidence = confidence
            existing.source_excerpt = source_excerpt[:300]
            existing.updated_at = datetime.datetime.utcnow()
        else:
            db.add(
                UserMemory(
                    user_id=user_id,
                    category=category,
                    fact_key=fact_key,
                    fact_value=fact_value[:500],
                    confidence=confidence,
                    source_excerpt=source_excerpt[:300],
                )
            )
        return MemoryUpdate(
            category=category,
            fact_key=fact_key,
            fact_value=fact_value,
            confidence=confidence,
        )

    def extract_and_persist(self, db: Session, user: User, message: str) -> list[dict[str, Any]]:
        """Inspect a user message for schedule/preference/interest updates and persist them."""
        text = (message or "").strip()
        if not text:
            return []

        updates: list[MemoryUpdate] = []
        lowered = text.lower()

        # 1. Chronotype / peak-hours detection
        if any(p in lowered for p in ("night owl", "better at night", "work at night", "late night focus", "بالليل", "ليلاً", "مساءً")):
            updates.append(
                self._upsert_memory(db, user.id, "preference", "chronotype", "Evening / Night peak focus", 0.88, text)
            )
        elif any(p in lowered for p in ("early bird", "better in the morning", "morning person", "الصباح", "الصبح")):
            updates.append(
                self._upsert_memory(db, user.id, "preference", "chronotype", "Morning peak focus", 0.88, text)
            )

        # 2. Wake-time update (also updates User.wake_time_pref cleanly)
        wake_match = _WAKE_TIME_RE.search(text)
        if wake_match:
            hour = int(wake_match.group(1))
            minute = int(wake_match.group(2) or 0)
            meridiem = (wake_match.group(3) or "").lower()
            if meridiem in {"pm", "مساءً", "مساء"} and hour < 12:
                hour += 12
            elif meridiem in {"am", "صباحاً", "صباحا"} and hour == 12:
                hour = 0
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                user.wake_time_pref = datetime.time(hour, minute)
                formatted_time = f"{hour:02d}:{minute:02d}"
                updates.append(
                    self._upsert_memory(db, user.id, "schedule", "wake_time_pref", formatted_time, 0.92, text)
                )

        # 3. Language preference
        if any(p in lowered for p in ("speak in arabic", "reply in arabic", "talk in arabic", "بالعربي", "العربية")):
            user.language = "ar"
            updates.append(
                self._upsert_memory(db, user.id, "preference", "language", "ar", 0.9, text)
            )
        elif any(p in lowered for p in ("speak in english", "reply in english", "talk in english", "بالإنجليزية")):
            user.language = "en"
            updates.append(
                self._upsert_memory(db, user.id, "preference", "language", "en", 0.9, text)
            )

        # 4. Interest shifts
        if any(p in lowered for p in ("into ", "studying ", "interested in", "working on", "hyperfixat", "مهتم", "أدرس", "بتعلم")):
            for key, pattern, label in _INTEREST_RULES:
                if pattern.search(text):
                    updates.append(
                        self._upsert_memory(db, user.id, "interest", f"topic_{key}", label, 0.84, text)
                    )

        # 5. Burnout / overwhelm friction note
        if any(p in lowered for p in ("overwhelmed", "burned out", "burnt out", "too much work", "exhausted", "مضغوط", "مرهق", "تعبان")):
            updates.append(
                self._upsert_memory(db, user.id, "state_pattern", "recent_overwhelm", "User reported high friction / fatigue", 0.85, text)
            )

        if updates:
            db.commit()

        return [
            {
                "category": u.category,
                "fact_key": u.fact_key,
                "fact_value": u.fact_value,
                "confidence": u.confidence,
            }
            for u in updates
        ]

    @staticmethod
    def list_memories(db: Session, user_id: int, limit: int = 12) -> list[UserMemory]:
        return (
            db.query(UserMemory)
            .filter(UserMemory.user_id == user_id)
            .order_by(UserMemory.updated_at.desc(), UserMemory.id.desc())
            .limit(max(1, limit))
            .all()
        )

    @staticmethod
    def format_for_prompt(db: Session, user_id: int, limit: int = 8) -> str:
        memories = MemoryEngine.list_memories(db, user_id, limit=limit)
        if not memories:
            return "No saved long-term preferences yet."
        return "\n".join(f"- [{m.category}] {m.fact_key}: {m.fact_value}" for m in memories)
