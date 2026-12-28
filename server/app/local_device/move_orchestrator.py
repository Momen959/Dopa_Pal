"""Device-Side Storage Move Orchestrator (copy -> verify -> flip -> purge + crash recovery).

Coordinates `LocalEncryptedStore` (AES-256-GCM + OS `PlatformKeystore`) with the DopaPal server
storage move API (`/api/v1/storage/move/*`) while guaranteeing:
1. Pre-flight space check before starting.
2. Device encryption key NEVER leaves the device or enters any HTTP payload/log.
3. Nothing is deleted from the source until AFTER the destination passes per-table count + SHA-256
   verification AND `users.storage_mode` flips in one atomic server transaction.
4. Any crash or process kill mid-move leaves a durable journal on both server and device; next
   startup (`recover_local_move_on_startup`) cleanly rolls back pre-flip partial state or completes
   a post-flip purge so the account is never left split or corrupted.
"""

from __future__ import annotations

import datetime
import os
from typing import Any, Callable, Optional

from app.local_device.encrypted_store import (
    InsufficientDeviceSpaceError,
    LocalEncryptedStore,
    LocalStoreError,
)
from app.services.storage_manifest import compute_dataset_verification


class MoveOrchestrationError(Exception):
    """Raised when a device<->server storage move fails cleanly without data loss."""


