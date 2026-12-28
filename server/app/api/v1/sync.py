import logging
from typing import Any, Dict, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.sync import SyncQueueItem
from app.models.user import User
from app.services import draft_service, sync_queue_service
from app.services.google_service import sync_google, get_token_entry as google_token_entry
from app.services.constants import DEFAULT_SYNC_SETTINGS
from app.services.integration_service import get_integration_status
from app.services.notion_service import (
    sync_notion,
    get_token_entry as notion_token_entry,
    DEFAULT_NOTION_SETTINGS,
)
from app.services.jira_service import (
    sync_jira,
    get_token_entry as jira_token_entry,
    DEFAULT_JIRA_SETTINGS,
)
from app.services.websocket_manager import manager as ws_manager

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Sync"])


class SyncResponse(BaseModel):
    success: bool
    tasks: dict | None = None
    events: dict | None = None
    synced_at: str | None = None
    error: str | None = None


class SyncStatusResponse(BaseModel):
    connected: bool
    is_expired: bool = False
    expires_at: str | None = None
    last_synced_at: str | None = None


class SyncSettingsResponse(BaseModel):
    settings: Dict[str, Any]


class SyncSettingsUpdate(BaseModel):
    settings: Dict[str, Any]


class NotionSyncResponse(BaseModel):
    success: bool
    pages_fetched: int = 0
    found: int = 0
    new: int = 0
    added: int = 0
    pruned: int = 0
    skipped_duplicate: int = 0
    skipped_completed: int = 0
    skipped_no_title: int = 0
    failed: int = 0
    synced_at: str | None = None
    error: str | None = None


class QueueOrderUpdate(BaseModel):
    order: Literal["confidence", "date", "service"]


class QueueDismissRequest(BaseModel):
    reason: Literal["not_work", "not_mine"]


# ── Flow 4 Daily Sync Queue endpoints (SRS v1.4 FR-SYN-01..13) ───────────


