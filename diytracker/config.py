"""Application configuration.

Single place where environment variables become Flask config. `create_app()`
in diytracker/app.py consumes a `Config` instance via `app.config.from_object`;
entrypoints that need overrides (tests, the TUI's alternate DB path)
build the instance themselves and mutate it before passing it in.

Environment variables read by `Config.from_env()` are documented in
`deploy/.env.example`.
"""

import os
from datetime import timedelta
from typing import ClassVar

from diytracker.paths import TRANSLATIONS_DIR
from diytracker.services.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES
from diytracker.services.uploads import ALLOWED_EXTENSIONS, UPLOAD_FOLDER


def _csv_env(name):
    """Comma-separated env var -> tuple of stripped, non-empty values."""
    return tuple(v.strip() for v in os.environ.get(name, "").split(",") if v.strip())


def email_settings():
    """(host, username, password) for outgoing mail, any of them "" if unset.

    Not a Flask config key like the rest of this module: mail is also sent
    from CLI jobs and after-commit hooks, outside a request, so
    services/mail.py must not depend on an app context to reach them. Kept here anyway so every os.environ read in the app still
    lives in one file.
    """
    return (
        os.environ.get("EMAIL_SERVER", ""),
        os.environ.get("EMAIL_USERNAME", ""),
        os.environ.get("EMAIL_PASSWORD", ""),
    )


class Config:
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    # Secure works over http://localhost in modern browsers, so dev logins are fine.
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = "Lax"
    UPLOAD_FOLDER = UPLOAD_FOLDER
    ALLOWED_EXTENSIONS = ALLOWED_EXTENSIONS
    SEND_FILE_MAX_AGE_DEFAULT = 31536000
    COMPRESS_ALGORITHM: ClassVar[list[str]] = ["br", "gzip"]
    BABEL_DEFAULT_LOCALE = DEFAULT_LOCALE
    BABEL_SUPPORTED_LOCALES: ClassVar[list[str]] = list(SUPPORTED_LOCALES)
    BABEL_TRANSLATION_DIRECTORIES = str(TRANSLATIONS_DIR)

    # Filled in by from_env() (or by a subclass / caller override).
    SQLALCHEMY_DATABASE_URI = "sqlite:///events.db"
    SECRET_KEY: str
    # Shared token for POST /api/ingest (external event sources). Unset =
    # endpoint disabled.
    INGEST_TOKEN = None
    # Canonical origin for <link rel="canonical">, og:url and JSON-LD URLs
    # (e.g. "https://diytracker.ch"). Empty = fall back to the request host
    # (dev/tests); production must set it so canonicals don't depend on headers.
    CANONICAL_HOST = ""
    # Extra User-Agent substrings / client IPs rejected with a 429 by
    # services/abuse.py, on top of its built-in list. Both exist so a new
    # abusive client can be shut out with an .env edit plus a restart, without
    # a code change and deploy.
    BLOCKED_USER_AGENTS: tuple[str, ...] = ()
    BLOCKED_IPS: tuple[str, ...] = ()
    # services/suspect_report.py: where the regular suspicious-traffic report
    # goes and how many days apart. 0 days = no report.
    SUSPECT_REPORT_TO = "info@diytracker.ch"
    SUSPECT_REPORT_INTERVAL_DAYS = 7
    # services/flyer_extract.py: reads an uploaded flyer into the submit
    # form. No key = the feature is off.
    ANTHROPIC_API_KEY = ""
    FLYER_MODEL = "claude-opus-5-5"

    # services/auto_approval.py: "off", "trial" (the queue shows what it would
    # publish) or "on" (it publishes after each scrape).
    AUTO_APPROVE = "trial"

    @classmethod
    def from_env(cls):
        cfg = cls()
        secret_key = os.environ.get("SECRET_KEY")
        if not secret_key:
            raise RuntimeError(
                "SECRET_KEY is not set. Copy deploy/.env.example to .env and fill it in."
            )
        cfg.SECRET_KEY = secret_key
        cfg.SQLALCHEMY_DATABASE_URI = os.environ.get(
            "DATABASE_URI", cls.SQLALCHEMY_DATABASE_URI
        )
        cfg.INGEST_TOKEN = os.environ.get("INGEST_TOKEN")
        cfg.CANONICAL_HOST = os.environ.get("CANONICAL_HOST", "")
        cfg.BLOCKED_USER_AGENTS = _csv_env("BLOCKED_USER_AGENTS")
        cfg.BLOCKED_IPS = _csv_env("BLOCKED_IPS")
        cfg.SUSPECT_REPORT_TO = os.environ.get(
            "SUSPECT_REPORT_TO", cls.SUSPECT_REPORT_TO
        )
        cfg.SUSPECT_REPORT_INTERVAL_DAYS = int(
            os.environ.get(
                "SUSPECT_REPORT_INTERVAL_DAYS", cls.SUSPECT_REPORT_INTERVAL_DAYS
            )
        )
        cfg.ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
        cfg.AUTO_APPROVE = (
            os.environ.get("AUTO_APPROVE", "").strip().lower() or cls.AUTO_APPROVE
        )
        cfg.FLYER_MODEL = os.environ.get("FLYER_MODEL", cls.FLYER_MODEL)
        return cfg


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    # The test client speaks plain http; Secure cookies would never be sent.
    SESSION_COOKIE_SECURE = False
    # Rapid-fire test requests look exactly like scraping; keep the detector
    # off except where a test enables it explicitly.
    SCRAPE_DETECTION_ENABLED = False
    SECRET_KEY = "test-secret-key"  # noqa: S105 - test config, never production

    __test__ = False  # not a pytest test class, despite the name

    def __init__(self, database_uri, translation_dir=None):
        self.SQLALCHEMY_DATABASE_URI = database_uri
        # Compiled catalogs aren't committed; the test fixtures compile the
        # .po files into a temp directory and point Babel at it.
        if translation_dir is not None:
            self.BABEL_TRANSLATION_DIRECTORIES = str(translation_dir)
