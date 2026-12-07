import pytest
from app.config import Settings
from pydantic import ValidationError


def test_development_allows_defaults():
    settings = Settings(
        environment="development",
        secret_key="changeme-secret-key-rotate-in-production",
        auth_password="admin",
    )
    assert settings.environment == "development"


def test_production_rejects_the_default_secret_key():
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            secret_key="changeme-secret-key-rotate-in-production",
            auth_password="a-strong-password",
        )


def test_production_rejects_the_placeholder_secret_key():
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            secret_key="Placeholder",
            auth_password="a-strong-password",
        )


def test_production_rejects_the_default_password():
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            secret_key="a-strong-secret",
            auth_password="admin",
        )


def test_production_accepts_non_default_credentials():
    settings = Settings(
        environment="production",
        secret_key="a-strong-secret",
        auth_password="a-strong-password",
    )
    assert settings.secret_key == "a-strong-secret"


def test_app_version_defaults_to_dev(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert Settings(_env_file=None).app_version == "dev"


def test_app_version_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_VERSION", " 2.1.0\n")
    assert Settings(_env_file=None).app_version == "2.1.0"


def test_app_version_rejects_an_empty_value(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_VERSION", "  ")
    with pytest.raises(ValidationError, match="APP_VERSION"):
        Settings(_env_file=None)
