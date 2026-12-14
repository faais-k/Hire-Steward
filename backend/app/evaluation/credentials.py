"""Provider settings from the process environment and an optional private JSON file."""

from __future__ import annotations

import json
import os
import re
from ipaddress import ip_address
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG
from typing import Literal, Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr

DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "llama3.2:1b"
_PROVIDER_CONFIG_FILE = "HIRE_STEWARD_PROVIDER_CONFIG_FILE"
_MAX_PROVIDER_CONFIG_BYTES = 16 * 1024
_PROVIDER_SETTINGS = (
    "HIRE_STEWARD_ANTHROPIC_API_KEY",
    "HIRE_STEWARD_OPENAI_API_KEY",
    "HIRE_STEWARD_GROQ_API_KEY",
    "HIRE_STEWARD_GEMINI_API_KEY",
    "HIRE_STEWARD_OLLAMA_BASE_URL",
    "HIRE_STEWARD_OLLAMA_MODEL",
)
_ProviderConfigurationError = Literal["INVALID_PROVIDER_CONFIG_FILE"]


def _is_local_absolute_path(path: Path) -> bool:
    if not path.is_absolute():
        return False
    if os.name == "nt":
        if not re.fullmatch(r"[A-Za-z]:", path.drive) or any(":" in part for part in path.parts[1:]):
            return False
        from ctypes import c_wchar_p, windll

        drive_type = windll.kernel32.GetDriveTypeW(c_wchar_p(path.anchor))
        return drive_type in {2, 3, 6}  # Removable, fixed, or RAM disk.
    return path.anchor == "/"


def _provider_config_object(pairs: list[tuple[str, object]]) -> dict[str, str]:
    settings: dict[str, str] = {}
    for name, value in pairs:
        if name not in _PROVIDER_SETTINGS or name in settings or not isinstance(value, str):
            raise ValueError
        if value and not value.isprintable():
            raise ValueError
        settings[name] = value
    return settings


def _read_provider_config(path: Path) -> dict[str, str]:
    if not _is_local_absolute_path(path) or ".." in path.parts:
        raise ValueError
    if os.name == "nt":
        for part in (*reversed(path.parents), path):
            if part.lstat().st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError
    if not S_ISREG(path.lstat().st_mode):
        raise ValueError
    resolved = path.resolve(strict=True)
    if not _is_local_absolute_path(resolved):
        raise ValueError

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(resolved, flags), "rb") as source:
        info = os.fstat(source.fileno())
        if not S_ISREG(info.st_mode) or info.st_size > _MAX_PROVIDER_CONFIG_BYTES:
            raise ValueError
        contents = source.read(_MAX_PROVIDER_CONFIG_BYTES + 1)

    if len(contents) > _MAX_PROVIDER_CONFIG_BYTES:
        raise ValueError
    settings = json.loads(contents.decode("utf-8"), object_pairs_hook=_provider_config_object)
    if not isinstance(settings, dict):
        raise ValueError
    return settings


def _provider_settings(env: Mapping[str, str] | None) -> tuple[Mapping[str, str], _ProviderConfigurationError | None]:
    source = os.environ if env is None else env
    raw_path = source.get(_PROVIDER_CONFIG_FILE, "")
    inherited = {name: source[name] for name in _PROVIDER_SETTINGS if name in source}
    vault: dict[str, str] = {}
    if env is None:
        from backend.app.evaluation.provider_vault import read_vault

        try:
            vault = read_vault() or {}
        except (OSError, ValueError, RuntimeError):
            return inherited, "INVALID_PROVIDER_CONFIG_FILE"
    if not raw_path:
        return {**vault, **inherited}, None
    try:
        settings = _read_provider_config(Path(raw_path))
    except (OSError, ValueError, RuntimeError):
        return inherited, "INVALID_PROVIDER_CONFIG_FILE"
    settings.update(vault)
    settings.update(inherited)
    return settings, None


def is_local_ollama_model(name: str) -> bool:
    """Accept local model names and tags, excluding explicit cloud inference."""
    return bool(re.fullmatch(r"(?:[\w.-]+/)?[\w.-]+(?::[\w.-]+)?", name, re.ASCII)) and not name.lower().endswith((":cloud", "-cloud"))


