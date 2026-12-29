"""Unified Shared Conversation Engine Over One Profile at Three Depths
(SRS v1.4 FR-ONB-01..18, FR-LOC-01..11, FR-SET-09, AC-ACC-07..11, AC-PAR-09).

Architecture (`FR-ONB-11`):
- ONE engine (`QuestionRegistry` + `ConversationEngine`), THREE depths (`onboarding`, `checkup`, `closeout`),
  ONE profile (`profile_fields`, `FR-ONB-07`).
- Registering a question via `register_question()` makes it available to every configured depth automatically.
- Works 100% deterministically with NO LLM required (`FR-ONB-08`) so account creation & onboarding are never blocked.
- Supports BOTH server persistence (`storage_mode='server'`) and 100% stateless RAM execution for local mode
  (`storage_mode='device'`, `FR-ACC-06`, `FR-ACC-07`), writing ZERO rows to PostgreSQL in local mode.
"""

from __future__ import annotations

import copy
import datetime
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.models.day import DayRecord, ProfileField
from app.models.onboarding import OnboardingAnswer, OnboardingSession
from app.models.user import User
from app.services import locale_service

PROVISIONAL_DAYS = 7
MAX_ONBOARDING_QUESTIONS = 6
FIRST_TASK_OFFER_AFTER_ANSWERS = 3

ALLOWED_PROFILE_SOURCES = ("onboarding", "checkup", "observed", "edit")

# FR-ONB-09: never infer or store a medical condition, diagnosis, or unstated personality trait
FORBIDDEN_PROFILE_FACETS = frozenset({
    "diagnosis",
    "condition",
    "disorder",
    "adhd_subtype",
    "adhd_severity",
    "clinical_score",
    "medical_history",
    "personality_trait",
    "inferred_trait",
    "iq",
    "mental_health_diagnosis",
})


class ConversationEngineError(Exception):
    """Base error for shared conversation engine."""


class ConversationValidationError(ConversationEngineError):
    """Raised on invalid depth, unknown question, or forbidden profile facet."""


class ConversationNotFoundError(ConversationEngineError):
    """Raised when an onboarding/conversation session does not exist for this account."""


def _utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


@dataclass(frozen=True)
class ChoiceOption:
    choice_id: str
    label_en: str = ""
    label_ar: str = ""
    value: Any = None
    keywords: tuple[str, ...] = ()
    label_key: Optional[str] = None

    def resolve_label(self, lang: str) -> str:
        """Resolve choice label uniformly across all 11 languages via `locale_service` (zero Arabic special-casing)."""
        if self.label_key:
            return locale_service.translate_server(lang, self.label_key)
        code = locale_service.normalize_locale_code(lang) or "en"
        inline_map = {"en": self.label_en, "ar": self.label_ar}
        return inline_map.get(code) or self.label_en


@dataclass(frozen=True)
class QuestionDef:
    question_id: str
    facet: str
    depths: tuple[str, ...]
    prompt_en: str = ""
    prompt_ar: str = ""
    choices: tuple[ChoiceOption, ...] = ()
    # Uniform 11-language dictionary keys (resolved via `locale_service.translate_server`)
    prompt_key: Optional[str] = None
    dynamic_prompt_key: Optional[Callable[[dict[str, Any]], str]] = None
    # Optional fallback callables for ad-hoc dynamically registered custom questions
    dynamic_prompt_en: Optional[Callable[[dict[str, Any]], str]] = None
    dynamic_prompt_ar: Optional[Callable[[dict[str, Any]], str]] = None
    is_language_picker: bool = False

    def resolve_prompt(self, lang: str, answers_so_far: dict[str, Any]) -> str:
        """Resolve question prompt uniformly across all 11 languages via ONE lookup path."""
        key = self.dynamic_prompt_key(answers_so_far) if self.dynamic_prompt_key else self.prompt_key
        if key:
            return locale_service.translate_server(lang, key)
        code = locale_service.normalize_locale_code(lang) or "en"
        inline_map = {
            "en": self.dynamic_prompt_en(answers_so_far) if self.dynamic_prompt_en else self.prompt_en,
            "ar": self.dynamic_prompt_ar(answers_so_far) if self.dynamic_prompt_ar else self.prompt_ar,
        }
        val = inline_map.get(code)
        if val:
            return val
        if code != "en":
            locale_service.log_missing_translation_key(code, f"question.{self.question_id}", surface="conversation_engine")
        return inline_map["en"]


# ── Shared Question Bank across all three depths (FR-ONB-02, FR-ONB-11, FR-LOC-01..11) ──
# Every built-in prompt and choice label lives in `server_translations.SERVER_DICTIONARIES` across
# all 11 languages (zero Arabic special-casing; one lookup path for all 11).

