"""Flow 11 (Settings) & User Settings endpoints (SRS v1.4 FR-SET-01..09, AC-SET-01..04).

Strict schema rule (FR-SET-03): every PATCH model uses `ConfigDict(extra="forbid")` so no
setting sent to the server is ever silently discarded.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services import settings_service
from app.services.websocket_manager import manager as ws_manager

router = APIRouter(tags=["Settings"])


class NotificationPrefsPatch(BaseModel):
    """FR-SET-02: strictly limited to the three permitted interrupt classes."""

    model_config = ConfigDict(extra="forbid")

    checkup: Optional[bool] = None
    closeout: Optional[bool] = None
    hard_deadline: Optional[bool] = None


class FocusModePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool
    duration_minutes: Optional[int] = None


class SettingsUpdateRequest(BaseModel):
    """FR-SET-03: strict schema — accepts every setting offered by UI and rejects unknown keys (422)."""

    model_config = ConfigDict(extra="forbid")

    language: Optional[str] = None
    spoken_language: Optional[str] = None
    name: Optional[str] = None
    wake_time_pref: Optional[str] = None
    theme: Optional[str] = None
    orb_material: Optional[Literal["gummy", "jelly", "putty"]] = None
    orb_palette: Optional[Literal["amber", "plum", "sage", "rose"]] = None
    text_size: Optional[Literal["compact", "standard", "large", "xlarge"]] = None
    reduce_motion: Optional[bool] = None
    orb_material_override: Optional[str] = None
    orb_palette_override: Optional[str] = None
    assistant_tone: Optional[Literal["warm", "concise", "direct", "gentle"]] = None
    notifications: Optional[NotificationPrefsPatch] = None
    focus_mode: Optional[FocusModePatch] = None


class StorageMoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["server", "device", "local_export"]
    confirm: bool = False
    acknowledged_consequences: bool = False


class AccountDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: bool = False
    confirmation_phrase: str = ""


async def _apply_settings_patch(payload: SettingsUpdateRequest, user: User, db: Session) -> dict:
    raw = payload.model_dump(exclude_unset=True)
    if "notifications" in raw and isinstance(raw["notifications"], dict):
        raw["notifications"] = {k: v for k, v in raw["notifications"].items() if v is not None}
    try:
        full, ws_events = settings_service.update_settings(db, user, raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    for ev_name, ev_data in ws_events:
        try:
            await ws_manager.publish(user.id, ev_name, ev_data)
        except Exception:
            pass
    return full


# ── Unified Flow 11 Settings Endpoints ──────────────────────────────────


@router.get("/settings")
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return settings_service.get_full_settings(db, user)


@router.patch("/settings")
async def patch_settings(
    payload: SettingsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return await _apply_settings_patch(payload, user, db)


@router.get("/settings/storage")
def get_storage_info(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return settings_service.get_storage_transparency(db, user)


@router.post("/settings/storage/move")
def post_storage_move(
    payload: StorageMoveRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services import storage_service

    try:
        return settings_service.handle_storage_move(
            db,
            user,
            target=payload.target,
            confirm=payload.confirm,
            acknowledged_consequences=payload.acknowledged_consequences,
        )
    except storage_service.StorageSpaceError as exc:
        raise HTTPException(status_code=507, detail=str(exc))
    except storage_service.StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except storage_service.StorageConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/settings/export")
def get_account_export(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return settings_service.export_account_data(db, user)


@router.get("/settings/deletion-preview")
def get_account_deletion_preview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return settings_service.get_deletion_preview(db, user)


@router.post("/settings/delete-account")
def post_delete_account(
    payload: AccountDeleteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return settings_service.delete_account_permanently(
            db,
            user,
            confirm=payload.confirm,
            confirmation_phrase=payload.confirmation_phrase,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ── Backward-compatible /user/settings (strict schema — NEVER drops `theme`!) ──


@router.get("/user/settings")
def get_user_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return settings_service.get_full_settings(db, user)


@router.patch("/user/settings")
async def update_user_settings(
    payload: SettingsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    full = await _apply_settings_patch(payload, user, db)
    return {"message": "Settings updated", **full}
