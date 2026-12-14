"""Write-only AI credential custody for an explicitly enabled local workspace."""

from __future__ import annotations

import os
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock
import json

from cryptography.fernet import Fernet, InvalidToken

from backend.app.evaluation.credentials import _is_local_absolute_path, _provider_config_object

_LIMIT = 32_768
_lock = Lock()


def _storage() -> tuple[Path, Fernet] | None:
    directory = os.getenv("HIRE_STEWARD_PROVIDER_VAULT_DIR", "")
    key = os.getenv("HIRE_STEWARD_PROVIDER_VAULT_KEY", "")
    if not directory and not key:
        return None
    path = Path(directory)
    if not _is_local_absolute_path(path) or ".." in path.parts:
        raise ValueError("AI_VAULT_UNAVAILABLE")
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        if item.is_symlink() or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("AI_VAULT_UNAVAILABLE")
    if not path.is_dir() or path.is_relative_to(Path(__file__).resolve().parents[3]):
        raise ValueError("AI_VAULT_UNAVAILABLE")
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise ValueError("AI_VAULT_UNAVAILABLE")
    return path / "provider-settings.enc", Fernet(key.encode("ascii"))


def _read(path: Path, cipher: Fernet) -> dict[str, str]:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if not S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("AI_VAULT_UNAVAILABLE")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("AI_VAULT_UNAVAILABLE")
        sealed = stream.read(_LIMIT + 1)
    if len(sealed) > _LIMIT:
        raise ValueError("AI_VAULT_UNAVAILABLE")
    try:
        payload = json.loads(cipher.decrypt(sealed), object_pairs_hook=_provider_config_object)
    except InvalidToken:
        raise ValueError("AI_VAULT_UNAVAILABLE") from None
    if not isinstance(payload, dict):
        raise ValueError("AI_VAULT_UNAVAILABLE")
    return payload


def read_vault() -> dict[str, str] | None:
    with _lock:
        storage = _storage()
        return _read(*storage) if storage else None


def update_vault(changes: dict[str, str]) -> None:
    changes = _provider_config_object(list(changes.items()))
    with _lock:
        storage = _storage()
        if storage is None:
            raise ValueError("AI_VAULT_NOT_CONFIGURED")
        path, cipher = storage
        values = _read(path, cipher)
        values.update(changes)
        sealed = cipher.encrypt(json.dumps(values).encode())
        if len(sealed) > _LIMIT:
            raise ValueError("AI_VAULT_UNAVAILABLE")
        temporary = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