_DEFAULT_QUESTIONS: list[QuestionDef] = [
    QuestionDef(
        question_id="language",
        facet="language",
        depths=("onboarding",),
        prompt_key="onboarding.language_question",
        is_language_picker=True,
    ),
    QuestionDef(
        question_id="assistant_tone",
        facet="assistant_tone",
        depths=("onboarding",),
        prompt_key="q.assistant_tone.prompt",
        choices=(
            ChoiceOption(
                choice_id="direct",
                label_key="q.assistant_tone.direct",
                value="direct",
                keywords=("direct", "brief", "short", "straight", "concise", "مباشر", "مختصر", "على طول"),
            ),
            ChoiceOption(
                choice_id="warm",
                label_key="q.assistant_tone.warm",
                value="warm",
                keywords=("warm", "friendly", "steady", "casual", "ودود", "هادي", "لطيف", "صاحب"),
            ),
            ChoiceOption(
                choice_id="gentle",
                label_key="q.assistant_tone.gentle",
                value="gentle",
                keywords=("gentle", "calm", "soft", "easy", "slow", "بالراحة", "من غير ضغط", "ناعم"),
            ),
        ),
    ),
    QuestionDef(
        question_id="wake_rhythm",
        facet="wake_rhythm",
        depths=("onboarding",),
        prompt_key="q.wake_rhythm.prompt",
        choices=(
            ChoiceOption(
                choice_id="early_morning",
                label_key="q.wake_rhythm.early_morning",
                value={"rhythm": "early_morning", "wake_time": "07:00"},
                keywords=("early", "7", "7:00", "6", "morning", "بدري", "الصبح", "سبعة", "٧"),
            ),
            ChoiceOption(
                choice_id="late_morning",
                label_key="q.wake_rhythm.late_morning",
                value={"rhythm": "late_morning", "wake_time": "10:00"},
                keywords=("late morning", "10", "10:00", "9", "midday", "متأخر", "عشرة", "١٠"),
            ),
            ChoiceOption(
                choice_id="night_owl",
                label_key="q.wake_rhythm.night_owl",
                value={"rhythm": "night_owl", "wake_time": "14:00"},
                keywords=("night", "owl", "afternoon", "evening", "14", "2pm", "بالليل", "الضهر", "ليل"),
            ),
        ),
    ),
    QuestionDef(
        question_id="ordinary_day",
        facet="ordinary_day",
        depths=("onboarding",),
        prompt_key="q.ordinary_day.prompt",
        dynamic_prompt_key=lambda ans: (
            "q.ordinary_day.prompt_night"
            if isinstance(ans.get("wake_rhythm"), dict) and ans["wake_rhythm"].get("rhythm") == "night_owl"
            else "q.ordinary_day.prompt"
        ),
        choices=(
            ChoiceOption(
                choice_id="light",
                label_key="q.ordinary_day.light",
                value={"load": "light", "baseline_energy": 55},
                keywords=("light", "flexible", "open", "quiet", "خفيف", "مرن", "فاضي", "هادي"),
            ),
            ChoiceOption(
                choice_id="steady",
                label_key="q.ordinary_day.steady",
                value={"load": "steady", "baseline_energy": 70},
                keywords=("steady", "mix", "normal", "balanced", "medium", "متوسط", "متوازن", "عادي"),
            ),
            ChoiceOption(
                choice_id="heavy",
                label_key="q.ordinary_day.heavy",
                value={"load": "heavy", "baseline_energy": 85},
                keywords=("heavy", "packed", "busy", "full", "intense", "زحمة", "مليان", "ضغط", "تقيل"),
            ),
        ),
    ),
    QuestionDef(
        question_id="current_focus",
        facet="current_focus",
        depths=("onboarding",),
        prompt_key="q.current_focus.prompt",
        choices=(
            ChoiceOption(
                choice_id="studying",
                label_key="q.current_focus.studying",
                value="studying",
                keywords=("study", "studying", "exam", "exams", "university", "college", "thesis", "مذاكرة", "مذاكره", "امتحانات", "جامعة"),
            ),
            ChoiceOption(
                choice_id="work_project",
                label_key="q.current_focus.work_project",
                value="work_project",
                keywords=("work", "job", "project", "code", "client", "office", "شغل", "مشروع", "برمجة"),
            ),
            ChoiceOption(
                choice_id="life_admin",
                label_key="q.current_focus.life_admin",
                value="life_admin",
                keywords=("admin", "life", "catch", "catching", "home", "personal", "متأجلة", "حياة", "ترتيب"),
            ),
        ),
    ),
    QuestionDef(
        question_id="what_has_not_worked",
        facet="what_has_not_worked",
        depths=("onboarding",),
        prompt_key="q.what_has_not_worked.prompt",
        choices=(
            ChoiceOption(
                choice_id="overwhelming_lists",
                label_key="q.what_has_not_worked.overwhelming_lists",
                value="overwhelming_lists",
                keywords=("long", "list", "lists", "overwhelm", "overwhelming", "clutter", "قوايم", "طويلة", "زحمة"),
            ),
            ChoiceOption(
                choice_id="forgetting_deadlines",
                label_key="q.what_has_not_worked.forgetting_deadlines",
                value="forgetting_deadlines",
                keywords=("deadline", "deadlines", "forget", "forgetting", "late", "مواعيد", "ديدلاين", "نسيان"),
            ),
            ChoiceOption(
                choice_id="energy_drops",
                label_key="q.what_has_not_worked.energy_drops",
                value="energy_drops",
                keywords=("energy", "tired", "burnout", "halfway", "exhausted", "طاقة", "تعب", "نص اليوم"),
            ),
        ),
    ),
    # ── Shallow Depth 2: Daily Check-up (FR-ONB-07, FR-ONB-11) ──
    QuestionDef(
        question_id="checkup_energy",
        facet="daily_state",
        depths=("checkup",),
        prompt_key="q.checkup_energy.prompt",
        choices=(
            ChoiceOption(
                choice_id="low",
                label_key="q.checkup_energy.low",
                value={"level": "low", "balance_set": 40},
                keywords=("low", "tired", "rough", "bad", "drained", "قليلة", "تعبان", "مرهق", "خفيف"),
            ),
            ChoiceOption(
                choice_id="medium",
                label_key="q.checkup_energy.medium",
                value={"level": "medium", "balance_set": 70},
                keywords=("medium", "steady", "ok", "okay", "normal", "متوسطة", "عادي", "تمام", "كويس"),
            ),
            ChoiceOption(
                choice_id="high",
                label_key="q.checkup_energy.high",
                value={"level": "high", "balance_set": 95},
                keywords=("high", "strong", "great", "energized", "عالية", "حلوة", "مليان", "جاهز"),
            ),
        ),
    ),
    QuestionDef(
        question_id="checkup_block_style",
        facet="work_style",
        depths=("checkup",),
        prompt_key="q.checkup_block_style.prompt",
        choices=(
            ChoiceOption(
                choice_id="short_sprints",
                label_key="q.checkup_block_style.short_sprints",
                value={"preferred_block_minutes": 25, "style": "short_sprints"},
                keywords=("short", "25", "sprint", "small", "قصيرة", "صغيرة", "25"),
            ),
            ChoiceOption(
                choice_id="steady_blocks",
                label_key="q.checkup_block_style.steady_blocks",
                value={"preferred_block_minutes": 45, "style": "steady_blocks"},
                keywords=("steady", "45", "medium", "متوسطة", "45"),
            ),
            ChoiceOption(
                choice_id="deep_sessions",
                label_key="q.checkup_block_style.deep_sessions",
                value={"preferred_block_minutes": 90, "style": "deep_sessions"},
                keywords=("long", "90", "deep", "أطول", "تركيز", "90"),
            ),
        ),
    ),
    # ── Shallow Depth 3: End-of-Day Close-out (FR-ONB-07, FR-ONB-11) ──
    QuestionDef(
        question_id="closeout_energy_fit",
        facet="energy_baseline",
        depths=("closeout",),
        prompt_key="q.closeout_energy_fit.prompt",
        choices=(
            ChoiceOption(
                choice_id="too_high",
                label_key="q.closeout_energy_fit.too_high",
                value={"calibration": "lower", "delta": -10},
                keywords=("heavy", "heavier", "too high", "less", "أتقل", "أقل", "تعب"),
            ),
            ChoiceOption(
                choice_id="spot_on",
                label_key="q.closeout_energy_fit.spot_on",
                value={"calibration": "keep", "delta": 0},
                keywords=("right", "good", "spot", "accurate", "مظبوطة", "تمام", "كويسة"),
            ),
            ChoiceOption(
                choice_id="room_for_more",
                label_key="q.closeout_energy_fit.room_for_more",
                value={"calibration": "higher", "delta": 10},
                keywords=("more", "extra", "light", "زيادة", "أكتر"),
            ),
        ),
    ),
    QuestionDef(
        question_id="closeout_what_worked",
        facet="what_has_worked",
        depths=("closeout",),
        prompt_key="q.closeout_what_worked.prompt",
        choices=(
            ChoiceOption(
                choice_id="small_steps",
                label_key="q.closeout_what_worked.small_steps",
                value="small_steps",
                keywords=("small", "tiny", "step", "صغيرة", "خطوة"),
            ),
            ChoiceOption(
                choice_id="calm_pacing",
                label_key="q.closeout_what_worked.calm_pacing",
                value="calm_pacing",
                keywords=("one", "calm", "pace", "واحدة", "هدوء"),
            ),
            ChoiceOption(
                choice_id="moving_leftovers",
                label_key="q.closeout_what_worked.moving_leftovers",
                value="moving_leftovers",
                keywords=("move", "tomorrow", "leftover", "بكرة", "نقل"),
            ),
        ),
    ),
]


