"""OS Platform Keystore for Local Mode Encryption Keys (FR-ACC-09, NFR-ENC-03, NFR-ENC-05).

Stores per-account 256-bit AES-GCM keys ONLY in the OS platform keystore:
- Windows: Windows Data Protection API (DPAPI `CryptProtectData` / `CryptUnprotectData` via `crypt32.dll`),
  binding the sealed blob to the current OS user's logon credentials inside `%LOCALAPPDATA%\\DopaPal\\keystore`.
- macOS: Keychain (`security add-generic-password` / `find-generic-password` / `delete-generic-password`).
- Linux: Secret Service (`secret-tool`).

Security invariants:
1. Raw key bytes are NEVER written to the app database, any config file, the repository, logs, or any HTTP request.
2. If the key cannot be retrieved from the platform keystore, `retrieve_key` raises `PlatformKeystoreMissingError`
   and the local store MUST refuse to open — NEVER falling back to plaintext or silently regenerating a key over
   an existing encrypted database.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import secrets
import subprocess
import sys
from typing import Optional

KEY_BYTES = 32  # 256-bit AES-GCM key
KEYSTORE_SERVICE_NAME = "DopaPal.LocalEncryptedStore.v1"
_DPAPI_ENTROPY = b"DopaPal::LocalStore::DPAPI::v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class PlatformKeystoreError(Exception):
    """Base error for platform keystore failures."""


class PlatformKeystoreMissingError(PlatformKeystoreError):
    """Raised when the local encryption key is absent or removed from the platform keystore."""


class PlatformKeystoreUnavailableError(PlatformKeystoreError):
    """Raised when no OS platform keystore is accessible (never falls back to plaintext)."""


def default_keystore_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "DopaPal" / "keystore"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "DopaPal" / "keystore"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "dopapal" / "keystore"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw_secret: bytes) -> bytes:
    if sys.platform != "win32":
        raise PlatformKeystoreUnavailableError("Windows DPAPI is only available on Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(raw_secret, len(raw_secret))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = _DATA_BLOB(len(raw_secret), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "DopaPal Local Database Key",
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise PlatformKeystoreUnavailableError(f"Windows DPAPI CryptProtectData failed (err={ctypes.GetLastError()}).")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(protected_blob: bytes) -> bytes:
    if sys.platform != "win32":
        raise PlatformKeystoreUnavailableError("Windows DPAPI is only available on Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(protected_blob, len(protected_blob))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = _DATA_BLOB(len(protected_blob), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise PlatformKeystoreMissingError("Windows DPAPI could not unprotect the local database key.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class PlatformKeystore:
    """OS-backed keystore sealing 256-bit local DB keys without ever storing plaintext keys on disk."""

    def __init__(self, keystore_dir: Optional[Path] = None, namespace: str = "default") -> None:
        self._dir = Path(keystore_dir) if keystore_dir is not None else default_keystore_dir()
        self._namespace = "".join(c for c in (namespace or "default") if c.isalnum() or c in "-_") or "default"

    @property
    def backend_name(self) -> str:
        if sys.platform == "win32":
            return "windows_dpapi"
        if sys.platform == "darwin":
            return "macos_keychain"
        return "linux_secret_service"

    def _entry_label(self, account_id: int) -> str:
        return f"dopapal_{self._namespace}_account_{int(account_id)}"

    def _dpapi_blob_path(self, account_id: int) -> Path:
        return self._dir / f"{self._entry_label(account_id)}.dpapi"

    def store_key(self, account_id: int, raw_key: bytes) -> None:
        if not isinstance(raw_key, (bytes, bytearray)) or len(raw_key) != KEY_BYTES:
            raise ValueError(f"Local encryption key must be exactly {KEY_BYTES} bytes.")

        if sys.platform == "win32":
            self._dir.mkdir(parents=True, exist_ok=True)
            sealed = _dpapi_protect(bytes(raw_key))
            target = self._dpapi_blob_path(account_id)
            tmp = target.with_suffix(".dpapi.tmp")
            with open(tmp, "wb") as fh:
                fh.write(sealed)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)
            return

        b64 = base64.b64encode(bytes(raw_key)).decode("ascii")
        label = self._entry_label(account_id)
        if sys.platform == "darwin":
            proc = subprocess.run(
                ["security", "add-generic-password", "-U", "-s", KEYSTORE_SERVICE_NAME, "-a", label, "-w", b64],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise PlatformKeystoreUnavailableError("macOS Keychain refused to store local database key.")
            return

        # Linux libsecret / secret-tool
        proc = subprocess.run(
            ["secret-tool", "store", "--label", label, "service", KEYSTORE_SERVICE_NAME, "account", label],
            input=b64,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise PlatformKeystoreUnavailableError("Linux Secret Service is unavailable; refusing plaintext fallback.")

    def retrieve_key(self, account_id: int) -> bytes:
        """Retrieve the 256-bit key from the platform keystore; raises `PlatformKeystoreMissingError` if absent."""
        if sys.platform == "win32":
            target = self._dpapi_blob_path(account_id)
            if not target.exists():
                raise PlatformKeystoreMissingError(
                    "Local database encryption key is not present in the Windows DPAPI keystore."
                )
            sealed = target.read_bytes()
            raw = _dpapi_unprotect(sealed)
            if len(raw) != KEY_BYTES:
                raise PlatformKeystoreMissingError("Retrieved DPAPI key has invalid length.")
            return raw

        label = self._entry_label(account_id)
        if sys.platform == "darwin":
            proc = subprocess.run(
                ["security", "find-generic-password", "-w", "-s", KEYSTORE_SERVICE_NAME, "-a", label],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                raise PlatformKeystoreMissingError("Local database encryption key not found in macOS Keychain.")
            raw = base64.b64decode(proc.stdout.strip())
            if len(raw) != KEY_BYTES:
                raise PlatformKeystoreMissingError("Retrieved Keychain key has invalid length.")
            return raw

        proc = subprocess.run(
            ["secret-tool", "lookup", "service", KEYSTORE_SERVICE_NAME, "account", label],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise PlatformKeystoreMissingError("Local database encryption key not found in Linux Secret Service.")
        raw = base64.b64decode(proc.stdout.strip())
        if len(raw) != KEY_BYTES:
            raise PlatformKeystoreMissingError("Retrieved Secret Service key has invalid length.")
        return raw

    def has_key(self, account_id: int) -> bool:
        try:
            _ = self.retrieve_key(account_id)
            return True
        except PlatformKeystoreError:
            return False

    def get_or_create_key(self, account_id: int) -> bytes:
        try:
            return self.retrieve_key(account_id)
        except PlatformKeystoreMissingError:
            new_key = secrets.token_bytes(KEY_BYTES)
            self.store_key(account_id, new_key)
            return new_key

    def delete_key(self, account_id: int) -> bool:
        """Remove the key from the platform keystore (used for device-copy deletion & key-removal tests)."""
        if sys.platform == "win32":
            target = self._dpapi_blob_path(account_id)
            if target.exists():
                target.unlink()
                return True
            return False

        label = self._entry_label(account_id)
        if sys.platform == "darwin":
            proc = subprocess.run(
                ["security", "delete-generic-password", "-s", KEYSTORE_SERVICE_NAME, "-a", label],
                capture_output=True,
                text=True,
            )
            return proc.returncode == 0

        proc = subprocess.run(
            ["secret-tool", "clear", "service", KEYSTORE_SERVICE_NAME, "account", label],
            capture_output=True,
            text=True,
        )
        return proc.returncode == 0