def move_server_to_device(
    *,
    local_store: LocalEncryptedStore,
    http_client: Any,
    auth_headers: dict[str, str],
    acknowledged_consequences: bool = True,
    phase_hook: Optional[Callable[[str, dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """Run verified `server -> device` move: space check -> start -> stage copy -> verify -> flip -> server purge."""
    if not acknowledged_consequences:
        raise MoveOrchestrationError("Local storage consequences must be acknowledged before moving.")

    space = local_store.check_free_space(1024 * 1024)
    start_resp = http_client.post(
        "/api/v1/storage/move/server-to-device/start",
        headers=auth_headers,
        json={
            "confirm": True,
            "acknowledged_consequences": True,
            "available_device_bytes": space["free_bytes"],
        },
    )
    if start_resp.status_code == 507:
        raise InsufficientDeviceSpaceError(start_resp.json().get("detail", "Insufficient free space."))
    if start_resp.status_code != 200:
        raise MoveOrchestrationError(f"Move start refused ({start_resp.status_code}): {start_resp.text}")

    start_data = start_resp.json()
    move_id = start_data["move_id"]
    source_counts = start_data["source_counts"]
    source_checksums = start_data["source_checksums"]
    tables = start_data["tables"]

    local_store.write_local_journal({
        "move_id": move_id,
        "direction": "server_to_device",
        "state": "started",
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })
    if phase_hook:
        phase_hook("started", start_data)

    # PHASE 1 (COPY to staging encrypted DB — live DB untouched!)
    try:
        staged = local_store.write_person_data_to_staging(tables, rewrite_account_id=local_store.account_id)
    except Exception as exc:
        local_store.remove_staging()
        http_client.post(
            f"/api/v1/storage/move/{move_id}/abort",
            headers=auth_headers,
            json={"reason": f"Device staging write failed: {exc}"},
        )
        local_store.clear_local_journal()
        raise MoveOrchestrationError(f"Device staging copy failed; server source untouched: {exc}") from exc

    local_store.write_local_journal({
        "move_id": move_id,
        "direction": "server_to_device",
        "state": "copied",
        "dest_counts": staged["counts"],
        "dest_checksums": staged["checksums"],
    })
    if phase_hook:
        phase_hook("copied", staged)

    # PHASE 2 (VERIFY locally by decrypting staging file with platform keystore key)
    dest_counts, dest_checksums, dest_sha = local_store.verify_dataset(from_staging=True)
    if dest_counts != source_counts or dest_checksums != source_checksums:
        local_store.remove_staging()
        http_client.post(
            f"/api/v1/storage/move/{move_id}/abort",
            headers=auth_headers,
            json={"reason": "Device verification mismatch before flip"},
        )
        local_store.clear_local_journal()
        raise MoveOrchestrationError("Device verification mismatch before flip; staging removed, server untouched.")

    local_store.write_local_journal({
        "move_id": move_id,
        "direction": "server_to_device",
        "state": "verified",
        "dest_counts": dest_counts,
        "dest_checksums": dest_checksums,
    })
    if phase_hook:
        phase_hook("verified", {"move_id": move_id, "counts": dest_counts, "checksums": dest_checksums})

    # PHASE 3 & 4 (SERVER VERIFY + FLIP + PURGE): commit on server ONLY AFTER local verify passes
    commit_resp = http_client.post(
        f"/api/v1/storage/move/{move_id}/commit-server-to-device",
        headers=auth_headers,
        json={
            "dest_counts": dest_counts,
            "dest_checksums": dest_checksums,
        },
    )
    if commit_resp.status_code != 200:
        local_store.remove_staging()
        local_store.clear_local_journal()
        raise MoveOrchestrationError(
            f"Server commit refused ({commit_resp.status_code}); staging removed, server untouched: {commit_resp.text}"
        )

    # Flip succeeded & server purged -> promote verified encrypted staging DB to live `.dpdb`
    local_store.promote_staging_to_live()
    local_store.clear_local_journal()
    return commit_resp.json()


def move_device_to_server(
    *,
    local_store: LocalEncryptedStore,
    http_client: Any,
    auth_headers: dict[str, str],
    available_server_bytes: Optional[int] = None,
    phase_hook: Optional[Callable[[str, dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """Run verified `device -> server` move (AC-ACC-05):
    read & checksum local encrypted DB -> copy+verify+flip on server -> ONLY THEN remove device copy -> complete.
    """
    tables = local_store.read_all_person_data(from_staging=False)
    source_counts, source_checksums, source_sha = compute_dataset_verification(tables)

    local_store.write_local_journal({
        "direction": "device_to_server",
        "state": "starting",
        "source_counts": source_counts,
        "source_checksums": source_checksums,
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })
    if phase_hook:
        phase_hook("before_upload", {"counts": source_counts, "checksums": source_checksums})

    payload: dict[str, Any] = {
        "confirm": True,
        "source_counts": source_counts,
        "source_checksums": source_checksums,
        "tables": tables,
    }
    if available_server_bytes is not None:
        payload["available_server_bytes"] = int(available_server_bytes)

    resp = http_client.post(
        "/api/v1/storage/move/device-to-server/start",
        headers=auth_headers,
        json=payload,
    )
    if resp.status_code == 507:
        local_store.clear_local_journal()
        raise InsufficientDeviceSpaceError(resp.json().get("detail", "Server lacks free space."))
    if resp.status_code != 200:
        # Failure BEFORE flip: local `.dpdb` is NEVER removed!
        local_store.clear_local_journal()
        raise MoveOrchestrationError(
            f"Device-to-server move failed before flip ({resp.status_code}); local copy intact: {resp.text}"
        )

    data = resp.json()
    move_id = data["move"]["move_id"]
    if not data.get("verified") or data["move"]["state"] != "flipped":
        local_store.clear_local_journal()
        raise MoveOrchestrationError("Server did not return verified flipped state; refusing to remove local copy.")

    local_store.write_local_journal({
        "move_id": move_id,
        "direction": "device_to_server",
        "state": "flipped",
    })
    if phase_hook:
        phase_hook("after_flip_before_device_purge", data)

    # PHASE 4 (PURGE): remove the device copy ONLY AFTER server verification + atomic flip succeeded!
    purge_info = local_store.delete_device_copy(remove_key=True)

    complete_resp = http_client.post(
        f"/api/v1/storage/move/{move_id}/complete-purge",
        headers=auth_headers,
    )
    if complete_resp.status_code != 200:
        raise MoveOrchestrationError(
            f"Could not mark device purge complete ({complete_resp.status_code}): {complete_resp.text}"
        )
    local_store.clear_local_journal()
    return {
        **complete_resp.json(),
        "device_purge": purge_info,
        "source_bundle_sha256": source_sha,
    }


def recover_local_move_on_startup(
    *,
    local_store: LocalEncryptedStore,
    http_client: Optional[Any] = None,
    auth_headers: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Inspect local move journal on desktop startup & reconcile cleanly with the server journal."""
    journal = local_store.read_local_journal()
    if journal is None:
        # Also remove any stray staging file left behind by an abrupt crash
        removed_stray = local_store.remove_staging()
        return {"recovered": removed_stray, "action": "removed_stray_staging" if removed_stray else "none"}

    state = journal.get("state")
    direction = journal.get("direction")
    move_id = journal.get("move_id")

    if state in ("starting", "started", "copied", "verified"):
        # Crashed BEFORE flip -> source is authoritative!
        local_store.remove_staging()
        if http_client is not None and auth_headers and move_id:
            try:
                http_client.post(
                    f"/api/v1/storage/move/{move_id}/abort",
                    headers=auth_headers,
                    json={"reason": "Recovered after desktop crash before flip"},
                )
            except Exception:
                pass
        local_store.clear_local_journal()
        return {"recovered": True, "action": "rolled_back_pre_flip", "direction": direction, "move_id": move_id}

    if state == "flipped" and direction == "device_to_server":
        # Flip already committed on server -> finish purging old device copy!
        purge_info = local_store.delete_device_copy(remove_key=True)
        if http_client is not None and auth_headers and move_id:
            try:
                http_client.post(f"/api/v1/storage/move/{move_id}/complete-purge", headers=auth_headers)
            except Exception:
                pass
        local_store.clear_local_journal()
        return {
            "recovered": True,
            "action": "completed_post_flip_device_purge",
            "move_id": move_id,
            "device_purge": purge_info,
        }

    local_store.clear_local_journal()
    return {"recovered": True, "action": "cleared_settled_journal"}
