"""Development and production settings read from environment variables."""

import importlib

import pytest
from django.core.exceptions import ImproperlyConfigured


def test_development_settings_read_hosts_from_environment(monkeypatch):
    monkeypatch.setenv("POSTGRES_DB", "mampio")
    monkeypatch.setenv("POSTGRES_USER", "mampio")
    monkeypatch.setenv("POSTGRES_PASSWORD", "mampio")
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,dev.example.test")
    monkeypatch.setenv("DJANGO_CSRF_TRUSTED_ORIGINS", "https://dev.example.test")

    development = importlib.import_module("project.settings.development")
    development = importlib.reload(development)

    assert development.ALLOWED_HOSTS == ["localhost", "127.0.0.1", "dev.example.test"]
    assert development.CSRF_TRUSTED_ORIGINS == ["https://dev.example.test"]


def test_development_settings_strip_port_from_allowed_hosts(monkeypatch):
    monkeypatch.setenv("POSTGRES_DB", "mampio")
    monkeypatch.setenv("POSTGRES_USER", "mampio")
    monkeypatch.setenv("POSTGRES_PASSWORD", "mampio")
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost:8000,127.0.0.1:8000")

    development = importlib.import_module("project.settings.development")
    development = importlib.reload(development)

    assert development.ALLOWED_HOSTS == ["localhost", "127.0.0.1"]


def test_persistent_postgres_connections_are_health_checked(monkeypatch):
    from project.settings.base import postgres_database_from_environment

    monkeypatch.setenv("POSTGRES_DB", "mampio")
    monkeypatch.setenv("POSTGRES_USER", "mampio")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-password")
    config = postgres_database_from_environment()
    assert config["CONN_MAX_AGE"] == 600
    assert config["CONN_HEALTH_CHECKS"] is True


def _production_environment(monkeypatch):
    for name, value in {
        "DJANGO_SECRET_KEY": "secret",
        "DJANGO_ALLOWED_HOSTS": "mampio.example.test",
        "DJANGO_CSRF_TRUSTED_ORIGINS": "https://mampio.example.test",
        "POSTGRES_DB": "mampio",
        "POSTGRES_USER": "mampio",
        "POSTGRES_PASSWORD": "mampio",
        "POSTGRES_HOST": "postgres",
        "DJANGO_DEFAULT_FROM_EMAIL": "Mampio <noreply@example.test>",
        "EMAIL_HOST": "smtp.example.test",
    }.items():
        monkeypatch.setenv(name, value)


def test_production_settings_send_mail_over_smtp(monkeypatch):
    _production_environment(monkeypatch)

    production = importlib.reload(importlib.import_module("project.settings.production"))

    assert production.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
    assert production.EMAIL_HOST == "smtp.example.test"
    assert production.DEFAULT_FROM_EMAIL == "Mampio <noreply@example.test>"


def test_production_settings_require_an_smtp_host(monkeypatch):
    _production_environment(monkeypatch)
    monkeypatch.delenv("EMAIL_HOST")

    with pytest.raises(ImproperlyConfigured, match="EMAIL_HOST"):
        importlib.reload(importlib.import_module("project.settings.production"))


def test_production_logs_request_errors_with_traceback_to_stderr(monkeypatch, capsys):
    import logging
    import logging.config

    from django.conf import settings
    from django.utils.log import configure_logging

    _production_environment(monkeypatch)
    production = importlib.reload(importlib.import_module("project.settings.production"))
    try:
        logging.config.dictConfig(production.LOGGING)
        try:
            raise RuntimeError("recipe exploded")
        except RuntimeError:
            logging.getLogger("django.request").error("Internal Server Error: /recipes/", exc_info=True)
        logging.getLogger("django.request").info("not shown")
    finally:
        configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)

    stderr = capsys.readouterr().err
    assert "Internal Server Error: /recipes/" in stderr
    assert "Traceback" in stderr and "RuntimeError: recipe exploded" in stderr
    assert "not shown" not in stderr


def test_production_without_sentry_dsn_does_not_start_sentry(monkeypatch, mocker):
    _production_environment(monkeypatch)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    init = mocker.patch("sentry_sdk.init")

    importlib.reload(importlib.import_module("project.settings.production"))

    init.assert_not_called()


def test_production_with_sentry_dsn_reports_errors_without_personal_data(monkeypatch, mocker):
    _production_environment(monkeypatch)
    monkeypatch.setenv("SENTRY_DSN", "https://key@sentry.example.test/1")
    monkeypatch.delenv("SENTRY_ENVIRONMENT", raising=False)
    init = mocker.patch("sentry_sdk.init")

    importlib.reload(importlib.import_module("project.settings.production"))

    # import_module runs the module too when no earlier test imported it, so init may run twice.
    init.assert_called()
    options = init.call_args.kwargs
    assert options["dsn"] == "https://key@sentry.example.test/1"
    assert options["send_default_pii"] is False
    assert options["environment"] == "production"
    assert 0 < options["traces_sample_rate"] <= 0.1


def test_production_sentry_environment_comes_from_the_environment(monkeypatch, mocker):
    _production_environment(monkeypatch)
    monkeypatch.setenv("SENTRY_DSN", "https://key@sentry.example.test/1")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "staging")
    init = mocker.patch("sentry_sdk.init")

    importlib.reload(importlib.import_module("project.settings.production"))

    assert init.call_args.kwargs["environment"] == "staging"
