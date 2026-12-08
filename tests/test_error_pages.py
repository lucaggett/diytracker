"""Error pages, static asset URLs and the calendar's canton labels."""

import pytest
from sqlalchemy import event as sa_event

from diytracker.models import db
from diytracker.services.limits import limiter


@pytest.fixture
def raising_view(app, monkeypatch):
    """Make /about raise, with exceptions handled the way production does."""
    monkeypatch.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)

    def boom():
        raise RuntimeError("database is on fire")

    monkeypatch.setitem(app.view_functions, "public.about", boom)


class TestServerErrorPage:
    def test_renders_the_styled_page(self, client, raising_view):
        resp = client.get("/about")
        assert resp.status_code == 500
        assert b"Something went wrong on the server side." in resp.data
        assert b"/static/css/output.css?v=" in resp.data

    def test_renders_without_touching_the_database(self, app, client, raising_view):
        # The page used to extend base_public.html, whose footer queries the
        # database: a 500 caused by the database failed again while rendering.
        def no_queries(*_args, **_kw):
            raise AssertionError("the 500 page queried the database")

        with app.app_context():
            engine = db.engine
        sa_event.listen(engine, "before_cursor_execute", no_queries)
        try:
            resp = client.get("/about")
        finally:
            sa_event.remove(engine, "before_cursor_execute", no_queries)
        assert resp.status_code == 500
        assert b"Something went wrong on the server side." in resp.data

    def test_falls_back_to_plain_text(self, app, client, raising_view, monkeypatch):
        import diytracker.app as app_module

        def broken_template(*_args, **_kw):
            raise RuntimeError("template missing")

        monkeypatch.setattr(app_module, "render_template", broken_template)
        resp = client.get("/about")
        assert resp.status_code == 500
        assert resp.data == b"500 Internal Server Error"


def test_forbidden_page(client, make_user, login):
    login(make_user())  # not an admin
    resp = client.get("/admin")
    assert resp.status_code == 403
    assert b"You do not have access to this page." in resp.data


def test_rate_limited_page(client, monkeypatch):
    monkeypatch.setattr(
        "diytracker.blueprints.public.send_contact_email", lambda *a, **kw: None
    )
    data = {"name": "A", "email": "a@example.com", "message": "hi", "website": ""}
    limiter.enabled = True
    try:
        responses = [client.post("/about", data=data) for _ in range(8)]
    finally:
        limiter.enabled = False
    limited = [r for r in responses if r.status_code == 429]
    assert limited
    assert b"Too many requests" in limited[0].data


class TestStaticUrls:
    def test_each_asset_carries_its_own_version(self, client, make_user, login):
        login(make_user())
        html = client.get("/submit").data.decode()
        for path in (
            "css/output.css",
            "js/event_form.js",
            "vendor/choices/choices.min.js",
            "vendor/flatpickr/flatpickr.min.js",
            "vendor/choices/choices.min.css",
            "vendor/flatpickr/flatpickr.min.css",
        ):
            assert f"/static/{path}?v=" in html, path

    def test_no_third_party_script_origins(self, client, make_user, login):
        login(make_user())
        resp = client.get("/submit")
        assert "jsdelivr" not in resp.get_data(as_text=True)
        csp = resp.headers.get("Content-Security-Policy-Report-Only", "") + (
            resp.headers.get("Content-Security-Policy", "")
        )
        assert csp
        assert "jsdelivr" not in csp


class TestCalendarCantonNames:
    # One request per test: Flask-Babel caches the loaded catalog on the app
    # context, which the test fixture keeps open across requests.
    @pytest.mark.parametrize(
        ("path", "valais"),
        [("/fr/", "Valais"), ("/it/", "Vallese"), ("/en/", "Valais")],
    )
    def test_names_follow_the_page_language(self, client, path, valais):
        html = client.get(path).get_data(as_text=True)
        assert f'"VS": "{valais}"' in html
        assert '"LI": "Liechtenstein"' in html

    def test_default_locale_is_german(self, client):
        client.environ_base["HTTP_ACCEPT_LANGUAGE"] = "de"
        assert '"VS": "Wallis"' in client.get("/").get_data(as_text=True)
