"""The abuse guard, and the retired /set-language/ redirects.

Background: a client identifying as apache-httpd walked production hard in
July 2026, concentrating on /set-language/ because the switcher put one
crawlable link per locale on every page; later a proxy-pool scraper fetched
pages through harvested switcher URLs. The switcher now links straight to the
/fr/... pages and the old route answers 410 to everyone.
"""

BLOCKED_UA = "apache-httpd/4.5.13 (Java/1.8.0_292)"
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


# --------------------------------------------------------------------------
# Blocked clients
# --------------------------------------------------------------------------


def test_blocked_user_agent_gets_429(client):
    resp = client.get("/", headers={"User-Agent": BLOCKED_UA})
    assert resp.status_code == 429
    assert resp.headers["Retry-After"]
    assert resp.mimetype == "text/plain"


def test_blocked_user_agent_match_is_case_insensitive(client):
    assert client.get("/", headers={"User-Agent": "Apache-HttpD/5"}).status_code == 429


def test_browser_user_agent_is_unaffected(client):
    assert client.get("/", headers={"User-Agent": BROWSER_UA}).status_code == 200


def test_missing_user_agent_is_unaffected(client):
    # Absent UA is the detector's business (it scores it), not the guard's.
    assert client.get("/", headers={"User-Agent": ""}).status_code == 200


def test_api_blueprint_is_exempt(client):
    # /api/ingest is token-authenticated and meant to be called by scripts, so
    # an HTTP-library user agent there is expected rather than abusive.
    resp = client.post("/api/ingest", headers={"User-Agent": BLOCKED_UA}, json={})
    assert resp.status_code != 429


def test_blocked_client_never_reaches_the_page(client):
    body = client.get("/", headers={"User-Agent": BLOCKED_UA}).get_data(as_text=True)
    assert "<html" not in body.lower()


# --------------------------------------------------------------------------
# /set-language/ is retired
# --------------------------------------------------------------------------


def test_robots_still_disallows_set_language(client):
    body = client.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /set-language/" in body


def test_no_page_links_to_set_language(client):
    for path in ("/", "/fr/about", "/no/such/page"):
        assert "/set-language/" not in client.get(path).get_data(as_text=True)


def test_set_language_is_gone_for_everyone(client):
    for path, headers in (
        ("/set-language/it?next=/it/events/901/", {"User-Agent": BROWSER_UA}),
        ("/set-language/fr", {"Sec-Fetch-Site": "same-origin"}),
        ("/set-language/xx", {}),
    ):
        resp = client.get(path, headers=headers)
        assert resp.status_code == 410, path
        assert resp.mimetype == "text/plain"
        assert "Location" not in resp.headers
        assert resp.headers["X-Robots-Tag"] == "noindex"
    with client.session_transaction() as sess:
        assert "lang" not in sess
