"""Thin async client over the DopaPal API the repository already exposes.

Every route here exists in server/app/api/v1/tasks.py:
  POST /focus-mode/toggle           {"is_active": bool, "duration_minutes": int|null}
  GET  /focus-mode/state
  GET  /bubble/next                 ranked next block for the user
  GET  /bubble/summary              short motivational line
  POST /sub-blocks/{id}/complete
  POST /sub-blocks/{id}/undo
  PATCH /sub-blocks/{id}            {"duration_minutes": int}

The bridge adds nothing to the backend: it is a client of the same API the
Electron app uses.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx


class DopapalError(RuntimeError):
    """The backend refused or could not be reached."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class DopapalClient:
    def __init__(self, base_url: str, timeout: float = 5.0,
                 client: Optional[httpx.AsyncClient] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "DopapalClient":
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout)
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.base_url, timeout=self._timeout)
            self._owns_client = True
        return self._client

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise DopapalError(f"backend unreachable: {exc}") from exc
        if response.status_code >= 400:
            detail = ""
            try:
                detail = str(response.json().get("detail", ""))
            except Exception:  # noqa: BLE001 - body may not be JSON
                detail = response.text[:120]
            raise DopapalError(f"{method} {path} -> {response.status_code}: {detail}",
                               status_code=response.status_code)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    async def set_focus_mode(self, active: bool,
                             duration_minutes: Optional[int] = None) -> Dict[str, Any]:
        return await self._request(
            "POST", "/focus-mode/toggle",
            json={"is_active": active, "duration_minutes": duration_minutes},
        )

    async def focus_mode_state(self) -> Dict[str, Any]:
        return await self._request("GET", "/focus-mode/state")

    async def next_bubble(self) -> Dict[str, Any]:
        return await self._request("GET", "/bubble/next")

    async def summary(self) -> str:
        data = await self._request("GET", "/bubble/summary")
        if isinstance(data, dict):
            return str(data.get("text", ""))
        return ""

    async def complete_sub_block(self, sub_block_id: int) -> Dict[str, Any]:
        return await self._request("POST", f"/sub-blocks/{sub_block_id}/complete")

    async def undo_sub_block(self, sub_block_id: int) -> Dict[str, Any]:
        return await self._request("POST", f"/sub-blocks/{sub_block_id}/undo")

    async def set_sub_block_duration(self, sub_block_id: int,
                                     duration_minutes: int) -> Dict[str, Any]:
        return await self._request(
            "PATCH", f"/sub-blocks/{sub_block_id}",
            json={"duration_minutes": int(duration_minutes)},
        )

    # ------------------------------------------------- optional /orb/* sync APIs
    async def orb_button(self, button: str, action: str = "short") -> Dict[str, Any]:
        return await self._request(
            "POST", "/orb/button",
            json={"button": button, "action": action},
        )

    async def orb_presence(self, detected: bool) -> Dict[str, Any]:
        return await self._request(
            "POST", "/orb/presence",
            json={"detected": bool(detected)},
        )

    async def orb_rfid_scan(self, rfid_uid: str) -> Dict[str, Any]:
        return await self._request(
            "POST", "/orb/rfid-scan",
            json={"rfid_uid": rfid_uid},
        )

    async def orb_stuck(self, sub_block_id: Optional[int] = None) -> Dict[str, Any]:
        return await self._request(
            "POST", "/orb/session/stuck",
            json={"sub_block_id": sub_block_id} if sub_block_id else {},
        )

    async def orb_command(self, command: str) -> Dict[str, Any]:
        return await self._request(
            "POST", "/orb/voice-command",
            json={"command": command},
        )

    async def orb_session_action(self, action: str, **payload: Any) -> Dict[str, Any]:
        clean = {k: v for k, v in payload.items() if v is not None}
        return await self._request(
            "POST", f"/orb/session/{action}",
            json=clean,
        )

    async def orb_sync_state(
        self,
        orb_state: str,
        active_sub_block_id: Optional[int] = None,
        remaining_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"orb_state": orb_state}
        if active_sub_block_id is not None:
            payload["active_sub_block_id"] = int(active_sub_block_id)
        if remaining_seconds is not None:
            payload["remaining_seconds"] = int(remaining_seconds)
        return await self._request("POST", "/orb/session/sync", json=payload)

    async def orb_voice_upload(self, wav_bytes: bytes) -> Dict[str, Any]:
        try:
            response = await self.client.request(
                "POST",
                "/orb/voice",
                files={"file": ("orb_voice.wav", wav_bytes, "audio/wav")},
                data={"audio_format": "wav", "sample_rate": "16000"},
            )
        except httpx.HTTPError as exc:
            raise DopapalError(f"backend unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise DopapalError(
                f"POST /orb/voice -> {response.status_code}: {response.text[:120]}",
                status_code=response.status_code,
            )
        return response.json() if response.content else {}


def plan_from_bubble(bubble: Dict[str, Any], max_steps: int = 8,
                     default_minutes: int = 25) -> Dict[str, Any]:
    """Turn a /bubble/next response into the plan the device runs.

    The backend ranks one primary block plus up to two bonus blocks; the device
    gets them as ordered steps and the bridge remembers each sub_block_id so a
    step completion can be reported back.
    """
    steps: List[Dict[str, Any]] = []
    primary = bubble.get("primary_block") if isinstance(bubble, dict) else None
    if primary:
        steps.append({
            "sub_block_id": primary.get("sub_block_id"),
            "title": primary.get("block_title") or primary.get("task_title") or "Focus",
            "minutes": int(primary.get("duration_minutes") or default_minutes),
            "task": primary.get("task_title") or "",
        })
    for bonus in (bubble.get("bonus_blocks") or []) if isinstance(bubble, dict) else []:
        if len(steps) >= max_steps:
            break
        steps.append({
            "sub_block_id": bonus.get("sub_block_id"),
            "title": bonus.get("block_title") or bonus.get("task_title") or "Focus",
            "minutes": int(bonus.get("duration_minutes") or default_minutes),
            "task": bonus.get("task_title") or "",
        })
    task_title = steps[0]["task"] if steps else ""
    return {"task": task_title, "steps": steps}
