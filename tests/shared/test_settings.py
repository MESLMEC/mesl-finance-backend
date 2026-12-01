"""OIDC settings are required, MESL-prefixed, and keep secret values masked."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from mesl_finance.shared.settings import Settings

REQUIRED_ENV: dict[str, str] = {
    "MESL_DATABASE_URL": "postgresql+asyncpg://labapp:app-secret@localhost:5432/mesl",
    "MESL_ADMIN_DATABASE_URL": "postgresql://postgres:admin-secret@localhost:5432/mesl",
    "MESL_OIDC_ISSUER": "https://idp.example",
    "MESL_OIDC_AUDIENCE": "project-207",
    "MESL_OIDC_ROLES_CLAIM": "urn:example:project:207:roles",
    "MESL_OIDC_ORG_ID": "org-999",
}

REQUIRED_FIELDS: list[tuple[str, str]] = [
    ("MESL_DATABASE_URL", "database_url"),
    ("MESL_ADMIN_DATABASE_URL", "admin_database_url"),
    ("MESL_OIDC_ISSUER", "oidc_issuer"),
    ("MESL_OIDC_AUDIENCE", "oidc_audience"),
    ("MESL_OIDC_ROLES_CLAIM", "oidc_roles_claim"),
    ("MESL_OIDC_ORG_ID", "oidc_org_id"),
]


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """No ambient MESL_* or unprefixed DATABASE_URL env var can leak into a test."""
    for key in list(os.environ):
        if key.startswith("MESL_") or key == "DATABASE_URL":
            monkeypatch.delenv(key, raising=False)


def _set_env(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def _settings(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> Settings:
    _set_env(monkeypatch, REQUIRED_ENV)
    return Settings(_env_file=None)  # pyright: ignore[reportCallIssue]


def test_settings_load_oidc_configuration(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(clean_env, monkeypatch)

    assert settings.oidc_issuer == REQUIRED_ENV["MESL_OIDC_ISSUER"]
    assert settings.oidc_audience == REQUIRED_ENV["MESL_OIDC_AUDIENCE"]
    assert settings.oidc_roles_claim == REQUIRED_ENV["MESL_OIDC_ROLES_CLAIM"]
    assert settings.oidc_org_id == REQUIRED_ENV["MESL_OIDC_ORG_ID"]
    assert settings.timezone == "Asia/Dhaka"
    assert settings.cors_origins == []
    assert not hasattr(settings, "jwt_secret")
    assert not hasattr(settings, "jwt_ttl_hours")
    assert not hasattr(settings, "auth_username")
    assert not hasattr(settings, "auth_password_hash")


def test_env_file_read_and_unprefixed_ignored(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lines = [f"{key}={value}" for key, value in REQUIRED_ENV.items()]
    (tmp_path / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://no-prefix@localhost:5432/other")
    monkeypatch.chdir(tmp_path)

    settings = Settings()  # pyright: ignore[reportCallIssue]

    assert settings.database_url == "postgresql+asyncpg://labapp:app-secret@localhost:5432/mesl"
    assert settings.oidc_issuer == "https://idp.example"


@pytest.mark.parametrize(("env_key", "field"), REQUIRED_FIELDS)
def test_missing_required_field_raises(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, env_key: str, field: str
) -> None:
    _set_env(monkeypatch, {key: value for key, value in REQUIRED_ENV.items() if key != env_key})

    with pytest.raises(ValidationError) as info:
        Settings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert any(err["loc"] == (field,) and err["type"] == "missing" for err in info.value.errors())


def test_cors_origins_parses_from_the_env(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    origins = ["http://localhost:5173", "https://mesl.example"]
    _set_env(
        monkeypatch,
        {**REQUIRED_ENV, "MESL_CORS_ORIGINS": '["http://localhost:5173", "https://mesl.example"]'},
    )

    assert Settings(_env_file=None).cors_origins == origins  # pyright: ignore[reportCallIssue]


def test_secrets_masked_in_repr_and_recoverable(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(clean_env, monkeypatch)
    text = repr(settings)

    assert "SecretStr('**********')" in text
    assert "admin-secret" not in text
    assert settings.admin_database_url.get_secret_value() == REQUIRED_ENV["MESL_ADMIN_DATABASE_URL"]
    assert settings.database_url == REQUIRED_ENV["MESL_DATABASE_URL"]
