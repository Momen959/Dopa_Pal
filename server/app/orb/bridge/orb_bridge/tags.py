"""RFID tag -> profile table.

The tag is a profile selection, not a checklist tick: tap the "study" tag and
the bridge asks the backend for the next block and loads that plan on the orb.
"""

from __future__ import annotations

from typing import Dict, Optional


def lookup(tags: Dict[str, dict], uid: str) -> Optional[dict]:
    if not uid:
        return None
    key = uid.upper().replace(" ", "").replace(":", "")
    entry = tags.get(key)
    if entry is None:
        return None
    if isinstance(entry, str):
        return {"profile": entry}
    return dict(entry)