class QuestionRegistry:
    """Shared registry so a question added to any depth is immediately available to every depth (FR-ONB-11)."""

    def __init__(self) -> None:
        self._questions: list[QuestionDef] = list(_DEFAULT_QUESTIONS)

    def reset_defaults(self) -> None:
        self._questions = list(_DEFAULT_QUESTIONS)

    def register_question(self, question: QuestionDef) -> None:
        self._questions = [q for q in self._questions if q.question_id != question.question_id]
        self._questions.append(question)

    def get_for_depth(self, depth: str) -> list[QuestionDef]:
        if depth not in ("onboarding", "checkup", "closeout"):
            raise ConversationValidationError(f"Unsupported conversation depth '{depth}'.")
        qs = [q for q in self._questions if depth in q.depths]
        if depth == "onboarding":
            # FR-ONB-03: at most 6 questions before offering the first task
            return qs[:MAX_ONBOARDING_QUESTIONS]
        return qs

    def get_by_id(self, question_id: str) -> Optional[QuestionDef]:
        for q in self._questions:
            if q.question_id == question_id:
                return q
        return None


question_registry = QuestionRegistry()


# ── Answer Parsing & Deterministic Tap/Type Parity (AC-ACC-07, FR-ONB-14, 15, 18) ──


def _match_choice(question: QuestionDef, *, choice_id: Optional[str], text: Optional[str]) -> Optional[ChoiceOption]:
    """Resolve a tap (`choice_id`) OR typed/spoken text to a canonical ChoiceOption."""
    if choice_id:
        cid = str(choice_id).strip().lower()
        for ch in question.choices:
            if ch.choice_id.lower() == cid:
                return ch
        return None

    if not text or not str(text).strip():
        return None

    raw = str(text).strip().lower()
    norm = locale_service.normalize_search_text(raw)

    # 1. Exact choice_id or exact label match across ALL 11 languages uniformly
    for ch in question.choices:
        if raw == ch.choice_id.lower():
            return ch
        for code in locale_service.SUPPORTED_LANGUAGE_CODES:
            lbl = ch.resolve_label(code)
            if lbl and (raw == lbl.lower() or (norm and norm == locale_service.normalize_search_text(lbl))):
                return ch

    # 2. Keyword or localized-label substring match across all 11 languages
    best: Optional[ChoiceOption] = None
    best_score = 0
    for ch in question.choices:
        score = 0
        for kw in ch.keywords:
            kw_low = kw.lower()
            kw_norm = locale_service.normalize_search_text(kw_low)
            if kw_low in raw or (kw_norm and kw_norm in norm):
                score += len(kw_low)
        for code in locale_service.SUPPORTED_LANGUAGE_CODES:
            lbl_norm = locale_service.normalize_search_text(ch.resolve_label(code))
            if lbl_norm and len(lbl_norm) >= 3 and (lbl_norm in norm or norm in lbl_norm):
                score += len(lbl_norm)
        if score > best_score:
            best_score = score
            best = ch
    return best


