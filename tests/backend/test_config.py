import secrets
from pathlib import Path

import pytest

from app.core.config import validate_jwt_secret

from ..conftest import make_settings

ROOT = Path(__file__).resolve().parents[2]


def test_profiles():
    dev = make_settings(app_env="development")
    prod = make_settings(app_env="production", mongodb_uri="mongodb://x")
    assert dev.docs_enabled and not dev.json_logs
    assert not prod.docs_enabled and prod.json_logs
    assert make_settings(app_env="production", enable_docs=True).docs_enabled


def test_check_lists_every_problem():
    s = make_settings(app_env="production", mongodb_required=True, jwt_secret="", celery_enabled=True,
                      redis_url="", cors_origins="*", email_backend="console")
    with pytest.raises(ValueError) as e:
        s.check()
    msg = str(e.value)
    for part in ("MONGODB_URI", "JWT_SECRET", "REDIS_URL", "CORS_ORIGINS", "EMAIL_BACKEND"):
        assert part in msg


def test_valid_production_config_passes():
    make_settings(app_env="production", mongodb_uri="mongodb+srv://u:p@c.mongodb.net", mongodb_required=True,
                  cors_origins="https://app.example.edu.pk").check()


def test_cors_origins_from_comma_string():
    assert make_settings(cors_origins="https://a.pk, https://b.pk").cors_origins == ["https://a.pk", "https://b.pk"]


@pytest.mark.parametrize("bad", ["", "short", "change-me-to-a-long-random-secret-of-at-least-32-chars",
                                 "your-jwt-secret-goes-here-please-change-it-now", "x" * 64,
                                 "<paste a secret here please paste a secret>"])
def test_rejects_weak_jwt_secrets(bad):
    with pytest.raises(ValueError):
        validate_jwt_secret(bad)


def test_accepts_generated_secrets():
    for _ in range(2000):
        validate_jwt_secret(secrets.token_urlsafe(48))
        validate_jwt_secret(secrets.token_hex(32))


def test_env_example_complete_and_without_secrets():
    text = (ROOT / ".env.example").read_text()
    keys = {l.split("=", 1)[0] for l in text.splitlines() if "=" in l and not l.startswith("#")}
    for k in ("APP_ENV", "MONGODB_URI", "MONGODB_DB", "REDIS_URL", "CELERY_ENABLED", "JWT_SECRET", "LOG_LEVEL", "CORS_ORIGINS"):
        assert k in keys, k
    secret = next(l.split("=", 1)[1] for l in text.splitlines() if l.startswith("JWT_SECRET="))
    assert secret == ""
    uri = next(l.split("=", 1)[1] for l in text.splitlines() if l.startswith("MONGODB_URI="))
    assert "@" not in uri  # no credentials in the template


def test_loads_the_real_env_example_file(tmp_path, monkeypatch):
    """Regression: empty CORS_ORIGINS / LOG_JSON / ENABLE_DOCS in a real .env file must parse."""
    monkeypatch.delenv("APP_ENV", raising=False)  # real env vars override .env (as in production)
    from app.core.config import Settings
    env = tmp_path / ".env"
    env.write_text((ROOT / ".env.example").read_text())
    s = Settings(_env_file=str(env))
    assert s.cors_origins == [] and s.log_json is None and s.enable_docs is None
    assert s.mongodb_db == "smart_timetable" and s.app_env == "development" and s.jwt_secret == ""


def test_env_file_values_are_parsed(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    from app.core.config import Settings
    env = tmp_path / ".env"
    env.write_text("APP_ENV=production\nCORS_ORIGINS=https://a.edu.pk,https://b.edu.pk\nLOG_JSON=false\n"
                   "ENABLE_DOCS=true\nMONGODB_URI=mongodb+srv://u:p@c.mongodb.net\nCELERY_ENABLED=true\n")
    s = Settings(_env_file=str(env))
    assert s.cors_origins == ["https://a.edu.pk", "https://b.edu.pk"]
    assert s.json_logs is False and s.docs_enabled is True and s.celery_enabled is True and s.is_production


def test_profile_files_parse(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    from app.core.config import Settings
    for name in ("development.env", "production.env"):
        s = Settings(_env_file=str(ROOT / "config" / name))
        assert s.app_env in ("development", "production")


def test_real_environment_overrides_env_file(tmp_path, monkeypatch):
    from app.core.config import Settings
    env = tmp_path / ".env"
    env.write_text("APP_ENV=development\nMONGODB_DB=from_file\n")
    monkeypatch.setenv("MONGODB_DB", "from_environment")
    monkeypatch.delenv("APP_ENV", raising=False)
    s = Settings(_env_file=str(env))
    assert s.mongodb_db == "from_environment" and s.app_env == "development"


def test_production_requires_smtp_email():
    with pytest.raises(ValueError, match="EMAIL_BACKEND must be smtp"):
        make_settings(app_env="production", mongodb_uri="mongodb://x", email_backend="console").check()
    with pytest.raises(ValueError, match="SMTP_HOST"):
        make_settings(email_backend="smtp", smtp_host="").check()


def test_jwt_secret_required_in_every_profile():
    for env in ("development", "test", "production"):
        with pytest.raises(ValueError, match="JWT_SECRET"):
            make_settings(app_env=env, jwt_secret="", mongodb_uri="mongodb://x").check()
