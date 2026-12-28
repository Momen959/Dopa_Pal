"""
Jira sync service — fetches unresolved issues via the Jira Cloud REST API.

Supports two auth modes:
  - Basic Auth (email + API token) via manual token entry
  - OAuth 2.0 (Bearer token + cloud ID) via Atlassian OAuth popup
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.models.integration import IntegrationToken
from app.services import integration_service, sync_queue_service
from app.services.ai.schemas import SourceType

logger = logging.getLogger(__name__)

JIRA_API_VERSION = "3"
DEFAULT_JIRA_SETTINGS: dict[str, Any] = {
    "jira_instance_url": "",
    "jira_email": "",
    "jira_cloud_id": "",
    "jira_project_key": "",
    "jql_filter": "assignee = currentUser() AND resolution = Unresolved",
    "property_mapping": {
        "summary": "Summary",
        "duedate": "Due Date",
        "priority": "Priority",
    },
    "sync_filters": {
        "ignore_resolved": True,
        "resolved_statuses": ["Done", "Closed", "Resolved"],
        "include_statuses": [],
        "exclude_statuses": [],
    },
    "synced_issue_ids": [],
    "last_synced_at": None,
}


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------


def get_token_entry(
    db: Session,
    user_id: int,
    provider: str = "jira",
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


def _read_settings(token: IntegrationToken) -> dict[str, Any]:
    stored = token.settings_json or {}
    merged: dict[str, Any] = dict(DEFAULT_JIRA_SETTINGS)
    for k in DEFAULT_JIRA_SETTINGS:
        if k in stored:
            if isinstance(DEFAULT_JIRA_SETTINGS[k], dict) and isinstance(stored[k], dict):
                merged[k] = {**DEFAULT_JIRA_SETTINGS[k], **stored[k]}
            else:
                merged[k] = stored[k]
    return merged


# ---------------------------------------------------------------------------
# Jira REST API helpers
# ---------------------------------------------------------------------------


def _auth_headers(
    access_token: str,
    email: str | None = None,
    cloud_id: str | None = None,
) -> dict[str, str]:
    """Return auth headers — Bearer (OAuth) or Basic (API token).

    When ``cloud_id`` is present, OAuth mode is used.
    """
    headers = {"Accept": "application/json"}
    if cloud_id:
        headers["Authorization"] = f"Bearer {access_token}"
    else:
        raw = f"{email or ''}:{access_token}"
        encoded = base64.b64encode(raw.encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    return headers


def _api_base(
    instance_url: str,
    cloud_id: str | None = None,
) -> str:
    """Return the Jira REST API base URL.

    OAuth mode uses the cloud ID endpoint:
      https://api.atlassian.com/ex/jira/{cloudId}/rest/api/3/

    Basic auth mode uses the instance URL directly:
      https://{instance}.atlassian.net/rest/api/3/
    """
    if cloud_id:
        return f"https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/{JIRA_API_VERSION}"
    return f"{instance_url.rstrip('/')}/rest/api/{JIRA_API_VERSION}"


async def validate_jira_credentials(
    instance_url: str,
    email: str,
    api_token: str,
    cloud_id: str | None = None,
) -> bool:
    """Test credentials by calling ``/rest/api/3/myself``."""
    base = _api_base(instance_url, cloud_id)
    url = f"{base}/myself"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(url, headers=_auth_headers(api_token, email, cloud_id))
            return resp.status_code == 200
    except httpx.RequestError:
        return False


async def fetch_jira_issues(
    access_token: str,
    jql: str,
    instance_url: str,
    email: str | None = None,
    cloud_id: str | None = None,
    max_results: int = 100,
    last_synced_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Fetch issues matching the given JQL via ``POST /rest/api/3/search``.

    Supports incremental sync by appending an ``updated >= …`` clause.
    """
    if last_synced_at:
        ts = last_synced_at.strftime("%Y-%m-%d %H:%M")
        jql = f"{jql} AND updated >= '{ts}'"

    body = {
        "jql": jql,
        "maxResults": max_results,
        "fields": [
            "summary",
            "duedate",
            "priority",
            "status",
            "issuetype",
            "labels",
            "assignee",
            "updated",
            "created",
        ],
        "fieldsByKeys": False,
    }

    base = _api_base(instance_url, cloud_id)
    url = f"{base}/search"
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            resp = await client.post(
                url,
                headers={
                    **_auth_headers(access_token, email, cloud_id),
                    "Content-Type": "application/json",
                },
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
            issues = data.get("issues", [])
            results.extend(issues)

            if len(results) >= data.get("total", 0) or not issues:
                break

            body["startAt"] = len(results)

    return results


# ---------------------------------------------------------------------------
# Issue field extractors
# ---------------------------------------------------------------------------


def _extract_issue_data(
    issue: dict[str, Any],
    settings: dict[str, Any],
) -> dict[str, Any] | None:
    """Map a Jira issue's fields to an internal task dict.

    Returns ``None`` when the title cannot be resolved.
    """
    fields = issue.get("fields", {}) or {}
    summary = fields.get("summary", "")

    if not summary:
        logger.info("Skipping Jira issue with empty summary (id=%s)", issue.get("id"))
        return None

    # Deadline (Rule #5 / FR-SYN-07: NEVER invent an automatic +7 day deadline)
    deadline_str = fields.get("duedate")
    deadline: datetime | None = None
    if deadline_str:
        try:
            dt = datetime.fromisoformat(deadline_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            deadline = dt
        except (ValueError, TypeError):
            pass

    # Priority → interest tag
    priority = fields.get("priority", {}) or {}
    priority_name = priority.get("name", "") if isinstance(priority, dict) else ""

    # Labels
    labels = fields.get("labels", []) or []
    label_str = ", ".join(labels) if labels else ""

    # Interest tag from priority or labels
    interest_tag = priority_name or label_str or (fields.get("issuetype", {}) or {}).get("name", "")

    # Status
    status = fields.get("status", {}) or {}
    status_name = status.get("name", "") if isinstance(status, dict) else ""

    return {
        "issue_id": issue.get("id"),
        "issue_key": issue.get("key"),
        "title": summary,
        "deadline": deadline,
        "interest_tag": interest_tag,
        "status": status_name,
    }


def _is_resolved(status_name: str, sync_filters: dict[str, Any]) -> bool:
    """Check if a status name counts as 'resolved'."""
    ignore_resolved = sync_filters.get(
        "ignore_resolved",
        sync_filters.get("resolved_filter", True),
    )
    if not ignore_resolved:
        return False
    resolved = sync_filters.get("resolved_statuses", ["Done", "Closed", "Resolved"])
    return status_name.strip().lower() in (s.strip().lower() for s in resolved)


def _is_excluded(status_name: str, sync_filters: dict[str, Any]) -> bool:
    """Check if a status is explicitly excluded."""
    excluded = sync_filters.get("exclude_statuses", [])
    return status_name.strip().lower() in (s.strip().lower() for s in excluded)


def _is_included(status_name: str, sync_filters: dict[str, Any]) -> bool:
    """Check if a status passes the include filter (if set)."""
    included = sync_filters.get("include_statuses", [])
    if not included:
        return True
    return status_name.strip().lower() in (s.strip().lower() for s in included)


# ---------------------------------------------------------------------------
# Sync orchestration
# ---------------------------------------------------------------------------


async def sync_jira(
    db: Session,
    user_id: int,
    override_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Full Jira sync cycle."""
    logger.info("Starting Jira sync for user %d", user_id)

    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Jira integration not found"}

    settings = _read_settings(token)
    if override_settings:
        settings.update(override_settings)

    instance_url = settings.get("jira_instance_url", "")
    cloud_id = settings.get("jira_cloud_id")
    email = settings.get("jira_email", "")
    access_token = get_decoded_token(token)

    if not instance_url and not cloud_id:
        return {"success": False, "error": "Jira instance URL not configured"}

    jql = settings.get("jql_filter", "assignee = currentUser() AND resolution = Unresolved")
    if settings.get("jira_project_key"):
        jql = f"project = {settings['jira_project_key']} AND {jql}"

    sync_filters = settings.get("sync_filters", {})

    # Fetch full open JQL snapshot so issues deleted or resolved at source leave the
    # sync queue on the next run with zero ghosts (FR-SYN-09).
    try:
        issues = await fetch_jira_issues(
            access_token=access_token,
            jql=jql,
            instance_url=instance_url,
            email=email if not cloud_id else None,
            cloud_id=cloud_id,
            last_synced_at=None,
        )
    except httpx.HTTPStatusError as e:
        snippet = e.response.text[:300]
        return {
            "success": False,
            "error": f"Jira API HTTP {e.response.status_code}: {snippet}",
        }
    except httpx.RequestError as e:
        return {"success": False, "error": f"Jira API request failed: {e}"}

    logger.info("Fetched %d Jira issue(s) for user %d", len(issues), user_id)

    # Stage open issues into `sync_queue_items` (NEVER write directly to `tasks` — FR-SYN-01)
    skipped_resolved = 0
    skipped_excluded = 0
    skipped_no_title = 0
    failed = 0
    candidates: list[sync_queue_service.QueueCandidate] = []

    for issue in issues:
        issue_id = str(issue.get("id", ""))
        data = _extract_issue_data(issue, settings)
        if data is None:
            skipped_no_title += 1
            continue

        status_name = data.get("status", "")

        if _is_resolved(status_name, sync_filters):
            skipped_resolved += 1
            continue

        if _is_excluded(status_name, sync_filters):
            skipped_excluded += 1
            continue

        if not _is_included(status_name, sync_filters):
            skipped_excluded += 1
            continue

        raw_text = data["title"]
        if data["interest_tag"]:
            raw_text += f" [{data['interest_tag']}]"

        issue_key = str(data.get("issue_key") or issue_id).strip()
        if not issue_key:
            continue
        browse_url = f"{instance_url.rstrip('/')}/browse/{issue_key}" if instance_url and issue_key else None
        dl = data.get("deadline")
        dl_naive = (
            dl.astimezone(timezone.utc).replace(tzinfo=None)
            if isinstance(dl, datetime) and dl.tzinfo is not None
            else dl
        )
        candidates.append(sync_queue_service.QueueCandidate(
            provider="jira",
            sub_source="jira",
            external_id=issue_key,
            title=data["title"],
            raw_text=raw_text,
            deadline_at=dl_naive,
            item_date=dl_naive.date() if isinstance(dl_naive, datetime) else None,
            interest_tag=data.get("interest_tag") or None,
            external_url=browse_url,
        ))

    staged = sync_queue_service.stage_provider_items(
        db,
        account_id=user_id,
        provider="jira",
        candidates=candidates,
        source_id=token.id,
        sub_source="jira",
        reconcile_deleted=True,
    )

    # Persist timestamp
    settings["last_synced_at"] = datetime.now(timezone.utc).isoformat()
    token.settings_json = settings
    db.commit()

    result: dict[str, Any] = {
        "success": True,
        "issues_fetched": len(issues),
        "found": staged["found"],
        "new": staged["added"],
        "added": staged["added"],
        "pruned": staged["pruned"],
        "skipped_duplicate": staged["skipped_dismissed"] + staged["skipped_linked"],
        "skipped_resolved": skipped_resolved,
        "skipped_excluded": skipped_excluded,
        "skipped_no_title": skipped_no_title,
        "failed": failed,
        "synced_at": settings["last_synced_at"],
    }

    logger.info("Jira sync complete (staged to queue) for user %d: %s", user_id, result)
    return result


# ---------------------------------------------------------------------------
# Two-Way Agent Capabilities (Search / Create / Update / Transition Jira Issues)
# ---------------------------------------------------------------------------


def _jira_adf_doc(text: str) -> dict[str, Any]:
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": text}],
            }
        ],
    }


async def _resolve_default_project_key(
    base: str,
    headers: dict[str, str],
    configured_key: str,
) -> str:
    if configured_key:
        return configured_key
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{base}/project/search", headers=headers, params={"maxResults": 5})
        if resp.status_code == 200:
            vals = resp.json().get("values") or []
            if vals and isinstance(vals[0], dict):
                return str(vals[0].get("key") or "")
    return ""


async def search_jira_issues_for_agent(
    db: Session,
    user_id: int,
    jql: Optional[str] = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Query Jira issues live for the AI agent."""
    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Jira integration not found"}

    settings = _read_settings(token)
    instance_url = settings.get("jira_instance_url", "")
    cloud_id = settings.get("jira_cloud_id")
    email = settings.get("jira_email", "")
    access_token = get_decoded_token(token)

    effective_jql = jql or settings.get("jql_filter", "assignee = currentUser() AND resolution = Unresolved")
    try:
        issues = await fetch_jira_issues(
            access_token=access_token,
            jql=effective_jql,
            instance_url=instance_url,
            email=email if not cloud_id else None,
            cloud_id=cloud_id,
            max_results=limit,
        )
        items = []
        for iss in issues[:limit]:
            extracted = _extract_issue_data(iss, settings)
            if extracted:
                key = extracted.get("issue_key") or extracted.get("issue_id")
                items.append({
                    "id": key,
                    "title": extracted["title"],
                    "status": extracted["status"],
                    "deadline": extracted["deadline"].isoformat() if extracted.get("deadline") else None,
                    "url": f"{instance_url.rstrip('/')}/browse/{key}" if instance_url and key else None,
                })
        return {"success": True, "items": items}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": f"Jira API HTTP {exc.response.status_code}: {exc.response.text[:250]}"}


async def create_jira_issue(
    db: Session,
    user_id: int,
    summary: str,
    description: Optional[str] = None,
    due_iso: Optional[str] = None,
    project_key: Optional[str] = None,
    issue_type: str = "Task",
    priority_name: Optional[str] = None,
) -> dict[str, Any]:
    """Create a Jira issue in the user's configured project."""
    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Jira integration not found"}

    settings = _read_settings(token)
    instance_url = settings.get("jira_instance_url", "")
    cloud_id = settings.get("jira_cloud_id")
    email = settings.get("jira_email", "")
    access_token = get_decoded_token(token)

    base = _api_base(instance_url, cloud_id)
    headers = {
        **_auth_headers(access_token, email if not cloud_id else None, cloud_id),
        "Content-Type": "application/json",
    }

    target_project = await _resolve_default_project_key(base, headers, (project_key or settings.get("jira_project_key") or "").strip())
    if not target_project:
        return {"success": False, "error": "No Jira project key configured or discovered"}

    fields: dict[str, Any] = {
        "project": {"key": target_project},
        "summary": summary[:255],
        "issuetype": {"name": issue_type or "Task"},
    }
    if description:
        fields["description"] = _jira_adf_doc(description)
    if due_iso:
        fields["duedate"] = str(due_iso).strip()[:10]
    if priority_name:
        fields["priority"] = {"name": priority_name}

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(f"{base}/issue", headers=headers, json={"fields": fields})
            resp.raise_for_status()
            created = resp.json()
        key = created.get("key") or created.get("id")
        return {
            "success": True,
            "provider": "jira",
            "external_id": str(key),
            "external_url": f"{instance_url.rstrip('/')}/browse/{key}" if instance_url and key else None,
            "title": summary,
        }
    except httpx.HTTPStatusError as exc:
        snippet = exc.response.text[:250]
        if exc.response.status_code in {401, 403}:
            return {"success": False, "error": f"Jira lacks write permissions (reconnect Jira for write:jira-work scope): {snippet}"}
        return {"success": False, "error": f"Jira API HTTP {exc.response.status_code}: {snippet}"}


async def update_jira_issue(
    db: Session,
    user_id: int,
    issue_key: str,
    summary: Optional[str] = None,
    due_iso: Optional[str] = None,
    description: Optional[str] = None,
    target_status: Optional[str] = None,
) -> dict[str, Any]:
    """Edit fields and/or transition status of an existing Jira issue."""
    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Jira integration not found"}

    settings = _read_settings(token)
    instance_url = settings.get("jira_instance_url", "")
    cloud_id = settings.get("jira_cloud_id")
    email = settings.get("jira_email", "")
    access_token = get_decoded_token(token)

    base = _api_base(instance_url, cloud_id)
    headers = {
        **_auth_headers(access_token, email if not cloud_id else None, cloud_id),
        "Content-Type": "application/json",
    }

    fields: dict[str, Any] = {}
    if summary is not None:
        fields["summary"] = summary[:255]
    if due_iso is not None:
        fields["duedate"] = str(due_iso).strip()[:10]
    if description is not None:
        fields["description"] = _jira_adf_doc(description)

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            if fields:
                resp = await client.put(f"{base}/issue/{issue_key}", headers=headers, json={"fields": fields})
                resp.raise_for_status()

            transitioned_to = None
            if target_status:
                tr_resp = await client.get(f"{base}/issue/{issue_key}/transitions", headers=headers)
                tr_resp.raise_for_status()
                transitions = tr_resp.json().get("transitions", []) or []
                wanted = target_status.strip().lower()
                match = next((t for t in transitions if str(t.get("name", "")).strip().lower() == wanted), None)
                if not match:
                    match = next((t for t in transitions if wanted in str(t.get("name", "")).strip().lower()), None)
                if match:
                    post_tr = await client.post(
                        f"{base}/issue/{issue_key}/transitions",
                        headers=headers,
                        json={"transition": {"id": match["id"]}},
                    )
                    post_tr.raise_for_status()
                    transitioned_to = match.get("name")

        return {
            "success": True,
            "provider": "jira",
            "external_id": issue_key,
            "transitioned_to": transitioned_to,
            "external_url": f"{instance_url.rstrip('/')}/browse/{issue_key}" if instance_url else None,
        }
    except httpx.HTTPStatusError as exc:
        snippet = exc.response.text[:250]
        if exc.response.status_code in {401, 403}:
            return {"success": False, "error": f"Jira lacks write permissions (reconnect Jira for write:jira-work scope): {snippet}"}
        return {"success": False, "error": f"Jira API HTTP {exc.response.status_code}: {snippet}"}


async def delete_jira_issue(
    db: Session,
    user_id: int,
    issue_key: str,
) -> dict[str, Any]:
    """Delete an existing Jira issue (FR-TSK-08 / AC-TSK-06: chat-confirmed deletion)."""
    token = get_token_entry(db, user_id)
    if not token:
        return {"success": False, "error": "Jira integration not found"}

    settings = _read_settings(token)
    instance_url = settings.get("jira_instance_url", "")
    cloud_id = settings.get("jira_cloud_id")
    email = settings.get("jira_email", "")
    access_token = get_decoded_token(token)

    base = _api_base(instance_url, cloud_id)
    headers = {
        **_auth_headers(access_token, email if not cloud_id else None, cloud_id),
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.delete(f"{base}/issue/{issue_key}", headers=headers)
            if resp.status_code not in (200, 204, 404):
                resp.raise_for_status()
        return {
            "success": True,
            "provider": "jira",
            "external_id": issue_key,
            "deleted": True,
        }
    except httpx.HTTPStatusError as exc:
        snippet = exc.response.text[:250]
        if exc.response.status_code in {401, 403}:
            return {"success": False, "error": f"Jira lacks delete permissions: {snippet}"}
        return {"success": False, "error": f"Jira API HTTP {exc.response.status_code}: {snippet}"}