def _resolve_answer(
    question: QuestionDef,
    *,
    choice_id: Optional[str] = None,
    text: Optional[str] = None,
) -> tuple[bool, Any, Optional[str]]:
    """Return `(understood, canonical_value, matched_choice_id)`."""
    if question.is_language_picker:
        if choice_id:
            code = locale_service.normalize_locale_code(choice_id)
            if code:
                return True, code, code
        if text:
            code = locale_service.match_spoken_language(text)
            if code:
                return True, code, code
        return False, None, None

    matched = _match_choice(question, choice_id=choice_id, text=text)
    if matched is not None:
        return True, copy.deepcopy(matched.value), matched.choice_id

    return False, None, None


# ── Provisional Profile Derivation (FR-ONB-05, FR-ONB-09, FR-ONB-12) ─────


def derive_provisional_profile_updates(answers_map: dict[str, Any]) -> list[dict[str, Any]]:
    """Compute provisional (7-day) `ranking_weights` & `energy_baseline` strictly from stated answers.

    FR-ONB-05: marked provisional for 7 days.
    FR-ONB-09: only stated facts; NEVER infers conditions, diagnoses, or traits.
    FR-ONB-12: if the contributing questions were skipped, NEVER invents a default row!
    """
    derived: list[dict[str, Any]] = []

    # 1. Energy baseline from `ordinary_day` ONLY if answered (never invented if skipped!)
    ord_day = answers_map.get("ordinary_day")
    if isinstance(ord_day, dict) and ord_day.get("baseline_energy") is not None:
        derived.append({
            "facet": "energy_baseline",
            "value": {"daily_budget": int(ord_day["baseline_energy"]), "load": ord_day.get("load")},
            "source": "onboarding",
            "provisional_days": PROVISIONAL_DAYS,
        })

    # 2. Initial ranking weights ONLY if `what_has_not_worked` or `current_focus` was answered
    tripped = answers_map.get("what_has_not_worked")
    focus = answers_map.get("current_focus")
    if tripped is not None or focus is not None:
        weights = {"urgency": 0.35, "feasibility": 0.35, "effort": 0.15, "interest": 0.15}
        if tripped == "forgetting_deadlines":
            weights["urgency"] = 0.48
            weights["feasibility"] = 0.27
            weights["effort"] = 0.15
            weights["interest"] = 0.10
        elif tripped == "energy_drops":
            weights["urgency"] = 0.25
            weights["feasibility"] = 0.48
            weights["effort"] = 0.17
            weights["interest"] = 0.10
        elif tripped == "overwhelming_lists":
            weights["urgency"] = 0.30
            weights["feasibility"] = 0.40
            weights["effort"] = 0.20
            weights["interest"] = 0.10

        if focus == "studying":
            weights["urgency"] = round(weights["urgency"] + 0.04, 4)
            weights["interest"] = round(max(0.05, weights["interest"] - 0.04), 4)
        elif focus == "work_project":
            weights["feasibility"] = round(weights["feasibility"] + 0.03, 4)
            weights["effort"] = round(max(0.05, weights["effort"] - 0.03), 4)

        total = sum(weights.values())
        norm_weights = {k: round(v / total, 4) for k, v in weights.items()}
        derived.append({
            "facet": "ranking_weights",
            "value": norm_weights,
            "source": "onboarding",
            "provisional_days": PROVISIONAL_DAYS,
        })

    return derived


def render_question_payload(
    question: QuestionDef,
    *,
    language: str,
    spoken_language: Optional[str],
    answers_so_far: dict[str, Any],
    detected_locale: Optional[str] = None,
    repeat_count: int = 0,
) -> dict[str, Any]:
    """Serialize a question in the active language, direction, and TTS voice (FR-ONB-14..18, FR-LOC-02)."""
    lang = locale_service.normalize_locale_code(language) or "en"
    eff_spoken = locale_service.normalize_locale_code(spoken_language) or lang
    voice_meta = locale_service.voice_for_language(eff_spoken)
    ui_meta = locale_service.voice_for_language(lang)

    if question.is_language_picker:
        picker = locale_service.get_language_picker_payload(detected_locale or lang)
        return {
            "question_id": question.question_id,
            "facet": question.facet,
            "is_language_picker": True,
            "prompt": picker["prompt"]["detected_prompt"],
            "prompt_en": picker["prompt"]["en"],
            "prompt_ar": picker["prompt"]["ar"],
            "language": picker["detected_locale"],
            "direction": picker["detected_direction"],
            "voice": locale_service.voice_for_language(picker["detected_locale"]),
            "skippable": True,
            "typing_available": True,
            "voice_input_available": True,
            "repeat_count": repeat_count,
            "picker": picker,
            "choices": [],
        }

    prompt_text = question.resolve_prompt(lang, answers_so_far)

    choices_out = [
        {
            "choice_id": ch.choice_id,
            "label": ch.resolve_label(lang),
            "label_en": ch.resolve_label("en"),
        }
        for ch in question.choices
    ]

    return {
        "question_id": question.question_id,
        "facet": question.facet,
        "is_language_picker": False,
        "prompt": prompt_text,
        "prompt_en": question.resolve_prompt("en", answers_so_far),
        "language": lang,
        "direction": ui_meta["direction"],
        "voice": voice_meta,
        "skippable": True,
        "typing_available": True,
        "voice_input_available": True,
        "repeat_count": repeat_count,
        "choices": choices_out,
    }