@router.get("/sync/queue")
def read_sync_queue(
    order: Optional[Literal["confidence", "date", "service"]] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-02, 03, 04, 10, 11: return queued items grouped by service with sort order & failure lines."""
    return sync_queue_service.get_sync_queue(db, user.id, order_override=order)


@router.get("/sync/queue/summary")
def read_sync_queue_summary(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-11: lightweight count shown before the person opens the queue."""
    return sync_queue_service.get_sync_queue_summary(db, user.id)


@router.get("/sync/queue/{item_id}")
def read_sync_queue_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return a single sync queue item strictly scoped to the signed-in account (FR-ACC-01)."""
    row = (
        db.query(SyncQueueItem)
        .filter(SyncQueueItem.item_id == item_id, SyncQueueItem.account_id == user.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Sync queue item not found.")
    return {"item": sync_queue_service.serialize_queue_item(row)}


@router.patch("/sync/queue/order")
def update_sync_queue_order(
    body: QueueOrderUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-04 / AC-SYN-02: persist chosen queue sort order across reopens."""
    chosen = sync_queue_service.set_queue_order_pref(db, user.id, body.order)
    return sync_queue_service.get_sync_queue(db, user.id, order_override=chosen)


@router.post("/sync/queue/run")
async def run_sync_queue_now(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-10, FR-SYN-13 / AC-SYN-01, AC-SYN-06: run daily sync across connected services into the queue."""
    outcome = await sync_queue_service.run_daily_sync(db, user.id, trigger="manual")
    try:
        await ws_manager.publish(
            user.id,
            "sync_queue_updated",
            {"total_count": outcome["queue"]["total_count"]},
        )
    except Exception:
        pass
    return outcome


@router.post("/sync/queue/{item_id}/keep")
async def keep_sync_queue_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-07 / AC-SYN-04: open a Flow 1 TaskDraft for the kept item; zero tasks created until confirmed."""
    row, draft, err = sync_queue_service.keep_queue_item(db, user.id, item_id)
    if err or row is None or draft is None:
        raise HTTPException(status_code=404 if "not found" in (err or "").lower() else 400, detail=err or "Could not keep item.")
    try:
        await ws_manager.publish(user.id, "sync_queue_updated", {"item_id": item_id, "state": "kept"})
    except Exception:
        pass
    return {
        "item": sync_queue_service.serialize_queue_item(row),
        "draft": draft_service.serialize_draft(draft),
    }


@router.post("/sync/queue/{item_id}/dismiss")
async def dismiss_sync_queue_item(
    item_id: str,
    body: QueueDismissRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """FR-SYN-05, 06, 08 / AC-SYN-03, AC-SYN-05: permanently dismiss item locally; never touches external source."""
    row, rec, err = sync_queue_service.dismiss_queue_item(db, user.id, item_id, reason=body.reason)
    if err or row is None or rec is None:
        raise HTTPException(status_code=404 if "not found" in (err or "").lower() else 400, detail=err or "Could not dismiss item.")
    summary = sync_queue_service.get_sync_queue_summary(db, user.id)
    try:
        await ws_manager.publish(
            user.id,
            "sync_queue_updated",
            {"item_id": item_id, "state": "dismissed", "total_count": summary["total_count"]},
        )
    except Exception:
        pass
    return {
        "dismissed": True,
        "item": sync_queue_service.serialize_queue_item(row),
        "reason": rec.reason,
        "remaining_count": summary["total_count"],
    }



@router.post("/sync/google", response_model=SyncResponse)
async def trigger_google_sync(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = sync_google(db, user.id)
    entry = (
        {"status": "ok", "provider": "google", "label": "Google"}
        if result.get("success")
        else sync_queue_service._build_provider_failure_entry("google", str(result.get("error") or "Google sync failed"))
    )
    sync_queue_service.record_single_provider_run(db, user.id, "google", entry, trigger="manual")
    try:
        await ws_manager.publish(user.id, "sync_queue_updated", {"provider": "google"})
    except Exception:
        pass
    return SyncResponse(**result)


@router.get("/sync/google/status", response_model=SyncStatusResponse)
def google_sync_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    status = get_integration_status(db, user.id, "google")
    last_synced = None
    if status.get("connected"):
        token = google_token_entry(db, user.id)
        if token and token.settings_json:
            last_synced = token.settings_json.get("last_sync_at")
    return SyncStatusResponse(
        connected=status.get("connected", False),
        is_expired=status.get("is_expired", False),
        expires_at=status.get("expires_at"),
        last_synced_at=last_synced,
    )


@router.get("/sync/google/settings", response_model=SyncSettingsResponse)
def get_google_sync_settings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = google_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_SYNC_SETTINGS)
    stored = (token.settings_json or {}).get("sync_settings", {})
    merged = {**DEFAULT_SYNC_SETTINGS, **stored}
    return SyncSettingsResponse(settings=merged)


@router.put("/sync/google/settings", response_model=SyncSettingsResponse)
def update_google_sync_settings(
    body: SyncSettingsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = google_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_SYNC_SETTINGS)
    settings = dict(token.settings_json or {})
    prev_sync = dict(settings.get("sync_settings") or {})
    updated_sync = dict(body.settings)
    for dedup_key in ("synced_task_ids", "synced_event_ids"):
        if dedup_key not in updated_sync and dedup_key in prev_sync:
            updated_sync[dedup_key] = prev_sync[dedup_key]
    settings["sync_settings"] = updated_sync
    token.settings_json = settings
    db.commit()
    merged = {**DEFAULT_SYNC_SETTINGS, **body.settings}
    return SyncSettingsResponse(settings=merged)


class NotionDatabasesResponse(BaseModel):
    databases: list[dict[str, str]]


class NotionDatabaseSchemaResponse(BaseModel):
    properties: list[dict[str, Any]]


# ── Notion sync endpoints ────────────────────────────────────────────────


@router.get("/sync/notion/databases", response_model=NotionDatabasesResponse)
async def list_notion_databases(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return all databases the connected Notion integration can access."""
    try:
        from app.services.notion_service import (
            validate_notion_token,
            fetch_accessible_databases,
            _db_title,
        )
        token = validate_notion_token(db, user.id)
        raw = await fetch_accessible_databases(token)
        databases = [
            {"id": d["id"], "title": _db_title(d)}
            for d in raw
        ]
        return NotionDatabasesResponse(databases=databases)
    except RuntimeError as e:
        return NotionDatabasesResponse(databases=[])
    except Exception as e:
        logger.warning("Failed to list Notion databases: %s", e)
        return NotionDatabasesResponse(databases=[])


@router.get("/sync/notion/database-schema", response_model=NotionDatabaseSchemaResponse)
async def get_notion_database_schema(
    database_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the property schema for a given Notion database.

    Each property includes ``name``, ``type``, and type-specific ``options``
    (e.g. ``select.options``, ``status.options``).
    """
    try:
        from app.services.notion_service import (
            validate_notion_token,
            fetch_database_schema,
        )
        token = validate_notion_token(db, user.id)
        raw = await fetch_database_schema(token, database_id)
        props_raw = raw.get("properties", {})
        properties = []
        for name, prop in props_raw.items():
            if not isinstance(prop, dict):
                continue
            entry: dict[str, Any] = {"name": name, "type": prop.get("type", "")}
            ptype = entry["type"]
            inner = prop.get(ptype)
            if isinstance(inner, dict) and "options" in inner:
                entry["options"] = inner["options"]
            properties.append(entry)
        return NotionDatabaseSchemaResponse(properties=properties)
    except RuntimeError:
        return NotionDatabaseSchemaResponse(properties=[])
    except Exception as e:
        logger.warning("Failed to fetch Notion database schema: %s", e)
        return NotionDatabaseSchemaResponse(properties=[])


@router.post("/sync/notion", response_model=NotionSyncResponse)
async def trigger_notion_sync(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = await sync_notion(db, user.id)
    entry = (
        {"status": "ok", "provider": "notion", "label": "Notion", "found": result.get("found", 0), "added": result.get("added", 0), "pruned": result.get("pruned", 0)}
        if result.get("success")
        else sync_queue_service._build_provider_failure_entry("notion", str(result.get("error") or "Notion sync failed"))
    )
    sync_queue_service.record_single_provider_run(db, user.id, "notion", entry, trigger="manual")
    try:
        await ws_manager.publish(user.id, "sync_queue_updated", {"provider": "notion"})
    except Exception:
        pass
    return NotionSyncResponse(**result)


@router.get("/sync/notion/status", response_model=SyncStatusResponse)
def notion_sync_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    status = get_integration_status(db, user.id, "notion")
    last_synced = None
    if status.get("connected"):
        token = notion_token_entry(db, user.id)
        if token and token.settings_json:
            last_synced = token.settings_json.get("last_synced_at")
    return SyncStatusResponse(
        connected=status.get("connected", False),
        is_expired=status.get("is_expired", False),
        expires_at=status.get("expires_at"),
        last_synced_at=last_synced,
    )


@router.get("/sync/notion/settings", response_model=SyncSettingsResponse)
def get_notion_sync_settings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = notion_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_NOTION_SETTINGS)
    stored = token.settings_json or {}
    merged: dict[str, Any] = {}
    for k in DEFAULT_NOTION_SETTINGS:
        merged[k] = stored.get(k, DEFAULT_NOTION_SETTINGS[k])
        if isinstance(DEFAULT_NOTION_SETTINGS[k], dict) and isinstance(stored.get(k), dict):
            merged[k] = {**DEFAULT_NOTION_SETTINGS[k], **stored[k]}
    return SyncSettingsResponse(settings=merged)


@router.put("/sync/notion/settings", response_model=SyncSettingsResponse)
def update_notion_sync_settings(
    body: SyncSettingsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = notion_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_NOTION_SETTINGS)
    settings = dict(token.settings_json or {})
    for k, v in body.settings.items():
        if isinstance(v, dict) and isinstance(settings.get(k), dict):
            settings[k] = {**settings[k], **v}
        else:
            settings[k] = v
    token.settings_json = settings
    db.commit()
    return SyncSettingsResponse(settings=settings)


class JiraSyncResponse(BaseModel):
    success: bool
    issues_fetched: int = 0
    found: int = 0
    new: int = 0
    added: int = 0
    pruned: int = 0
    skipped_duplicate: int = 0
    skipped_resolved: int = 0
    skipped_excluded: int = 0
    skipped_no_title: int = 0
    failed: int = 0
    synced_at: str | None = None
    error: str | None = None


# ── Jira sync endpoints ────────────────────────────────────────────────


@router.post("/sync/jira", response_model=JiraSyncResponse)
async def trigger_jira_sync(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = await sync_jira(db, user.id)
    entry = (
        {"status": "ok", "provider": "jira", "label": "Jira", "found": result.get("found", 0), "added": result.get("added", 0), "pruned": result.get("pruned", 0)}
        if result.get("success")
        else sync_queue_service._build_provider_failure_entry("jira", str(result.get("error") or "Jira sync failed"))
    )
    sync_queue_service.record_single_provider_run(db, user.id, "jira", entry, trigger="manual")
    try:
        await ws_manager.publish(user.id, "sync_queue_updated", {"provider": "jira"})
    except Exception:
        pass
    return JiraSyncResponse(**result)


@router.get("/sync/jira/status", response_model=SyncStatusResponse)
def jira_sync_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    status = get_integration_status(db, user.id, "jira")
    last_synced = None
    if status.get("connected"):
        token = jira_token_entry(db, user.id)
        if token and token.settings_json:
            last_synced = token.settings_json.get("last_synced_at")
    return SyncStatusResponse(
        connected=status.get("connected", False),
        is_expired=status.get("is_expired", False),
        expires_at=status.get("expires_at"),
        last_synced_at=last_synced,
    )


@router.get("/sync/jira/settings", response_model=SyncSettingsResponse)
def get_jira_sync_settings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = jira_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_JIRA_SETTINGS)
    from app.services.jira_service import _read_settings
    return SyncSettingsResponse(settings=_read_settings(token))


@router.put("/sync/jira/settings", response_model=SyncSettingsResponse)
def update_jira_sync_settings(
    body: SyncSettingsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = jira_token_entry(db, user.id)
    if not token:
        return SyncSettingsResponse(settings=DEFAULT_JIRA_SETTINGS)
    settings = dict(token.settings_json or {})
    for k, v in body.settings.items():
        if isinstance(v, dict) and isinstance(settings.get(k), dict):
            settings[k] = {**settings[k], **v}
        else:
            settings[k] = v
    token.settings_json = settings
    db.commit()
    return SyncSettingsResponse(settings=settings)
