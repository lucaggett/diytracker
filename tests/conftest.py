"""Shared pytest fixtures.

The app is built once per session via the factory (`create_app(TestConfig)`),
which never loads .env, never starts the scraper thread, and applies the test
overrides (CSRF off, rate limiter off, scrape detector off) through config.

Schema is rebuilt per-test (drop_all/create_all) so tests are isolated.
"""

import contextlib
import functools
import os
import sys
import tempfile
from typing import ClassVar

import pytest
import werkzeug.security

# Make sure the project root is importable regardless of pytest's rootdir.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from diytracker import models as _models
from diytracker.app import create_app
from diytracker.config import TestConfig
from diytracker.models import Event, Submitter, Venue, db

# Production hashes with scrypt (~55 ms a call), and hundreds of tests create
# users. Tests check that hashing round-trips, not its cost, so hash cheaply;
# check_password_hash reads the method from the stored hash and needs no patch.
_models.generate_password_hash = functools.partial(
    werkzeug.security.generate_password_hash, method="pbkdf2:sha256:1"
)

# A shared temp-file DB (rather than sqlite:///:memory:) so every connection
# from the pool sees the same database.
_DB_FD, _DB_PATH = tempfile.mkstemp(suffix=".db", prefix="diytracker-test-")
os.close(_DB_FD)


def _compile_catalogs():
    """Compile translations/*/messages.po into a temp directory.

    The .mo files are build output and not committed, so the tests make their
    own from the .po files they are checking, never trusting (or writing)
    whatever happens to be compiled in the checkout.
    """
    from pathlib import Path

    from babel.messages.mofile import write_mo
    from babel.messages.pofile import read_po

    from diytracker.paths import TRANSLATIONS_DIR

    out = Path(tempfile.mkdtemp(prefix="diytracker-test-i18n-"))
    for po_path in TRANSLATIONS_DIR.glob("*/LC_MESSAGES/messages.po"):
        lang = po_path.parent.parent.name
        with po_path.open("rb") as f:
            catalog = read_po(f, locale=lang)
        mo_path = out / lang / "LC_MESSAGES" / "messages.mo"
        mo_path.parent.mkdir(parents=True)
        with mo_path.open("wb") as f:
            write_mo(f, catalog)
    return out


_I18N_DIR = _compile_catalogs()

# Production caches in files under CACHE_DIR so gunicorn workers share it.
# Tests must not: they would write to (and clear) the checkout's real cache,
# and parallel test processes would clear each other's entries mid-test.
# The constructor config wins over app.config, so override it here.
from diytracker.services.cache import cache as _cache

_cache.config = {**_cache.config, "CACHE_TYPE": "SimpleCache"}

_app = create_app(TestConfig(f"sqlite:///{_DB_PATH}", translation_dir=_I18N_DIR))

# Tests hammer /login far past the brute-force limit. Disabled via the live
# attribute (not RATELIMIT_ENABLED) so the rate-limit test can flip it back
# on for one request burst — config-level disable can't be re-enabled at
# runtime.
from diytracker.services.limits import limiter as _limiter

_limiter.enabled = False


def pytest_unconfigure(config):
    import shutil

    with contextlib.suppress(OSError):
        os.unlink(_DB_PATH)
    shutil.rmtree(_I18N_DIR, ignore_errors=True)


@pytest.fixture
def app(tmp_path):
    flask_app = _app
    # Per-test upload folder so flyer uploads never touch the real tree.
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    flask_app.config["UPLOAD_FOLDER"] = str(upload_dir)

    with flask_app.app_context():
        db.drop_all()
        db.create_all()
        # create_all from the models, not the migrations, for speed:
        # tests/test_migrations.py checks that the two produce the same schema.
        # Then the seed that `flask init-db` runs on a real database.
        from diytracker.services.genre_catalog import seed_taxonomy

        seed_taxonomy()
        db.session.commit()
        try:
            yield flask_app
        finally:
            db.session.remove()
            db.drop_all()
            # Caching is process-global; clear it between tests.
            from diytracker.services.cache import cache

            cache.clear()


@pytest.fixture(autouse=True)
def _isolate_scrape_state(tmp_path, monkeypatch):
    # The scraper shares its lock, progress and last-run time through files in
    # instance/; keep every test's copies out of the real checkout.
    from diytracker.services import scraper

    monkeypatch.setattr(scraper, "LAST_SCRAPE_FILE", tmp_path / "last_scrape.txt")
    monkeypatch.setattr(scraper, "PROGRESS_FILE", tmp_path / "scrape_progress.json")
    monkeypatch.setattr(scraper, "LOCK_FILE", tmp_path / "scrape.lock")