# ── Profile Read / Edit / Structured Export (FR-ONB-06, 07, 09, 10) ──────


def serialize_profile_field(row: ProfileField) -> dict[str, Any]:
    now = _utcnow_naive()
    is_provisional = row.provisional_until is not None and row.provisional_until > now
    return {
        "facet": row.facet,
        "value": row.value,
        "source": row.source,
        "recorded_at": row.recorded_at.isoformat() if row.recorded_at else None,
        "provisional": is_provisional,
        "provisional_until": row.provisional_until.isoformat() if row.provisional_until else None,
    }


def upsert_profile_field(
    db: Session,
    account_id: int,
    *,
    facet: str,
    value: Any,
    source: str,
    provisional_days: Optional[int] = None,
) -> ProfileField:
    norm_facet = (facet or "").strip().lower()
    if not norm_facet or norm_facet in FORBIDDEN_PROFILE_FACETS:
        raise ConversationValidationError(
            f"Profile facet '{facet}' is not allowed: DopaPal stores only stated or observed facts, never diagnoses or inferred traits (FR-ONB-09)."
        )
    if source not in ALLOWED_PROFILE_SOURCES:
        raise ConversationValidationError(f"Profile source must be one of {ALLOWED_PROFILE_SOURCES}.")

    now = _utcnow_naive()
    prov_until = now + datetime.timedelta(days=provisional_days) if provisional_days else None
    row = (
        db.query(ProfileField)
        .filter(ProfileField.account_id == account_id, ProfileField.facet == norm_facet)
        .first()
    )
    if row is None:
        row = ProfileField(
            account_id=account_id,
            facet=norm_facet,
            value=value,
            source=source,
            recorded_at=now,
            provisional_until=prov_until,
        )
        db.add(row)
    else:
        row.value = value
        row.source = source
        row.recorded_at = now
        row.provisional_until = prov_until
    db.flush()
    return row


def get_profile_overview(db: Session, user: User) -> dict[str, Any]:
    """FR-ONB-06 / FR-ONB-09: visible, editable profile with per-field source & provisionality."""
    rows = (
        db.query(ProfileField)
        .filter(ProfileField.account_id == user.id)
        .order_by(ProfileField.facet.asc())
        .all()
    )
    eff_spoken = user.spoken_language or user.language
    return {
        "account_id": user.id,
        "language": user.language,
        "spoken_language": eff_spoken,
        "direction": locale_service.voice_for_language(user.language)["direction"],
        "formatting": locale_service.locale_formatting_rules(user.language),
        "onboarding_completed": user.onboarding_completed_at is not None,
        "onboarding_completed_at": user.onboarding_completed_at.isoformat() if user.onboarding_completed_at else None,
        "inferred_traits_allowed": False,
        "fields": [serialize_profile_field(r) for r in rows],
    }


def export_profile_structured(db: Session, user: User) -> dict[str, Any]:
    """FR-ONB-10: single structured profile export file stating its format version."""
    overview = get_profile_overview(db, user)
    return {
        "format_version": "dopapal-profile-v1.4",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "account_id": user.id,
        "language": overview["language"],
        "spoken_language": overview["spoken_language"],
        "inferred_traits_allowed": False,
        "fields": overview["fields"],
    }


# ── Server-Persisted Session Engine (storage_mode == 'server') ───────────


def _load_session_answers(db: Session, session_id: str, account_id: int) -> list[OnboardingAnswer]:
    return (
        db.query(OnboardingAnswer)
        .filter(OnboardingAnswer.session_id == session_id, OnboardingAnswer.account_id == account_id)
        .order_by(OnboardingAnswer.answered_at.asc())
        .all()
    )


