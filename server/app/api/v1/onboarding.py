"""Flow 7b Part 2 — Onboarding, Shared Conversation Engine, Profile & Locale REST Router
(SRS v1.4 FR-ONB-01..18, FR-LOC-01..11, AC-ACC-07..11, AC-PAR-09).
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_server_storage
from app.core.database import get_db
from app.models.user import User
from app.services import conversation_engine, locale_service, tts_service

router = APIRouter(tags=["Onboarding, Profile & Locales"])


# ── Schemas ──────────────────────────────────────────────────────────────


class ConversationStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Literal["onboarding", "checkup", "closeout"] = "onboarding"
    input_mode: Literal["voice", "text"] = "voice"
    detected_locale: Optional[str] = Field(default=None, max_length=32)
    force_new: bool = False


class ConversationStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["answer", "skip", "repeat", "finish"] = "answer"
    question_id: Optional[str] = Field(default=None, max_length=64)
    choice_id: Optional[str] = Field(default=None, max_length=64)
    text: Optional[str] = Field(default=None, max_length=2000)
    input_channel: Literal["tap", "voice", "text"] = "tap"


class LocalConversationStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Literal["onboarding", "checkup", "closeout"] = "onboarding"
    language: str = Field(default="en", max_length=16)
    spoken_language: Optional[str] = Field(default=None, max_length=16)
    detected_locale: Optional[str] = Field(default=None, max_length=32)
    answers_so_far: dict[str, Any] = Field(default_factory=dict)
    skipped_questions: list[str] = Field(default_factory=list)
    repeat_counts: dict[str, int] = Field(default_factory=dict)
    action: Literal["start", "answer", "skip", "repeat", "finish"] = "start"
    question_id: Optional[str] = Field(default=None, max_length=64)
    choice_id: Optional[str] = Field(default=None, max_length=64)
    text: Optional[str] = Field(default=None, max_length=2000)
    input_channel: Literal["tap", "voice", "text"] = "tap"
    input_mode: Literal["voice", "text"] = "voice"


class SpeakPromptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=800)
    language: Optional[str] = Field(default=None, max_length=16)


class MarkLocalOnboardingCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Optional[str] = Field(default=None, max_length=16)
    spoken_language: Optional[str] = Field(default=None, max_length=16)


class ProfileFieldEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Any


class MissingKeyLogRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str = Field(..., min_length=2, max_length=16)
    key: str = Field(..., min_length=1, max_length=128)
    surface: str = Field(default="client", max_length=64)


# ── Locale Catalog, Detection & Translator Missing-Key Logging (FR-LOC-01, 09, 10, 11) ──


@router.get("/locales/detect")
def api_detect_locale(
    explicit: Optional[str] = None,
    accept_language: Optional[str] = Header(default=None, alias="Accept-Language"),
):
    """FR-LOC-10 / AC-ACC-10: unauthenticated pre-onboarding locale agreement between client & server."""
    detected = locale_service.detect_locale_from_accept_language(accept_language, explicit_locale=explicit)
    return locale_service.get_language_picker_payload(detected)


@router.get("/locales/catalog")
def api_locales_catalog(
    detected: Optional[str] = None,
    accept_language: Optional[str] = Header(default=None, alias="Accept-Language"),
):
    """FR-ONB-16..18 / FR-LOC-01, 11 / AC-ACC-08, 11: all 11 languages in exact order with honest coverage."""
    eff_detected = locale_service.detect_locale_from_accept_language(accept_language, explicit_locale=detected)
    return locale_service.get_language_picker_payload(eff_detected)


@router.post("/locales/missing-key")
def api_log_missing_key(payload: MissingKeyLogRequest):
    """FR-LOC-09 / AC-ACC-09: translator-only log when a client dictionary falls back to English."""
    locale_service.log_missing_translation_key(payload.language, payload.key, surface=payload.surface)
    return {"logged": True}


# ── Server-Persisted Shared Conversation Engine (storage_mode == 'server') ──


@router.post("/onboarding/sessions")
def api_start_or_resume_conversation(
    payload: ConversationStartRequest = ConversationStartRequest(),
    accept_language: Optional[str] = Header(default=None, alias="Accept-Language"),
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """FR-ONB-01, 04, 11, 13: start or resume a server-persisted conversation session at any depth."""
    detected = locale_service.detect_locale_from_accept_language(
        accept_language, explicit_locale=payload.detected_locale or user.locale_detected
    )
    try:
        return conversation_engine.start_or_resume_session(
            db,
            user,
            depth=payload.depth,
            input_mode=payload.input_mode,
            detected_locale=detected,
            force_new=payload.force_new,
        )
    except conversation_engine.ConversationValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/onboarding/sessions/{session_id}/step")
def api_submit_conversation_step(
    session_id: str,
    payload: ConversationStepRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """FR-ONB-03..18: submit answer (tap/voice/text), skip (no default), repeat, or finish."""
    try:
        return conversation_engine.submit_session_step(
            db,
            user,
            session_id=session_id,
            action=payload.action,
            question_id=payload.question_id,
            choice_id=payload.choice_id,
            text=payload.text,
            input_channel=payload.input_channel,
        )
    except conversation_engine.ConversationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except conversation_engine.ConversationValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ── Stateless Local-Mode Onboarding & Voice TTS (FR-ACC-06, FR-ACC-07) ──


@router.post("/local-compute/onboarding/step")
def api_local_compute_onboarding_step(
    payload: LocalConversationStepRequest,
    accept_language: Optional[str] = Header(default=None, alias="Accept-Language"),
    user: User = Depends(get_current_user),
):
    """FR-ACC-06 & FR-ACC-07: stateless conversation engine for local mode — persists ZERO server rows!"""
    detected = locale_service.detect_locale_from_accept_language(
        accept_language, explicit_locale=payload.detected_locale or user.locale_detected
    )
    try:
        return conversation_engine.evaluate_stateless_conversation_step(
            depth=payload.depth,
            language=payload.language,
            spoken_language=payload.spoken_language,
            detected_locale=detected,
            answers_so_far=payload.answers_so_far,
            skipped_questions=payload.skipped_questions,
            repeat_counts=payload.repeat_counts,
            action=payload.action,
            question_id=payload.question_id,
            choice_id=payload.choice_id,
            text=payload.text,
            input_channel=payload.input_channel,
            input_mode=payload.input_mode,
        )
    except conversation_engine.ConversationValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/local-compute/onboarding/speak")
async def api_local_compute_speak(
    payload: SpeakPromptRequest,
    user: User = Depends(get_current_user),
):
    """FR-ACC-06, FR-ONB-13, FR-ONB-17, FR-LOC-04: stateless TTS synthesis in the active spoken language (ZERO DB writes)."""
    lang = locale_service.normalize_locale_code(payload.language or user.spoken_language or user.language) or "en"
    voice_meta = locale_service.voice_for_language(lang)
    audio = await tts_service.synthesize_speech_wav(
        payload.text,
        language=lang,
        account_id=user.id,
    )
    return {
        "persisted_on_server": False,
        "language": lang,
        "bcp47": voice_meta["bcp47"],
        "tts_voice": voice_meta["tts_voice"],
        "direction": voice_meta["direction"],
        **audio,
    }


@router.post("/onboarding/mark-complete")
def api_mark_onboarding_complete(
    payload: MarkLocalOnboardingCompleteRequest = MarkLocalOnboardingCompleteRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark `users.onboarding_completed_at` (server-only account row) after local-mode onboarding
    finishes saving `profile_fields` to `.dpdb` — persists ZERO person-data rows on PostgreSQL (FR-ACC-07)."""
    import datetime as _dt

    if payload.language:
        norm = locale_service.normalize_locale_code(payload.language)
        if norm:
            user.language = norm
    if payload.spoken_language:
        norm_sp = locale_service.normalize_locale_code(payload.spoken_language)
        if norm_sp:
            user.spoken_language = norm_sp
    elif payload.language and user.spoken_language is None:
        user.spoken_language = user.language
    if user.onboarding_completed_at is None:
        user.onboarding_completed_at = _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(user)
    eff_spoken = user.spoken_language or user.language
    return {
        "onboarding_completed": True,
        "onboarding_completed_at": user.onboarding_completed_at.isoformat(),
        "language": user.language,
        "spoken_language": eff_spoken,
        "direction": locale_service.voice_for_language(user.language)["direction"],
        "voice": locale_service.voice_for_language(eff_spoken),
        "person_data_written_to_server": False,
    }


# ── Profile Read, Edit & Structured Export (FR-ONB-06, 09, 10) ───────────


@router.get("/profile")
def api_get_profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ONB-06 & FR-ONB-09: view profile fields with source, date & provisional status (read-only in local mode)."""
    return conversation_engine.get_profile_overview(db, user)


@router.patch("/profile/{facet}")
def api_edit_profile_field(
    facet: str,
    payload: ProfileFieldEditRequest,
    user: User = Depends(require_server_storage),
    db: Session = Depends(get_db),
):
    """FR-ONB-06 & FR-ONB-09: edit a profile field (source='edit', clears provisionality, blocks diagnostic facets)."""
    try:
        row = conversation_engine.upsert_profile_field(
            db,
            user.id,
            facet=facet,
            value=payload.value,
            source="edit",
            provisional_days=None,
        )
        db.commit()
        db.refresh(row)
        return conversation_engine.serialize_profile_field(row)
    except conversation_engine.ConversationValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/profile/export")
def api_export_profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-ONB-10: export the profile as one structured file stating its format version."""
    return conversation_engine.export_profile_structured(db, user)
