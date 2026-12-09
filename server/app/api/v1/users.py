from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import time

from app.core.database import get_db
from app.models.user import User
from app.api.v1.tasks import get_or_create_default_user

router = APIRouter(tags=["Users"])


# Schema for updating settings
class UserSettingsUpdate(BaseModel):
    language: Optional[str] = None
    name: Optional[str] = None
    wake_time_pref: Optional[str] = None


@router.get("/user/settings")
def get_user_settings(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)

    return {
        "language": user.language,
        "name": user.name,
        "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
    }


@router.patch("/user/settings")
def update_user_settings(settings: UserSettingsUpdate, db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)

    if settings.language is not None:
        user.language = settings.language
    if settings.name is not None:
        user.name = settings.name
    if settings.wake_time_pref is not None:
        try:
            parts = settings.wake_time_pref.strip().split(":")
            if len(parts) not in (2, 3):
                raise ValueError("Invalid parts count")
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = int(parts[2]) if len(parts) == 3 else 0
            user.wake_time_pref = time(hours, minutes, seconds)
        except Exception:
            raise HTTPException(
                status_code=422,
                detail="wake_time_pref must use HH:MM or HH:MM:SS format",
            )

    db.commit()
    db.refresh(user)

    return {
        "message": "Settings updated",
        "language": user.language,
        "name": user.name,
        "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
    }