def _build_session_response(
    db: Session,
    user: User,
    sess: OnboardingSession,
    *,
    understood: bool = True,
    show_choices_again: bool = False,
    repeated: bool = False,
    rephrased: bool = False,
    feedback_message: Optional[str] = None,
) -> dict[str, Any]:
    questions = question_registry.get_for_depth(sess.depth)
    answers = _load_session_answers(db, sess.session_id, user.id)
    ans_by_qid = {a.question_id: a for a in answers}
    answers_values = {a.question_id: a.value for a in answers if not a.skipped}
    answered_count = sum(1 for a in answers if not a.skipped)
    skipped_ids = [a.question_id for a in answers if a.skipped]

    # Find first unanswered/unskipped question from cursor onwards
    current_q: Optional[QuestionDef] = None
    next_cursor = sess.cursor
    for idx in range(sess.cursor, len(questions)):
        if questions[idx].question_id not in ans_by_qid:
            current_q = questions[idx]
            next_cursor = idx
            break

    is_complete = sess.completed_at is not None or current_q is None
    can_offer_first_task = sess.depth == "onboarding" and (
        answered_count >= FIRST_TASK_OFFER_AFTER_ANSWERS or is_complete
    )

    repeat_counts = dict(sess.repeat_counts_json or {})
    cur_payload = (
        render_question_payload(
            current_q,
            language=user.language,
            spoken_language=user.spoken_language,
            answers_so_far=answers_values,
            detected_locale=user.locale_detected or user.language,
            repeat_count=int(repeat_counts.get(current_q.question_id, 0)),
        )
        if current_q is not None
        else None
    )

    eff_spoken = user.spoken_language or user.language
    return {
        "session_id": sess.session_id,
        "depth": sess.depth,
        "cursor": next_cursor,
        "total_questions": len(questions),
        "answered_count": answered_count,
        "skipped_questions": skipped_ids,
        "input_mode": sess.input_mode,
        "completed": is_complete,
        "completed_at": sess.completed_at.isoformat() if sess.completed_at else None,
        "can_offer_first_task": can_offer_first_task,
        "first_task_offer_text": (
            locale_service.translate_server(user.language, "onboarding.first_task_offer")
            if can_offer_first_task
            else None
        ),
        "language": user.language,
        "spoken_language": eff_spoken,
        "direction": locale_service.voice_for_language(user.language)["direction"],
        "voice": locale_service.voice_for_language(eff_spoken),
        "understood": understood,
        "show_choices_again": show_choices_again,
        "repeated": repeated,
        "rephrased": rephrased,
        "feedback_message": feedback_message,
        "current_question": cur_payload,
        "answers": [
            {
                "question_id": a.question_id,
                "value": a.value,
                "skipped": bool(a.skipped),
                "input_channel": a.input_channel,
                "answered_at": a.answered_at.isoformat() if a.answered_at else None,
            }
            for a in answers
        ],
    }


def start_or_resume_session(
    db: Session,
    user: User,
    *,
    depth: str = "onboarding",
    input_mode: str = "voice",
    detected_locale: Optional[str] = None,
    force_new: bool = False,
) -> dict[str, Any]:
    """FR-ONB-01, FR-ONB-04, FR-ONB-11, FR-ONB-13: open or resume a conversation session at any depth."""
    if depth not in ("onboarding", "checkup", "closeout"):
        raise ConversationValidationError(f"Unsupported depth '{depth}'.")
    if input_mode not in ("voice", "text"):
        raise ConversationValidationError("input_mode must be 'voice' or 'text'.")

    if detected_locale and not user.locale_detected:
        norm = locale_service.normalize_locale_code(detected_locale)
        if norm:
            user.locale_detected = norm
            db.flush()

    sess: Optional[OnboardingSession] = None
    if not force_new:
        sess = (
            db.query(OnboardingSession)
            .filter(
                OnboardingSession.account_id == user.id,
                OnboardingSession.depth == depth,
                OnboardingSession.completed_at.is_(None),
            )
            .order_by(OnboardingSession.started_at.desc())
            .first()
        )

    if sess is None:
        sess = OnboardingSession(
            session_id=str(uuid.uuid4()),
            account_id=user.id,
            depth=depth,
            cursor=0,
            input_mode=input_mode,
            repeat_counts_json={},
            started_at=_utcnow_naive(),
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)

    return _build_session_response(db, user, sess)


def _apply_depth_side_effects_server(
    db: Session,
    user: User,
    depth: str,
    question: QuestionDef,
    value: Any,
    answers_values: dict[str, Any],
) -> None:
    """Write every answered question directly into the single shared `profile_fields` record (FR-ONB-07)."""
    if question.question_id == "language":
        code = locale_service.normalize_locale_code(str(value)) or "en"
        user.language = code
        if user.spoken_language is None or user.spoken_language == user.locale_detected:
            user.spoken_language = code
        upsert_profile_field(db, user.id, facet="language", value=code, source="onboarding")
        return

    if question.question_id == "wake_rhythm" and isinstance(value, dict):
        wt = str(value.get("wake_time") or "")
        if ":" in wt:
            h, m = wt.split(":", 1)
            try:
                user.wake_time_pref = datetime.time(int(h), int(m))
            except ValueError:
                pass

    source_map = {"onboarding": "onboarding", "checkup": "checkup", "closeout": "observed"}
    src = source_map.get(depth, "onboarding")

    if depth == "closeout" and question.question_id == "closeout_energy_fit" and isinstance(value, dict):
        # Adjust existing energy_baseline if present, otherwise record observed calibration
        existing = (
            db.query(ProfileField)
            .filter(ProfileField.account_id == user.id, ProfileField.facet == "energy_baseline")
            .first()
        )
        cur_budget = 70
        if existing and isinstance(existing.value, dict) and existing.value.get("daily_budget"):
            cur_budget = int(existing.value["daily_budget"])
        new_budget = max(25, min(120, cur_budget + int(value.get("delta") or 0)))
        upsert_profile_field(
            db,
            user.id,
            facet="energy_baseline",
            value={"daily_budget": new_budget, "last_calibration": value.get("calibration")},
            source="observed",
        )
        return

    upsert_profile_field(db, user.id, facet=question.facet, value=value, source=src)

    if depth == "checkup" and question.question_id == "checkup_energy" and isinstance(value, dict):
        today = datetime.date.today()
        rec = (
            db.query(DayRecord)
            .filter(DayRecord.account_id == user.id, DayRecord.day == today)
            .first()
        )
        bal = int(value.get("balance_set") or 70)
        if rec is None:
            db.add(DayRecord(
                account_id=user.id,
                day=today,
                balance_set=bal,
                balance_spent=0,
                checkup_answers={"level": value.get("level")},
                checkup_status="done",
            ))
        else:
            rec.balance_set = bal
            rec.checkup_answers = {"level": value.get("level")}
            rec.checkup_status = "done"

    # Recompute provisional 7-day ranking_weights & energy_baseline from stated onboarding answers (FR-ONB-05)
    if depth == "onboarding":
        for deriv in derive_provisional_profile_updates(answers_values):
            upsert_profile_field(
                db,
                user.id,
                facet=deriv["facet"],
                value=deriv["value"],
                source=deriv["source"],
                provisional_days=deriv["provisional_days"],
            )


