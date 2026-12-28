import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from sqlalchemy.orm import Session
import httpx

from app.models.integration import IntegrationToken
from app.services import integration_service, sync_queue_service
from app.services.constants import DEFAULT_SYNC_SETTINGS

logger = logging.getLogger(__name__)

GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_TASKS_API = "https://tasks.googleapis.com/tasks/v1"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"

SYNC_INTERVAL_MINUTES = 15


def _load_google_creds() -> dict[str, str]:
    import json, os
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _secret = os.path.join(_root, "secret", "client_secret.json")
    with open(_secret) as f:
        _web = json.load(f)["web"]
    return {
        "client_id": _web["client_id"],
        "client_secret": _web["client_secret"],
    }


_creds: Optional[dict[str, str]] = None


def _get_creds() -> dict[str, str]:
    global _creds
    if _creds is None:
        _creds = _load_google_creds()
    return _creds



def get_token_entry(db: Session, user_id: int, provider: str = "google") -> Optional[IntegrationToken]:
    return db.query(IntegrationToken).filter(
        IntegrationToken.user_id == user_id,
        IntegrationToken.provider == provider,
    ).first()


def get_decoded_token(token: IntegrationToken) -> str:
    return integration_service.decrypt_token(token.access_token_enc)


def get_decoded_refresh_token(token: IntegrationToken) -> Optional[str]:
    if token.refresh_token_enc:
        return integration_service.decrypt_token(token.refresh_token_enc)
    return None


def refresh_access_token(db: Session, token: IntegrationToken) -> str:
    refresh_tok = get_decoded_refresh_token(token)
    if not refresh_tok:
        raise RuntimeError("No refresh token available for Google integration")

    creds = _get_creds()
    with httpx.Client() as client:
        resp = client.post(GOOGLE_TOKEN_URI, data={
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "refresh_token": refresh_tok,
            "grant_type": "refresh_token",
        })
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"Token refresh failed: {data['error']}")

        new_access = data["access_token"]
        new_expires_in = data.get("expires_in", 3600)

        token.access_token_enc = integration_service.encrypt_token(new_access)
        token.expires_at = datetime.utcnow() + timedelta(seconds=new_expires_in)
        db.commit()

        return new_access


def get_valid_access_token(db: Session, user_id: int) -> str:
    token = get_token_entry(db, user_id)
    if not token:
        raise RuntimeError("Google not connected")

    if datetime.utcnow() >= token.expires_at:
        return refresh_access_token(db, token)

    return get_decoded_token(token)