@pytest.fixture
def client(app):
    test_client = app.test_client()
    # Tests assert English flash messages; without this the locale falls back
    # to the default ('de') and the assertions would hit translated strings.
    test_client.environ_base["HTTP_ACCEPT_LANGUAGE"] = "en"
    return test_client


# --- Model factories --------------------------------------------------------


@pytest.fixture
def make_user(app):
    def _make(
        email="user@example.com",
        password="password123",
        is_admin=False,
        is_promoter=False,
        can_submit=True,
    ):
        user = Submitter(email=email)
        user.is_admin = is_admin
        user.is_promoter = is_promoter
        # Most tests act as a submitter; band-only accounts opt out.
        user.can_submit = can_submit
        if password:
            user.set_password(password)
        db.session.add(user)
        db.session.commit()
        return user

    return _make


@pytest.fixture
def admin(make_user):
    return make_user(email="admin@example.com", password="adminpass", is_admin=True)


@pytest.fixture
def make_venue(app):
    def _make(name="Kasheme", city="Zürich", plz="8001", canton="ZH", **kw):
        venue = Venue(name=name, city=city, plz=plz, canton=canton, **kw)
        db.session.add(venue)
        db.session.commit()
        return venue

    return _make


@pytest.fixture
def make_event(app, make_venue):
    from datetime import datetime, time, timedelta

    from diytracker.services.genre_catalog import resolve_genres, set_event_genres

    def _make(
        name="Test Show",
        venue=None,
        days_from_now=10,
        genre="Punk",
        acts="Band A, Band B",
        **kw,
    ):
        if venue is None:
            venue = make_venue()
        date = datetime.now() + timedelta(days=days_from_now)
        doors = time(19, 0)
        ev = Event(
            name=name,
            date=date,
            doors=doors,
            acts=acts,
            ticket_price=kw.pop("ticket_price", "20"),
            ticket_link=kw.pop("ticket_link", ""),
            venue_id=venue.id,
            **kw,
        )
        # *genre* is genre text, as a form or scraper would give it.
        set_event_genres(ev, resolve_genres(genre or ""))
        db.session.add(ev)
        db.session.commit()
        return ev

    return _make


@pytest.fixture
def make_label(app):
    from diytracker.models import Label
    from diytracker.services.labels import unique_slug

    def _make(promoter, name="Cool Label", **kw):
        label = Label(name=name, slug=unique_slug(name), promoter_id=promoter.id, **kw)
        db.session.add(label)
        db.session.commit()
        return label

    return _make


@pytest.fixture
def login(client):
    """Log a user in by setting the session cookie directly."""

    def _login(user):
        from flask import g

        with client.session_transaction() as sess:
            sess["user_id"] = user.id
        # The app fixture holds one app context open for the whole test, so
        # flask.g (and current_user()'s cache on it) outlives each request:
        # switching users mid-test would otherwise keep the previous one.
        g.pop("_current_user", None)
        return user

    return _login


# --- Outgoing mail ----------------------------------------------------------


class FakeSMTP:
    """Stand-in for smtplib.SMTP_SSL as a context manager.

    Lives here rather than in each mail test because all outgoing mail now
    goes through services/mail.py, so there is one thing to patch.
    """

    instances: ClassVar[list] = []

    def __init__(self, host, port, context=None):
        self.host = host
        self.port = port
        self.login_args = None
        self.sent_message = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, username, password):
        self.login_args = (username, password)

    def send_message(self, msg):
        self.sent_message = msg


class BrokenSMTP(FakeSMTP):
    def login(self, username, password):
        raise ConnectionError("smtp down")


@pytest.fixture
def fake_smtp(monkeypatch):
    """Credentials in the environment and SMTP_SSL replaced; yields the class
    so a test can read `.instances`. Pass a subclass via `use()` to simulate
    a failing server."""
    from diytracker.services import mail

    monkeypatch.setenv("EMAIL_SERVER", "smtp.example.com")
    monkeypatch.setenv("EMAIL_USERNAME", "bot@example.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "hunter2")
    FakeSMTP.instances.clear()

    def use(cls):
        monkeypatch.setattr(mail.smtplib, "SMTP_SSL", cls)
        return cls

    use(FakeSMTP)
    FakeSMTP.use = staticmethod(use)
    yield FakeSMTP
    FakeSMTP.instances.clear()