def submit_session_step(
    db: Session,
    user: User,
    *,
    session_id: str,
    action: str = "answer",  # "answer" | "skip" | "repeat" | "finish"
    question_id: Optional[str] = None,
    choice_id: Optional[str] = None,
    text: Optional[str] = None,
    input_channel: str = "tap",
) -> dict[str, Any]:
    """Advance an active server-persisted conversation session obeying FR-ONB-03..18."""
    sess = (
        db.query(OnboardingSession)
        .filter(OnboardingSession.session_id == session_id, OnboardingSession.account_id == user.id)
        .first()
    )
    if sess is None:
        raise ConversationNotFoundError("Conversation session not found.")

    questions = question_registry.get_for_depth(sess.depth)
    existing_answers = _load_session_answers(db, sess.session_id, user.id)
    ans_by_qid = {a.question_id: a for a in existing_answers}

    # Resolve target question (explicit or next unanswered)
    target_idx: Optional[int] = None
    target_q: Optional[QuestionDef] = None
    if question_id:
        for idx, q in enumerate(questions):
            if q.question_id == question_id:
                target_idx, target_q = idx, q
                break
        if target_q is None:
            raise ConversationValidationError(f"Question '{question_id}' is not part of depth '{sess.depth}'.")
    else:
        for idx in range(sess.cursor, len(questions)):
            if questions[idx].question_id not in ans_by_qid:
                target_idx, target_q = idx, questions[idx]
                break

    if action == "finish":
        now = _utcnow_naive()
        sess.completed_at = now
        if sess.depth == "onboarding" and user.onboarding_completed_at is None:
            user.onboarding_completed_at = now
        db.commit()
        db.refresh(sess)
        return _build_session_response(
            db,
            user,
            sess,
            feedback_message=locale_service.translate_server(user.language, "onboarding.completed"),
        )

    if target_q is None:
        now = _utcnow_naive()
        sess.completed_at = now
        if sess.depth == "onboarding" and user.onboarding_completed_at is None:
            user.onboarding_completed_at = now
        db.commit()
        return _build_session_response(db, user, sess)

    # FR-ONB-15: repeat once on request without penalty; never rephrase!
    if action == "repeat":
        counts = dict(sess.repeat_counts_json or {})
        counts[target_q.question_id] = int(counts.get(target_q.question_id, 0)) + 1
        sess.repeat_counts_json = counts
        db.commit()
        db.refresh(sess)
        return _build_session_response(
            db,
            user,
            sess,
            understood=True,
            show_choices_again=counts[target_q.question_id] >= 2,
            repeated=True,
            rephrased=False,
        )

    # FR-ONB-12: skip leaves value NULL and writes ZERO default to profile_fields!
    if action == "skip":
        if target_q.question_id not in ans_by_qid:
            db.add(OnboardingAnswer(
                session_id=sess.session_id,
                question_id=target_q.question_id,
                account_id=user.id,
                value=None,
                skipped=True,
                input_channel="skip",
                answered_at=_utcnow_naive(),
            ))
        sess.cursor = max(sess.cursor, (target_idx or 0) + 1)
        if sess.cursor >= len(questions):
            now = _utcnow_naive()
            sess.completed_at = now
            if sess.depth == "onboarding" and user.onboarding_completed_at is None:
                user.onboarding_completed_at = now
        db.commit()
        db.refresh(sess)
        return _build_session_response(db, user, sess)

    # Regular answer (tap, voice, or text — typing NEVER turns off voice path! FR-ONB-13)
    if input_channel not in ("tap", "voice", "text"):
        raise ConversationValidationError("input_channel must be 'tap', 'voice', or 'text'.")

    understood, canonical_val, _matched_cid = _resolve_answer(target_q, choice_id=choice_id, text=text)
    if not understood:
        # FR-ONB-15: unrecognized answer shows the SAME question & choices again — NEVER rephrases!
        return _build_session_response(
            db,
            user,
            sess,
            understood=False,
            show_choices_again=True,
            repeated=False,
            rephrased=False,
            feedback_message=locale_service.translate_server(user.language, "onboarding.not_understood"),
        )

    now = _utcnow_naive()
    existing_row = ans_by_qid.get(target_q.question_id)
    if existing_row is None:
        db.add(OnboardingAnswer(
            session_id=sess.session_id,
            question_id=target_q.question_id,
            account_id=user.id,
            value=canonical_val,
            skipped=False,
            input_channel=input_channel,
            answered_at=now,
        ))
    else:
        existing_row.value = canonical_val
        existing_row.skipped = False
        existing_row.input_channel = input_channel
        existing_row.answered_at = now

    answers_values = {a.question_id: a.value for a in existing_answers if not a.skipped}
    answers_values[target_q.question_id] = canonical_val

    _apply_depth_side_effects_server(db, user, sess.depth, target_q, canonical_val, answers_values)

    sess.cursor = max(sess.cursor, (target_idx or 0) + 1)
    if sess.cursor >= len(questions):
        sess.completed_at = now
        if sess.depth == "onboarding" and user.onboarding_completed_at is None:
            user.onboarding_completed_at = now

    db.commit()
    db.refresh(sess)
    db.refresh(user)
    return _build_session_response(db, user, sess)