def _google_get(url: str, access_token: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {access_token}"}
    items: list[dict] = []
    page_token = None
    with httpx.Client(timeout=30) as client:
        while True:
            params: dict[str, Any] = {"maxResults": 100}
            if page_token:
                params["pageToken"] = page_token
            resp = client.get(url, headers=headers, params=params)
            resp.raise_for_status()
            data = resp.json()
            items.extend(data.get("items", []))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
    return items



def fetch_tasks(access_token: str) -> list[dict]:
    lists = _google_get(f"{GOOGLE_TASKS_API}/users/@me/lists", access_token)
    all_tasks: list[dict] = []
    for tl in lists:
        tl_id = tl["id"]
        tl_title = tl.get("title", "Untitled")
        url = f"{GOOGLE_TASKS_API}/lists/{tl_id}/tasks"
        tasks = _google_get(url, access_token)
        for t in tasks:
            t["_list_title"] = tl_title
            t["_list_id"] = tl_id
        all_tasks.extend(tasks)
    return all_tasks


def fetch_calendar_events(access_token: str, days_ahead: int = 30) -> list[dict]:
    now = datetime.utcnow().isoformat() + "Z"
    later = (datetime.utcnow() + timedelta(days=days_ahead)).isoformat() + "Z"
    url = f"{GOOGLE_CALENDAR_API}/calendars/primary/events"
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {
        "timeMin": now,
        "timeMax": later,
        "singleEvents": True,
        "orderBy": "startTime",
        "maxResults": 250,
    }
    items: list[dict] = []
    page_token = None
    with httpx.Client(timeout=30) as client:
        while True:
            p: dict[str, Any] = dict(params)
            if page_token:
                p["pageToken"] = page_token
            resp = client.get(url, headers=headers, params=p)
            resp.raise_for_status()
            data = resp.json()
            items.extend(data.get("items", []))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
    return items


# ── Filtering helpers ──────────────────────────────────────────────────


def _parse_keywords(text: str) -> list[str]:
    return [kw.strip().lower() for kw in text.split(",") if kw.strip()]


def _has_any_keyword(text: str, keywords: list[str]) -> bool:
    lowered = text.lower()
    for kw in keywords:
        if kw in lowered:
            return True
    return False


def _get_event_duration(event: dict) -> Optional[float]:
    start_str = event.get("start", {}).get("dateTime") or event.get("start", {}).get("date", "")
    end_str = event.get("end", {}).get("dateTime") or event.get("end", {}).get("date", "")
    if start_str and end_str:
        try:
            start = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
            return (end - start).total_seconds() / 60
        except ValueError:
            pass
    return None


def _should_sync_event(event: dict, settings: dict) -> bool:
    cal_settings = settings.get("calendar", {})
    if not cal_settings.get("enabled", True):
        return False

    if event.get("recurringEventId"):
        return False

    # Event type filter (default, focusTime, outOfOffice, workingLocation)
    event_type = event.get("eventType", "default")
    allowed_types = _parse_keywords(cal_settings.get("include_event_types", "default"))
    if event_type not in allowed_types:
        return False

    title = (event.get("summary") or "").strip()
    desc = (event.get("description") or "").strip()
    combined = f"{title} {desc}"

    include_kw = _parse_keywords(cal_settings.get("include_keywords", ""))
    exclude_kw = _parse_keywords(cal_settings.get("exclude_keywords", ""))
    min_duration = cal_settings.get("min_duration_minutes", 30)

    # Exclude keywords take priority
    if _has_any_keyword(title, exclude_kw):
        return False

    # Include keywords → always import
    if _has_any_keyword(combined, include_kw):
        return True

    # Has a description AND meets minimum duration → likely substantive
    duration = _get_event_duration(event)
    if desc and (duration is None or duration >= min_duration):
        return True

    return False


def _should_sync_gtask(gtask: dict, settings: dict) -> bool:
    task_settings = settings.get("tasks", {})
    if not task_settings.get("enabled", True):
        return False

    if gtask.get("status") == "completed" and not task_settings.get("include_completed", False):
        return False

    title = (gtask.get("title") or "").strip()
    if not title:
        return False

    due = gtask.get("due", "")
    if not due and not task_settings.get("include_no_due_date", True):
        return False

    return True


# ── Raw-text converters ────────────────────────────────────────────────

def _task_to_raw_text(gtask: dict) -> str:
    title = gtask.get("title", "").strip()
    notes = gtask.get("notes", "").strip()
    due = gtask.get("due", "")
    text = title
    if notes:
        text += f" — {notes}"
    if due:
        try:
            dt = datetime.fromisoformat(due.replace("Z", "+00:00"))
            text += f", due {dt.strftime('%Y-%m-%d')}"
        except ValueError:
            pass
    return text if text else ""


def _event_to_raw_text(event: dict) -> str:
    summary = event.get("summary", "").strip()
    description = event.get("description", "").strip()
    start = event.get("start", {}).get("dateTime") or event.get("start", {}).get("date", "")
    text = summary
    if description:
        text += f" — {description}"
    if start:
        try:
            dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
            text += f", due {dt.strftime('%Y-%m-%d')} at {dt.strftime('%H:%M')}"
        except ValueError:
            text += f", due {start}"
    return text if text else ""


# ── Sync implementations (SRS v1.4 FR-SYN-01: stage into sync_queue_items, NEVER write tasks directly) ──

def _parse_iso_dt_and_date(raw_str: str | None) -> tuple[Optional[datetime], Optional[Any]]:
    if not raw_str:
        return None, None
    s = str(raw_str).strip()
    if not s:
        return None, None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt, dt.date()
    except ValueError:
        try:
            d = datetime.strptime(s[:10], "%Y-%m-%d").date()
            return datetime(d.year, d.month, d.day, 17, 0), d
        except ValueError:
            return None, None


def _sync_tasks(
    db: Session,
    user_id: int,
    access_token: str,
    settings: dict,
    *,
    source_id: Optional[int] = None,
) -> dict:
    skipped = 0
    task_settings = settings.get("tasks", {})
    interest_tags = _parse_keywords(task_settings.get("interest_tag", ""))
    interest_tag_override = ", ".join(interest_tags) if interest_tags else None

    tasks = fetch_tasks(access_token)
    candidates: list[sync_queue_service.QueueCandidate] = []
    for gtask in tasks:
        gid = gtask.get("id")
        if not gid:
            skipped += 1
            continue

        if not _should_sync_gtask(gtask, settings):
            skipped += 1
            continue

        raw = _task_to_raw_text(gtask)
        if not raw:
            skipped += 1
            continue

        list_id = gtask.get("_list_id", "@default")
        dl_dt, dl_date = _parse_iso_dt_and_date(gtask.get("due"))
        candidates.append(sync_queue_service.QueueCandidate(
            provider="google",
            sub_source="google_tasks",
            external_id=f"{list_id}:{gid}",
            title=(gtask.get("title") or "").strip(),
            raw_text=raw,
            deadline_at=dl_dt,
            item_date=dl_date,
            interest_tag=interest_tag_override,
            external_url=gtask.get("selfLink"),
        ))

    staged = sync_queue_service.stage_provider_items(
        db,
        account_id=user_id,
        provider="google",
        candidates=candidates,
        source_id=source_id,
        sub_source="google_tasks",
        reconcile_deleted=True,
    )
    logger.info("Staged Google tasks to sync queue: user=%d %s", user_id, staged)
    return {
        "type": "tasks",
        "new": staged["added"],
        "added": staged["added"],
        "found": staged["found"],
        "pruned": staged["pruned"],
        "skipped": skipped + staged["skipped_dismissed"] + staged["skipped_linked"],
        "total": len(tasks),
    }


def _sync_events(
    db: Session,
    user_id: int,
    access_token: str,
    settings: dict,
    *,
    source_id: Optional[int] = None,
) -> dict:
    skipped = 0
    cal_settings = settings.get("calendar", {})
    interest_tags = _parse_keywords(cal_settings.get("interest_tag", ""))
    interest_tag_override = ", ".join(interest_tags) if interest_tags else None

    events = fetch_calendar_events(access_token)
    candidates: list[sync_queue_service.QueueCandidate] = []
    for event in events:
        eid = event.get("id")
        if not eid:
            skipped += 1
            continue

        if not _should_sync_event(event, settings):
            skipped += 1
            continue

        raw = _event_to_raw_text(event)
        if not raw:
            skipped += 1
            continue

        start_raw = (event.get("start") or {}).get("dateTime") or (event.get("start") or {}).get("date")
        dl_dt, dl_date = _parse_iso_dt_and_date(start_raw)
        candidates.append(sync_queue_service.QueueCandidate(
            provider="google",
            sub_source="google_calendar",
            external_id=str(eid),
            title=(event.get("summary") or "").strip(),
            raw_text=raw,
            deadline_at=dl_dt,
            item_date=dl_date,
            interest_tag=interest_tag_override,
            external_url=event.get("htmlLink"),
        ))

    staged = sync_queue_service.stage_provider_items(
        db,
        account_id=user_id,
        provider="google",
        candidates=candidates,
        source_id=source_id,
        sub_source="google_calendar",
        reconcile_deleted=True,
    )
    logger.info("Staged Google Calendar events to sync queue: user=%d %s", user_id, staged)
    return {
        "type": "events",
        "new": staged["added"],
        "added": staged["added"],
        "found": staged["found"],
        "pruned": staged["pruned"],
        "skipped": skipped + staged["skipped_dismissed"] + staged["skipped_linked"],
        "total": len(events),
    }


def sync_google(db: Session, user_id: int, sync_settings: dict | None = None) -> dict[str, Any]:
    logger.info("Starting Google sync (queue-only, FR-SYN-01) for user %d", user_id)

    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Google not connected"}

    try:
        access_token = get_valid_access_token(db, user_id)
    except Exception as exc:
        return {"success": False, "error": str(exc)}

    settings = dict(token.settings_json or {})
    if sync_settings is None:
        sync_settings = dict(settings.get("sync_settings", DEFAULT_SYNC_SETTINGS))
    else:
        sync_settings = dict(sync_settings)

    task_result = None
    event_result = None

    try:
        task_result = _sync_tasks(db, user_id, access_token, sync_settings, source_id=token.id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 403:
            body = e.response.text[:200]
            task_result = {"error": f"Tasks API returned 403 — the Google Tasks API may not be enabled in your cloud project. Response: {body}"}
        else:
            task_result = {"error": f"Tasks API HTTP {e.response.status_code}: {e.response.text[:200]}"}
    except Exception as e:
        task_result = {"error": f"Tasks sync failed: {e}"}

    try:
        event_result = _sync_events(db, user_id, access_token, sync_settings, source_id=token.id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 403:
            body = e.response.text[:200]
            event_result = {"error": f"Calendar API returned 403 — the Calendar API may not be enabled. Response: {body}"}
        else:
            event_result = {"error": f"Calendar API HTTP {e.response.status_code}: {e.response.text[:200]}"}
    except Exception as e:
        event_result = {"error": f"Events sync failed: {e}"}

    settings["last_sync_at"] = datetime.utcnow().isoformat()
    settings["sync_settings"] = sync_settings
    token.settings_json = settings
    db.commit()

    both_failed = (
        isinstance(task_result, dict) and "error" in task_result
        and isinstance(event_result, dict) and "error" in event_result
    )
    if both_failed:
        err = f"{task_result['error']}; {event_result['error']}"
        logger.warning("Google sync failed for user %d: %s", user_id, err)
        return {
            "success": False,
            "tasks": task_result,
            "events": event_result,
            "synced_at": settings["last_sync_at"],
            "error": err,
        }

    logger.info("Google sync complete: tasks=%s events=%s", task_result, event_result)
    return {
        "success": True,
        "tasks": task_result,
        "events": event_result,
        "synced_at": settings["last_sync_at"],
    }


# ── Two-Way Agent Capabilities (Read / Create / Update Google Tasks & Calendar) ─────────


def _format_rfc3339_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _google_scope_error(exc: httpx.HTTPStatusError) -> str:
    body = exc.response.text[:250]
    if exc.response.status_code == 403 and ("insufficient" in body.lower() or "scope" in body.lower() or "permission" in body.lower()):
        return "Google integration lacks write permissions. Please reconnect Google in Settings -> Integrations."
    return f"Google API HTTP {exc.response.status_code}: {body}"


def list_google_items_for_agent(
    db: Session,
    user_id: int,
    kind: str = "all",
    limit: int = 10,
) -> dict[str, Any]:
    """Query live Google Tasks and Calendar events for the AI agent."""
    access_token = get_valid_access_token(db, user_id)
    out: dict[str, Any] = {"success": True, "tasks": [], "events": []}
    if kind in {"all", "tasks"}:
        try:
            raw_tasks = fetch_tasks(access_token)[:limit]
            out["tasks"] = [
                {
                    "id": f"{t.get('_list_id', '@default')}:{t.get('id')}",
                    "raw_id": t.get("id"),
                    "list_id": t.get("_list_id", "@default"),
                    "list_title": t.get("_list_title", "Tasks"),
                    "title": t.get("title", ""),
                    "status": t.get("status", "needsAction"),
                    "due": t.get("due"),
                    "notes": t.get("notes", ""),
                }
                for t in raw_tasks
            ]
        except httpx.HTTPStatusError as exc:
            out["tasks_error"] = _google_scope_error(exc)
    if kind in {"all", "calendar", "events"}:
        try:
            raw_events = fetch_calendar_events(access_token, days_ahead=14)[:limit]
            out["events"] = [
                {
                    "id": ev.get("id"),
                    "title": ev.get("summary", "(untitled)"),
                    "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date"),
                    "end": (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date"),
                    "html_link": ev.get("htmlLink"),
                }
                for ev in raw_events
            ]
        except httpx.HTTPStatusError as exc:
            out["events_error"] = _google_scope_error(exc)
    return out


def create_google_task(
    db: Session,
    user_id: int,
    title: str,
    due_iso: Optional[str] = None,
    notes: Optional[str] = None,
    list_id: str = "@default",
) -> dict[str, Any]:
    """Create a task in Google Tasks (or primary list if @default)."""
    access_token = get_valid_access_token(db, user_id)
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    body: dict[str, Any] = {"title": title}
    if notes:
        body["notes"] = notes
    due_rfc = _format_rfc3339_date(due_iso)
    if due_rfc:
        body["due"] = due_rfc

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(f"{GOOGLE_TASKS_API}/lists/{list_id}/tasks", headers=headers, json=body)
            resp.raise_for_status()
            created = resp.json()
        return {
            "success": True,
            "provider": "google_tasks",
            "external_id": f"{list_id}:{created.get('id')}",
            "title": created.get("title", title),
            "due": created.get("due"),
            "external_url": created.get("selfLink"),
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}


def update_google_task(
    db: Session,
    user_id: int,
    external_id: str,
    title: Optional[str] = None,
    due_iso: Optional[str] = None,
    notes: Optional[str] = None,
    completed: Optional[bool] = None,
) -> dict[str, Any]:
    """Update or complete an existing Google Task."""
    access_token = get_valid_access_token(db, user_id)
    if ":" in external_id:
        list_id, task_id = external_id.split(":", 1)
    else:
        list_id, task_id = "@default", external_id

    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    patch: dict[str, Any] = {}
    if title is not None:
        patch["title"] = title
    if notes is not None:
        patch["notes"] = notes
    due_rfc = _format_rfc3339_date(due_iso)
    if due_rfc:
        patch["due"] = due_rfc
    if completed is True:
        patch["status"] = "completed"
        patch["completed"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif completed is False:
        patch["status"] = "needsAction"
        patch["completed"] = None

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.patch(f"{GOOGLE_TASKS_API}/lists/{list_id}/tasks/{task_id}", headers=headers, json=patch)
            resp.raise_for_status()
            updated = resp.json()
        return {
            "success": True,
            "provider": "google_tasks",
            "external_id": f"{list_id}:{updated.get('id', task_id)}",
            "title": updated.get("title"),
            "status": updated.get("status"),
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}


def create_google_calendar_event(
    db: Session,
    user_id: int,
    title: str,
    start_iso: Optional[str] = None,
    duration_minutes: int = 60,
    description: Optional[str] = None,
) -> dict[str, Any]:
    """Create a scheduled focus/task event on the user's primary Google Calendar."""
    access_token = get_valid_access_token(db, user_id)
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    try:
        start_dt = datetime.fromisoformat(str(start_iso).replace("Z", "+00:00")) if start_iso else (datetime.now(timezone.utc) + timedelta(hours=1))
    except ValueError:
        start_dt = datetime.now(timezone.utc) + timedelta(hours=1)
    if start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=timezone.utc)
    end_dt = start_dt + timedelta(minutes=max(15, int(duration_minutes or 60)))

    body: dict[str, Any] = {
        "summary": title,
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()},
    }
    if description:
        body["description"] = description

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(f"{GOOGLE_CALENDAR_API}/calendars/primary/events", headers=headers, json=body)
            resp.raise_for_status()
            created = resp.json()
        return {
            "success": True,
            "provider": "google_calendar",
            "external_id": created.get("id"),
            "title": created.get("summary", title),
            "external_url": created.get("htmlLink"),
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}


def update_google_calendar_event(
    db: Session,
    user_id: int,
    event_id: str,
    title: Optional[str] = None,
    start_iso: Optional[str] = None,
    duration_minutes: int = 60,
    description: Optional[str] = None,
) -> dict[str, Any]:
    """Patch an existing Google Calendar event summary, notes, or time window."""
    access_token = get_valid_access_token(db, user_id)
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    patch: dict[str, Any] = {}
    if title is not None:
        patch["summary"] = title
    if description is not None:
        patch["description"] = description
    if start_iso:
        try:
            start_dt = datetime.fromisoformat(str(start_iso).replace("Z", "+00:00"))
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
            end_dt = start_dt + timedelta(minutes=max(15, int(duration_minutes or 60)))
            patch["start"] = {"dateTime": start_dt.isoformat()}
            patch["end"] = {"dateTime": end_dt.isoformat()}
        except ValueError:
            pass

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.patch(f"{GOOGLE_CALENDAR_API}/calendars/primary/events/{event_id}", headers=headers, json=patch)
            resp.raise_for_status()
            updated = resp.json()
        return {
            "success": True,
            "provider": "google_calendar",
            "external_id": updated.get("id", event_id),
            "title": updated.get("summary"),
            "external_url": updated.get("htmlLink"),
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}


def delete_google_task(
    db: Session,
    user_id: int,
    external_id: str,
) -> dict[str, Any]:
    """Delete an existing Google Task (FR-TSK-08 / AC-TSK-06: chat-confirmed deletion)."""
    access_token = get_valid_access_token(db, user_id)
    if ":" in external_id:
        list_id, task_id = external_id.split(":", 1)
    else:
        list_id, task_id = "@default", external_id

    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        with httpx.Client(timeout=20) as client:
            resp = client.delete(f"{GOOGLE_TASKS_API}/lists/{list_id}/tasks/{task_id}", headers=headers)
            if resp.status_code not in (200, 204, 404):
                resp.raise_for_status()
        return {
            "success": True,
            "provider": "google",
            "external_id": f"{list_id}:{task_id}",
            "deleted": True,
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}


def delete_google_calendar_event(
    db: Session,
    user_id: int,
    event_id: str,
) -> dict[str, Any]:
    """Delete an existing Google Calendar event (FR-TSK-08 / AC-TSK-06)."""
    access_token = get_valid_access_token(db, user_id)
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        with httpx.Client(timeout=20) as client:
            resp = client.delete(f"{GOOGLE_CALENDAR_API}/calendars/primary/events/{event_id}", headers=headers)
            if resp.status_code not in (200, 204, 404):
                resp.raise_for_status()
        return {
            "success": True,
            "provider": "google",
            "external_id": event_id,
            "deleted": True,
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": _google_scope_error(exc)}