def get_ollama_model(env: Mapping[str, str] | None = None) -> str | None:
    source, _ = _provider_settings(env)
    model = source.get("HIRE_STEWARD_OLLAMA_MODEL", "").strip() or DEFAULT_OLLAMA_MODEL
    return model if is_local_ollama_model(model) else None


class ProviderCredentials(BaseModel):
    """Holds optional secret keys and configurations for evaluation and inference providers."""

    model_config = ConfigDict(frozen=True)

    anthropic_api_key: SecretStr | None = Field(default=None, repr=False)
    openai_api_key: SecretStr | None = Field(default=None, repr=False)
    groq_api_key: SecretStr | None = Field(default=None, repr=False)
    gemini_api_key: SecretStr | None = Field(default=None, repr=False)
    ollama_base_url: str | None = Field(default=DEFAULT_OLLAMA_BASE_URL, repr=False)
    ollama_model: str | None = DEFAULT_OLLAMA_MODEL
    configuration_error: _ProviderConfigurationError | None = None

    @property
    def has_anthropic(self) -> bool:
        return self.anthropic_api_key is not None and bool(self.anthropic_api_key.get_secret_value())

    @property
    def has_openai(self) -> bool:
        return self.openai_api_key is not None and bool(self.openai_api_key.get_secret_value())

    @property
    def has_groq(self) -> bool:
        return self.groq_api_key is not None and bool(self.groq_api_key.get_secret_value())

    @property
    def has_gemini(self) -> bool:
        return self.gemini_api_key is not None and bool(self.gemini_api_key.get_secret_value())

    @property
    def has_ollama(self) -> bool:
        return bool(self.ollama_base_url and self.ollama_model)


def _get_api_key(name: str, env: Mapping[str, str] | None) -> SecretStr | None:
    source, _ = _provider_settings(env)
    key = source.get(name, "").strip()
    return SecretStr(key) if key else None


def get_anthropic_api_key(env: Mapping[str, str] | None = None) -> SecretStr | None:
    return _get_api_key("HIRE_STEWARD_ANTHROPIC_API_KEY", env)


def get_openai_api_key(env: Mapping[str, str] | None = None) -> SecretStr | None:
    return _get_api_key("HIRE_STEWARD_OPENAI_API_KEY", env)


def get_groq_api_key(env: Mapping[str, str] | None = None) -> SecretStr | None:
    return _get_api_key("HIRE_STEWARD_GROQ_API_KEY", env)


def get_gemini_api_key(env: Mapping[str, str] | None = None) -> SecretStr | None:
    return _get_api_key("HIRE_STEWARD_GEMINI_API_KEY", env)


def normalize_ollama_base_url(raw: str) -> str | None:
    """Accept only an unambiguous HTTP endpoint on a literal loopback address."""
    if any(char in "\\?#" or char.isspace() or ord(char) < 32 or char == "\x7f" for char in raw):
        return None
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname or ""
        address = ip_address(host)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme != "http" or not address.is_loopback or "%" in host or port == 0:
        return None
    authority = f"[{host}]" if address.version == 6 else host
    if port is not None:
        authority += f":{port}"
    if parsed.netloc.lower() != authority:
        return None
    return f"http://{authority}{parsed.path.rstrip('/')}"


def get_ollama_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return the local default when absent and disable invalid configurations."""
    source, _ = _provider_settings(env)
    raw = source.get("HIRE_STEWARD_OLLAMA_BASE_URL", "").strip()
    return normalize_ollama_base_url(raw) if raw else DEFAULT_OLLAMA_BASE_URL


def load_provider_credentials(env: Mapping[str, str] | None = None) -> ProviderCredentials:
    """Load provider credentials from the environment and an explicitly configured file."""
    source, configuration_error = _provider_settings(env)
    return ProviderCredentials(
        anthropic_api_key=get_anthropic_api_key(source),
        openai_api_key=get_openai_api_key(source),
        groq_api_key=get_groq_api_key(source),
        gemini_api_key=get_gemini_api_key(source),
        ollama_base_url=get_ollama_base_url(source),
        ollama_model=get_ollama_model(source),
        configuration_error=configuration_error,
    )