# ── Stateless Local-Mode Engine (storage_mode == 'device', FR-ACC-06, 07) ─
# CRITICAL INVARIANT: Persists ZERO rows to `onboarding_sessions`, `onboarding_answers`,
# or `profile_fields` on PostgreSQL! Device saves returned records into `.dpdb`.


def evaluate_stateless_conversation_step(
    *,
    depth: str = "onboarding",
    language: str = "en",
    spoken_language: Optional[str] = None,
    detected_locale: Optional[str] = None,
    answers_so_far: Optional[dict[str, Any]] = None,
    skipped_questions: Optional[list[str]] = None,
    repeat_counts: Optional[dict[str, int]] = None,
    action: str = "start",  # "start" | "answer" | "skip" | "repeat" | "finish"
    question_id: Optional[str] = None,
    choice_id: Optional[str] = None,
    text: Optional[str] = None,
    input_channel: str = "tap",
    input_mode: str = "voice",
) -> dict[str, Any]:
    """Run one turn of the exact same conversation engine purely in RAM with ZERO server DB writes."""
    questions = question_registry.get_for_depth(depth)
    ans_map = dict(answers_so_far or {})
    skipped = list(skipped_questions or [])
    rep_counts = dict(repeat_counts or {})
    cur_lang = locale_service.normalize_locale_code(language) or "en"
    cur_spoken = locale_service.normalize_locale_code(spoken_language) or cur_lang

    answered_or_skipped = set(ans_map.keys()) | set(skipped)

    target_q: Optional[QuestionDef] = None
    if question_id:
        for q in questions:
            if q.question_id == question_id:
                target_q = q
                break
        if target_q is None:
            raise ConversationValidationError(f"Question '{question_id}' is not part of depth '{depth}'.")
    else:
        for q in questions:
            if q.question_id not in answered_or_skipped:
                target_q = q
                break

    understood = True
    show_choices_again = False
    repeated = False
    feedback_message = None
    profile_updates: list[dict[str, Any]] = []
    answer_record: Optional[dict[str, Any]] = None
    completed = False

    if action == "finish":
        completed = True
        feedback_message = locale_service.translate_server(cur_lang, "onboarding.completed")
    elif action == "repeat" and target_q is not None:
        rep_counts[target_q.question_id] = int(rep_counts.get(target_q.question_id, 0)) + 1
        repeated = True
        show_choices_again = rep_counts[target_q.question_id] >= 2
    elif action == "skip" and target_q is not None:
        if target_q.question_id not in skipped:
            skipped.append(target_q.question_id)
        answered_or_skipped.add(target_q.question_id)
        answer_record = {
            "question_id": target_q.question_id,
            "value": None,
            "skipped": True,
            "input_channel": "skip",
        }
    elif action == "answer" and target_q is not None:
        ok, canonical_val, _cid = _resolve_answer(target_q, choice_id=choice_id, text=text)
        if not ok:
            understood = False
            show_choices_again = True
            feedback_message = locale_service.translate_server(cur_lang, "onboarding.not_understood")
        else:
            ans_map[target_q.question_id] = canonical_val
            answered_or_skipped.add(target_q.question_id)
            answer_record = {
                "question_id": target_q.question_id,
                "value": canonical_val,
                "skipped": False,
                "input_channel": input_channel,
            }
            if target_q.question_id == "language":
                cur_lang = locale_service.normalize_locale_code(str(canonical_val)) or "en"
                cur_spoken = cur_lang
            src = {"onboarding": "onboarding", "checkup": "checkup", "closeout": "observed"}.get(depth, "onboarding")
            profile_updates.append({
                "facet": target_q.facet,
                "value": canonical_val,
                "source": src,
                "provisional_days": None,
            })
            if depth == "onboarding":
                profile_updates.extend(derive_provisional_profile_updates(ans_map))

    # Determine next unanswered question
    next_q: Optional[QuestionDef] = None
    next_cursor = len(questions)
    if not completed:
        for idx, q in enumerate(questions):
            if q.question_id not in answered_or_skipped:
                next_q = q
                next_cursor = idx
                break
        if next_q is None:
            completed = True

    answered_count = len(ans_map)
    can_offer_first_task = depth == "onboarding" and (
        answered_count >= FIRST_TASK_OFFER_AFTER_ANSWERS or completed
    )

    cur_payload = (
        render_question_payload(
            next_q,
            language=cur_lang,
            spoken_language=cur_spoken,
            answers_so_far=ans_map,
            detected_locale=detected_locale or cur_lang,
            repeat_count=int(rep_counts.get(next_q.question_id, 0)),
        )
        if next_q is not None
        else None
    )

    return {
        "persisted_on_server": False,
        "depth": depth,
        "cursor": next_cursor,
        "total_questions": len(questions),
        "answered_count": answered_count,
        "skipped_questions": skipped,
        "repeat_counts": rep_counts,
        "input_mode": input_mode,
        "completed": completed,
        "can_offer_first_task": can_offer_first_task,
        "first_task_offer_text": (
            locale_service.translate_server(cur_lang, "onboarding.first_task_offer")
            if can_offer_first_task
            else None
        ),
        "language": cur_lang,
        "spoken_language": cur_spoken,
        "direction": locale_service.voice_for_language(cur_lang)["direction"],
        "voice": locale_service.voice_for_language(cur_spoken),
        "understood": understood,
        "show_choices_again": show_choices_again,
        "repeated": repeated,
        "rephrased": False,
        "feedback_message": feedback_message,
        "current_question": cur_payload,
        "answers_so_far": ans_map,
        "answer_record": answer_record,
        "profile_updates": profile_updates,
    }
