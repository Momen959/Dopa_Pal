"""
Notion Sync Service

Polls a user-configured Notion database, maps custom properties to internal
task fields via a dynamic property mapping schema, and ingests new/updated pages
through the dopaPal AI ingestion pipeline.

Design principles:
  - Dynamic property mapping — decoupled from any hardcoded DB layout.
  - Failure-neutral — a single bad row never aborts the full sync.
  - Incremental sync via ``last_edited_time`` filter when ``last_synced_at`` is set.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from app.models.integration import IntegrationToken
from app.services import integration_service, sync_queue_service

logger = logging.getLogger(__name__)

NOTION_API_VERSION = "2022-06-28"
NOTION_QUERY_URL = "https://api.notion.com/v1/databases/{database_id}/query"
SYNC_INTERVAL_MINUTES = 15

DEFAULT_NOTION_SETTINGS: dict[str, Any] = {
    "notion_database_id": "",
    "last_synced_at": None,
    "property_mapping": {
        "title": "Name",
        "deadline": "Due Date",
        "interest_tag": "Tags",
    },
    "status_field": "",
    "sync_filters": {
        "ignore_completed": True,
        "completed_status_value": "Done",
    },
    "synced_page_ids": [],
}


# ---------------------------------------------------------------------------
# Token retrieval & validation
# ---------------------------------------------------------------------------


def get_token_entry(
    db: Session,
    user_id: int,
    provider: str = "notion",
) -> IntegrationToken | None:
    return (
        db.query(IntegrationToken)
        .filter(
            IntegrationToken.user_id == user_id,
            IntegrationToken.provider == provider,
        )
        .first()
    )


def get_decoded_token(token: IntegrationToken) -> str:
    return integration_service.decrypt_token(token.access_token_enc)


def validate_notion_token(db: Session, user_id: int) -> str:
    """Return a valid (decoded) Notion token or raise ``RuntimeError``.

    Notion integration tokens (API keys) are static and do not expire, so
    we only check that the record exists.
    """
    token = get_token_entry(db, user_id)
    if not token:
        raise RuntimeError("Notion integration not found for user")

    return get_decoded_token(token)


# ---------------------------------------------------------------------------
# Settings helpers
# ---------------------------------------------------------------------------


def _merge_notion_settings(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Deep-merge stored settings over defaults."""
    merged: dict[str, Any] = {
        "notion_database_id": "",
        "last_synced_at": None,
        "property_mapping": dict(DEFAULT_NOTION_SETTINGS["property_mapping"]),
        "status_field": DEFAULT_NOTION_SETTINGS["status_field"],
        "sync_filters": dict(DEFAULT_NOTION_SETTINGS["sync_filters"]),
        "synced_page_ids": [],
    }

    if not stored:
        return merged

    for scalar_key in ("notion_database_id", "last_synced_at", "status_field"):
        if scalar_key in stored:
            merged[scalar_key] = stored[scalar_key]

    for nested_key in ("property_mapping", "sync_filters"):
        if nested_key in stored and isinstance(stored[nested_key], dict):
            merged[nested_key].update(stored[nested_key])

    if "synced_page_ids" in stored and isinstance(stored["synced_page_ids"], list):
        merged["synced_page_ids"] = list(stored["synced_page_ids"])

    return merged


# ---------------------------------------------------------------------------
# Notion database query  (httpx.AsyncClient)
# ---------------------------------------------------------------------------

NOTION_SEARCH_URL = "https://api.notion.com/v1/search"
NOTION_DATABASE_URL = "https://api.notion.com/v1/databases/{database_id}"


