"""The enforced Content-Security-Policy and the pages under it.

The policy allows scripts from 'self' and inline <script> elements carrying
the response's nonce, and nothing else: an inline on…= handler, or an inline
script without the nonce, simply doesn't run in the browser. These tests
render the pages and fail on either, so a template can't quietly lose its JS.
"""

import re

import pytest

from diytracker.models import ScrapedEvent, db

HANDLER_RE = re.compile(r"<[^>]*\son[a-z]+\s*=", re.IGNORECASE)
INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\ssrc=)([^>]*)>", re.IGNORECASE)


def _nonce(resp):
    csp = resp.headers["Content-Security-Policy"]
    script_src = next(p for p in csp.split("; ") if p.startswith("script-src"))
    return script_src.split("'nonce-")[1].split("'")[0]


def _assert_csp_clean(resp, path, expect=()):
    assert resp.status_code == 200, (path, resp.status_code)
    html = resp.get_data(as_text=True)
    handler = HANDLER_RE.search(html)
    assert handler is None, f"{path}: inline handler {handler.group(0)[:120]!r}"
    nonce = _nonce(resp)
    for attrs in INLINE_SCRIPT_RE.findall(html):
        assert f'nonce="{nonce}"' in attrs, (
            f"{path}: inline <script{attrs}> lacks the nonce"
        )
    # The converted behaviour actually renders, so the checks above aren't
    # passing on a page that lost the elements.
    for marker in expect:
        assert marker in html, f"{path}: {marker} missing"


@pytest.fixture
def content(make_user, make_venue, make_event, make_label):
    promoter = make_user(email="promoter@example.com", is_promoter=True)
    label = make_label(promoter)
    event = make_event(name="Doom Night", genre="Metal", label_id=label.id)
    db.session.add(
        ScrapedEvent(
            source="eventbot",
            url="https://example.org/1",
            title="Queued Show",
            start_date=event.date.date(),
            venue_name="Kasheme",
            city="Zürich",
            region="ZH",
        )
    )
    # Flagged as a possible duplicate: fills /queue/duplicates.
    db.session.add(
        ScrapedEvent(
            source="eventbot",
            url="https://example.org/2",
            title="Doom Night",
            start_date=event.date.date(),
            venue_name="Kasheme",
            city="Zürich",
            region="ZH",
            needs_review=True,
        )
    )
    make_venue(name="Empty Room", city="Bern", plz="3000", canton="BE")
    db.session.commit()
    return {"event": event, "label": label, "promoter": promoter}


def test_public_pages(client, content):
    event, label = content["event"], content["label"]
    _assert_csp_clean(client.get("/"), "/", expect=('id="close-filters"', "event-item"))
    paths = [
        "/fr/",
        "/zuerich/",
        "/genre/metal/",
        f"/events/{event.id}/",
        f"/venues/{event.venue_id}/",
        "/map",
        f"/label/{label.slug}/",
        "/archive/",
        "/help",
        "/about",
        "/search?q=doom",
        "/de/impressum",
    ]
    for path in paths:
        _assert_csp_clean(client.get(path), path)


def test_backstage_pages(client, admin, login, content):
    event = content["event"]
    login(admin)
    pages = {
        "/admin": ("data-confirm",),
        "/queue": ("data-confirm", "data-toggle-edit", "data-prompt-reason"),
        "/queue/duplicates": ("data-confirm",),
        "/admin/venues": ("data-confirm",),
        "/genres": ("data-confirm",),
        "/submit": (),
        f"/admin/edit_event/{event.id}": (),
    }
    for path, expect in pages.items():
        _assert_csp_clean(client.get(path), path, expect)


def test_promoter_dashboard(client, login, content):
    login(content["promoter"])
    _assert_csp_clean(client.get("/promoter/"), "/promoter/", ("data-confirm",))


def test_csp_report_is_logged(client, caplog):
    report = {
        "csp-report": {
            "document-uri": "https://diytracker.ch/",
            "violated-directive": "script-src-attr",
            "blocked-uri": "inline",
            "unexpected": "x" * 5000,
        }
    }
    resp = client.post(
        "/csp-report",
        json=report,
        headers={"Content-Type": "application/csp-report"},
    )
    assert resp.status_code == 204
    logged = [r.getMessage() for r in caplog.records if "csp-report" in r.getMessage()]
    assert len(logged) == 1
    assert "script-src-attr" in logged[0]
    assert "unexpected" not in logged[0]


def test_csp_report_ignores_junk(client):
    assert client.post("/csp-report", data=b"not json").status_code == 204
    assert client.post("/csp-report", json=["a"]).status_code == 204
