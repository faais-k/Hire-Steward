"""Write-only local provider settings with no provider network requests."""

from cryptography.fernet import Fernet
import pytest

from backend.app.evaluation.credentials import get_groq_api_key, get_ollama_model
from backend.app.evaluation.provider_vault import read_vault, update_vault


def test_encrypted_provider_configuration_and_launcher_precedence(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setenv("HIRE_STEWARD_PROVIDER_VAULT_DIR", str(tmp_path))
    monkeypatch.setenv("HIRE_STEWARD_PROVIDER_VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("HIRE_STEWARD_GROQ_API_KEY", raising=False)
    monkeypatch.delenv("HIRE_STEWARD_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("HIRE_STEWARD_PROVIDER_CONFIG_FILE", raising=False)
    assert read_vault() == {}
    update_vault({"HIRE_STEWARD_GROQ_API_KEY": "fixture-key", "HIRE_STEWARD_OLLAMA_MODEL": "local-test:latest"})
    assert b"fixture-key" not in (tmp_path / "provider-settings.enc").read_bytes()
    assert get_groq_api_key().get_secret_value() == "fixture-key"
    assert get_ollama_model() == "local-test:latest"
    monkeypatch.setenv("HIRE_STEWARD_GROQ_API_KEY", "launcher-fixture")
    assert get_groq_api_key().get_secret_value() == "launcher-fixture"
    monkeypatch.delenv("HIRE_STEWARD_GROQ_API_KEY")
    update_vault({"HIRE_STEWARD_GROQ_API_KEY": ""})
    assert get_groq_api_key() is None
    monkeypatch.setenv("HIRE_STEWARD_PROVIDER_VAULT_KEY", Fernet.generate_key().decode())
    with pytest.raises(ValueError, match="AI_VAULT_UNAVAILABLE"):
        read_vault()