async def fetch_database_schema(
    access_token: str, database_id: str
) -> dict[str, Any]:
    """Fetch a Notion database's property schema via ``GET /databases/{id}``.

    Returns the full database object — specifically the ``properties`` dict
    where each key is a column name and the value includes ``type`` and
    the type-specific options (e.g. ``status.options``, ``select.options``).
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
    }
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            NOTION_DATABASE_URL.format(database_id=database_id),
            headers=headers,
        )
        resp.raise_for_status()
        return resp.json()


async def fetch_accessible_databases(access_token: str) -> list[dict[str, Any]]:
    """Return all databases the integration token can access.

    Each result includes ``id`` and ``title`` (plain text).
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "filter": {"value": "database", "property": "object"},
        "page_size": 50,
    }
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            resp = await client.post(NOTION_SEARCH_URL, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("results", []))
            next_cursor = data.get("next_cursor")
            if not next_cursor or not data.get("has_more", False):
                break
            body["start_cursor"] = next_cursor
    return results


def _db_title(db: dict[str, Any]) -> str:
    """Extract the plain-text title from a Notion database object."""
    titles = db.get("title", [])
    if isinstance(titles, list):
        return "".join(t.get("plain_text", "") for t in titles if isinstance(t, dict)).strip()
    return "Untitled"


async def _query_notion_database(
    access_token: str,
    database_id: str,
    last_synced_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Fetch pages from a Notion database via ``POST …/query``.

    Supports incremental sync via ``last_edited_time`` filter when
    ``last_synced_at`` is populated.
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }

    body: dict[str, Any] = {"page_size": 100}

    if last_synced_at is not None:
        body["filter"] = {
            "timestamp": "last_edited_time",
            "last_edited_time": {
                "after": last_synced_at.isoformat(),
            },
        }

    results: list[dict[str, Any]] = []
    url = NOTION_QUERY_URL.format(database_id=database_id)

    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("results", []))

            next_cursor = data.get("next_cursor")
            if not next_cursor or not data.get("has_more", False):
                break
            body["start_cursor"] = next_cursor

    return results


# ---------------------------------------------------------------------------
# Robust nested-object parsers
# ---------------------------------------------------------------------------


def _extract_rich_text(prop: dict[str, Any]) -> str:
    """Safely concatenate ``plain_text`` from any rich-text-ish property.

    Works for both ``type: "title"`` and ``type: "rich_text"`` properties.
    Returns empty string on any failure.
    """
    try:
        prop_type = prop.get("type", "")
        if prop_type in ("title", "rich_text"):
            segments = prop.get(prop_type, [])
        else:
            # Fallback: try both keys
            segments = prop.get("title") or prop.get("rich_text") or []
        if not isinstance(segments, list):
            return ""
        return "".join(
            s.get("plain_text", "") for s in segments if isinstance(s, dict)
        ).strip()
    except Exception:
        logger.warning("Failed to extract rich text from property", exc_info=True)
        return ""


def _parse_title_prop(prop: dict[str, Any]) -> str:
    """Extract plain text from a Notion title or rich_text property."""
    return _extract_rich_text(prop)


def _parse_date_prop(prop: dict[str, Any]) -> datetime | None:
    """Extract a datetime from a Notion date property.

    Prioritises ``end`` (final deadline) over ``start``.
    Returns ``None`` when the property is ``null`` or unparseable.
    """
    try:
        date_obj = prop.get("date")
        if not isinstance(date_obj, dict):
            return None

        iso = date_obj.get("end") or date_obj.get("start")
        if not iso or not isinstance(iso, str):
            return None

        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError, KeyError):
        logger.warning("Failed to parse Notion date property", exc_info=True)
        return None


def _parse_select_prop(prop: dict[str, Any]) -> str | None:
    """Extract the string value from a Notion select / status / multi-select.

    Gracefully handles all three types without the caller needing to branch.
    """
    try:
        # Single select or status
        for key in ("status", "select"):
            obj = prop.get(key)
            if isinstance(obj, dict):
                name = obj.get("name")
                if isinstance(name, str) and name.strip():
                    return name.strip()

        # Multi-select
        multi = prop.get("multi_select")
        if isinstance(multi, list):
            names = [
                item.get("name", "").strip()
                for item in multi
                if isinstance(item, dict) and item.get("name")
            ]
            if names:
                return ", ".join(names)

        return None
    except Exception:
        logger.warning("Failed to parse Notion select/status property", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Row-level extraction
# ---------------------------------------------------------------------------


def _extract_task_data(
    page: dict[str, Any],
    property_mapping: dict[str, str],
) -> dict[str, Any] | None:
    """Map a Notion page's user-defined properties to an internal task dict.

    Returns ``None`` when the title cannot be resolved — the row is
    silently skipped (failure-neutral).
    """
    try:
        props = page.get("properties", {})
        if not isinstance(props, dict):
            return None
    except Exception:
        logger.warning("Failed to extract properties from Notion page", exc_info=True)
        return None

    title_col = property_mapping.get("title", "Name")
    deadline_col = property_mapping.get("deadline", "Due Date")
    tag_col = property_mapping.get("interest_tag", "Tags")

    # ── Title (required) ──────────────────────────────────────────────
    title_prop = props.get(title_col, {})
    title = _parse_title_prop(title_prop)
    if not title:
        logger.info("Skipping Notion page with empty title (id=%s)", page.get("id"))
        return None

    # ── Deadline (Rule #5 / FR-SYN-07: NEVER invent an automatic +7 day deadline) ──
    deadline_prop = props.get(deadline_col, {})
    deadline = _parse_date_prop(deadline_prop)

    # ── Interest tag ─────────────────────────────────────────────────
    tag_prop = props.get(tag_col, {})
    interest_tag = _parse_select_prop(tag_prop)

    return {
        "notion_page_id": page.get("id"),
        "title": title,
        "deadline": deadline,
        "interest_tag": interest_tag,
    }


def _should_skip_completed(
    page: dict[str, Any],
    sync_filters: dict[str, Any],
    status_field: str = "",
) -> bool:
    """Check whether a page should be skipped because it is completed."""
    if not sync_filters.get("ignore_completed", True):
        return False

    completed_value = sync_filters.get("completed_status_value", "Done")
    if not completed_value:
        return False

    try:
        props = page.get("properties", {})
        if not isinstance(props, dict):
            return False

        targets: list[tuple[str, Any]] = []
        if status_field:
            prop_value = props.get(status_field)
            if isinstance(prop_value, dict):
                targets.append((status_field, prop_value))
        else:
            targets = list(props.items())

        for _prop_name, prop_value in targets:
            if not isinstance(prop_value, dict):
                continue
            prop_type = prop_value.get("type", "")

            if prop_type in ("status", "select"):
                obj = prop_value.get(prop_type)
                if isinstance(obj, dict):
                    name = obj.get("name", "")
                    if isinstance(name, str) and name.strip().lower() == completed_value.strip().lower():
                        return True

            if prop_type == "multi_select":
                items = prop_value.get("multi_select", [])
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            name = item.get("name", "")
                            if isinstance(name, str) and name.strip().lower() == completed_value.strip().lower():
                                return True

            if prop_type == "checkbox":
                if prop_value.get("checkbox") is True:
                    return True
    except Exception:
        logger.warning("Error evaluating page completion status", exc_info=True)

    return False


# ---------------------------------------------------------------------------
# Sync orchestration
# ---------------------------------------------------------------------------


async def sync_notion(
    db: Session,
    user_id: int,
    notion_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Full Notion sync cycle.

    Steps
    -----
    1. Validate the integration token.
    2. Load / merge settings (database ID, property mapping, filters).
    3. Query the Notion database (incremental when ``last_synced_at`` is set).
    4. For each page: dedup, filter completion status, extract task data,
       and ingest through the dopaPal AI pipeline.
    5. Persist updated settings (synced page IDs, last_synced_at).

    Failure-neutral: individual page errors are logged and never abort the
    full sync. API-level errors (auth, HTTP 4xx/5xx) short-circuit cleanly.
    """
    logger.info("Starting Notion sync for user %d", user_id)

    # 1. Validate
    try:
        access_token = validate_notion_token(db, user_id)
    except RuntimeError as e:
        return {"success": False, "error": str(e)}

    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Notion integration not found"}

    # 2. Settings
    settings = _merge_notion_settings(token.settings_json)
    if notion_settings:
        settings.update(notion_settings)

    database_id = settings.get("notion_database_id", "")
    if not database_id:
        return {"success": False, "error": "Notion database ID not configured in settings"}

    property_mapping = settings.get("property_mapping", {})
    sync_filters = settings.get("sync_filters", {})

    # 3. Query full active Notion database snapshot so items deleted/archived at source
    #    leave the sync queue on the next run with zero ghosts (FR-SYN-09).
    try:
        pages = await _query_notion_database(
            access_token=access_token,
            database_id=database_id,
            last_synced_at=None,
        )
    except httpx.HTTPStatusError as e:
        snippet = e.response.text[:300]
        return {
            "success": False,
            "error": f"Notion API HTTP {e.response.status_code}: {snippet}",
        }
    except httpx.RequestError as e:
        return {"success": False, "error": f"Notion API request failed: {e}"}

    logger.info("Fetched %d Notion page(s) for user %d", len(pages), user_id)

    # 4. Stage active pages into `sync_queue_items` (NEVER write directly to `tasks` — FR-SYN-01)
    skipped_completed = 0
    skipped_no_title = 0
    failed = 0
    candidates: list[sync_queue_service.QueueCandidate] = []

    for page in pages:
        page_id = str(page.get("id") or "").strip()
        if not page_id:
            continue

        # Skip archived/trashed pages if returned by API
        if page.get("archived") or page.get("in_trash"):
            continue

        # Completion filter
        if _should_skip_completed(page, sync_filters, status_field=settings.get("status_field", "")):
            skipped_completed += 1
            continue

        # Extract
        task_data = _extract_task_data(page, property_mapping)
        if task_data is None:
            skipped_no_title += 1
            continue

        raw_text = task_data["title"]
        if task_data["interest_tag"]:
            raw_text += f" [{task_data['interest_tag']}]"

        dl = task_data.get("deadline")
        dl_naive = (
            dl.astimezone(timezone.utc).replace(tzinfo=None)
            if isinstance(dl, datetime) and dl.tzinfo is not None
            else dl
        )
        candidates.append(sync_queue_service.QueueCandidate(
            provider="notion",
            sub_source="notion",
            external_id=page_id,
            title=task_data["title"],
            raw_text=raw_text,
            deadline_at=dl_naive,
            item_date=dl_naive.date() if isinstance(dl_naive, datetime) else None,
            interest_tag=task_data.get("interest_tag"),
            external_url=page.get("url"),
        ))

    staged = sync_queue_service.stage_provider_items(
        db,
        account_id=user_id,
        provider="notion",
        candidates=candidates,
        source_id=token.id,
        sub_source="notion",
        reconcile_deleted=True,
    )

    # 5. Persist timestamp
    settings["last_synced_at"] = datetime.utcnow().isoformat()
    token.settings_json = settings
    db.commit()

    result: dict[str, Any] = {
        "success": True,
        "pages_fetched": len(pages),
        "found": staged["found"],
        "new": staged["added"],
        "added": staged["added"],
        "pruned": staged["pruned"],
        "skipped_duplicate": staged["skipped_dismissed"] + staged["skipped_linked"],
        "skipped_completed": skipped_completed,
        "skipped_no_title": skipped_no_title,
        "failed": failed,
        "synced_at": settings["last_synced_at"],
    }

    logger.info("Notion sync complete (staged to queue) for user %d: %s", user_id, result)
    return result


# ---------------------------------------------------------------------------
# Two-Way Agent Capabilities (List / Create / Update Notion Pages)
# ---------------------------------------------------------------------------

NOTION_PAGES_URL = "https://api.notion.com/v1/pages"
NOTION_PAGE_URL = "https://api.notion.com/v1/pages/{page_id}"


def _build_notion_properties_payload(
    schema_props: dict[str, Any],
    property_mapping: dict[str, str],
    status_field: str = "",
    completed_status_value: str = "Done",
    title: Optional[str] = None,
    due_iso: Optional[str] = None,
    tag: Optional[str] = None,
    completed: Optional[bool] = None,
) -> dict[str, Any]:
    """Translate high-level task attributes into typed Notion property payloads."""
    props: dict[str, Any] = {}
    title_col = property_mapping.get("title", "Name")
    deadline_col = property_mapping.get("deadline", "Due Date")
    tag_col = property_mapping.get("interest_tag", "Tags")

    # Fallback: locate the real title column from schema if mapped column doesn't exist
    if title is not None:
        resolved_title_col = title_col
        if schema_props and resolved_title_col not in schema_props:
            for col_name, meta in schema_props.items():
                if isinstance(meta, dict) and meta.get("type") == "title":
                    resolved_title_col = col_name
                    break
        props[resolved_title_col] = {
            "title": [{"type": "text", "text": {"content": title[:2000]}}]
        }

    if due_iso is not None and (not schema_props or deadline_col in schema_props):
        date_part = str(due_iso).strip()[:10]
        props[deadline_col] = {"date": {"start": date_part} if date_part else None}

    if tag is not None and (not schema_props or tag_col in schema_props):
        col_type = (schema_props.get(tag_col) or {}).get("type", "select")
        if col_type == "multi_select":
            tags = [t.strip() for t in tag.split(",") if t.strip()]
            props[tag_col] = {"multi_select": [{"name": t} for t in tags]}
        elif col_type == "select":
            props[tag_col] = {"select": {"name": tag.strip()}}
        elif col_type == "rich_text":
            props[tag_col] = {"rich_text": [{"type": "text", "text": {"content": tag.strip()}}]}

    if completed is not None:
        target_status_col = status_field
        if not target_status_col and schema_props:
            for col_name, meta in schema_props.items():
                if isinstance(meta, dict) and meta.get("type") in {"status", "checkbox"}:
                    target_status_col = col_name
                    break
        if target_status_col:
            col_meta = schema_props.get(target_status_col) or {}
            col_type = col_meta.get("type", "status")
            if col_type == "checkbox":
                props[target_status_col] = {"checkbox": bool(completed)}
            elif col_type in {"status", "select"}:
                target_val = completed_status_value if completed else "In Progress"
                props[target_status_col] = {col_type: {"name": target_val}}

    return props


async def list_notion_pages_for_agent(
    db: Session,
    user_id: int,
    limit: int = 10,
) -> dict[str, Any]:
    """Query the user's configured Notion database live for the AI agent."""
    try:
        access_token = validate_notion_token(db, user_id)
    except RuntimeError as exc:
        return {"success": False, "error": str(exc)}

    token = get_token_entry(db, user_id)
    settings = _merge_notion_settings(token.settings_json if token else None)
    database_id = settings.get("notion_database_id", "")
    if not database_id:
        return {"success": False, "error": "Notion database ID not configured in settings"}

    try:
        pages = await _query_notion_database(access_token, database_id)
        mapping = settings.get("property_mapping", {})
        items = []
        for p in pages[:limit]:
            data = _extract_task_data(p, mapping)
            if data:
                items.append({
                    "id": p.get("id"),
                    "title": data["title"],
                    "deadline": data["deadline"].isoformat() if data.get("deadline") else None,
                    "interest_tag": data.get("interest_tag"),
                    "url": p.get("url"),
                })
        return {"success": True, "database_id": database_id, "items": items}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": f"Notion API HTTP {exc.response.status_code}: {exc.response.text[:250]}"}


async def create_notion_page(
    db: Session,
    user_id: int,
    title: str,
    due_iso: Optional[str] = None,
    tag: Optional[str] = None,
) -> dict[str, Any]:
    """Create a new task page inside the user's configured Notion database."""
    try:
        access_token = validate_notion_token(db, user_id)
    except RuntimeError as exc:
        return {"success": False, "error": str(exc)}

    token = get_token_entry(db, user_id)
    settings = _merge_notion_settings(token.settings_json if token else None)
    database_id = settings.get("notion_database_id", "")
    if not database_id:
        return {"success": False, "error": "Notion database ID not configured in settings"}

    schema_props: dict[str, Any] = {}
    try:
        schema = await fetch_database_schema(access_token, database_id)
        schema_props = schema.get("properties", {}) or {}
    except Exception:
        pass

    props = _build_notion_properties_payload(
        schema_props=schema_props,
        property_mapping=settings.get("property_mapping", {}),
        status_field=settings.get("status_field", ""),
        completed_status_value=(settings.get("sync_filters") or {}).get("completed_status_value", "Done"),
        title=title,
        due_iso=due_iso,
        tag=tag,
    )
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                NOTION_PAGES_URL,
                headers=headers,
                json={"parent": {"database_id": database_id}, "properties": props},
            )
            resp.raise_for_status()
            created = resp.json()
        return {
            "success": True,
            "provider": "notion",
            "external_id": created.get("id"),
            "external_url": created.get("url"),
            "title": title,
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": f"Notion API HTTP {exc.response.status_code}: {exc.response.text[:250]}"}


async def update_notion_page(
    db: Session,
    user_id: int,
    page_id: str,
    title: Optional[str] = None,
    due_iso: Optional[str] = None,
    tag: Optional[str] = None,
    completed: Optional[bool] = None,
) -> dict[str, Any]:
    """Update properties or completion state of an existing Notion database page."""
    try:
        access_token = validate_notion_token(db, user_id)
    except RuntimeError as exc:
        return {"success": False, "error": str(exc)}

    token = get_token_entry(db, user_id)
    settings = _merge_notion_settings(token.settings_json if token else None)
    database_id = settings.get("notion_database_id", "")

    schema_props: dict[str, Any] = {}
    if database_id:
        try:
            schema = await fetch_database_schema(access_token, database_id)
            schema_props = schema.get("properties", {}) or {}
        except Exception:
            pass

    props = _build_notion_properties_payload(
        schema_props=schema_props,
        property_mapping=settings.get("property_mapping", {}),
        status_field=settings.get("status_field", ""),
        completed_status_value=(settings.get("sync_filters") or {}).get("completed_status_value", "Done"),
        title=title,
        due_iso=due_iso,
        tag=tag,
        completed=completed,
    )
    if not props:
        return {"success": False, "error": "No matching Notion properties to update"}

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.patch(
                NOTION_PAGE_URL.format(page_id=page_id),
                headers=headers,
                json={"properties": props},
            )
            resp.raise_for_status()
            updated = resp.json()
        return {
            "success": True,
            "provider": "notion",
            "external_id": updated.get("id", page_id),
            "external_url": updated.get("url"),
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": f"Notion API HTTP {exc.response.status_code}: {exc.response.text[:250]}"}


async def archive_notion_page(
    db: Session,
    user_id: int,
    page_id: str,
) -> dict[str, Any]:
    """Archive (delete) an existing Notion page (FR-TSK-08 / AC-TSK-06: chat-confirmed deletion)."""
    try:
        access_token = validate_notion_token(db, user_id)
    except RuntimeError as exc:
        return {"success": False, "error": str(exc)}

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.patch(
                NOTION_PAGE_URL.format(page_id=page_id),
                headers=headers,
                json={"archived": True},
            )
            resp.raise_for_status()
        return {
            "success": True,
            "provider": "notion",
            "external_id": page_id,
            "deleted": True,
        }
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": f"Notion API HTTP {exc.response.status_code}: {exc.response.text[:250]}"}
