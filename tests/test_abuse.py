"""The abuse guard, and the retired /set-language/ redirects.

Background: a client identifying as apache-httpd walked production hard in
July 2026, concentrating on /set-language/ because the switcher put one
crawlable link per locale on every page; later a proxy-pool scraper fetched
pages through harvested switcher URLs. The switcher now links straight to the
/fr/... pages and the old route answers 410 to everyone.
"""

import re

import pytest

BLOCKED_UA = "apache-httpd/4.5.13 (Java/1.8.0_292)"
ACCEPT_LANGUAGE = {"Accept-Language": "de-CH,de;q=0.9"}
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
    headers = {"User-Agent": BROWSER_UA, **ACCEPT_LANGUAGE}
    assert client.get("/", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "ua",
    [
        "Mozilla/5.0 (compatible; AhrefsBot/7.0; +http://ahrefs.com/robot/)",
        "Mozilla/5.0 (compatible; SERankingBacklinksBot/1.0)",
        "Mozilla/5.0 (compatible; Barkrowler/0.9; +https://babbar.tech/crawler)",
        "serpstatbot/2.1 (advanced backlink tracking bot)",
        "Mozilla/5.0 (compatible; MJ12bot/v1.4.8; http://mj12bot.com/)",
    ],
)
def test_seo_crawlers_are_refused_but_can_read_robots_txt(client, ua):
    assert client.get("/", headers={"User-Agent": ua}).status_code == 429
    robots = client.get("/robots.txt", headers={"User-Agent": ua})
    assert robots.status_code == 200
    name = re.search(r"AhrefsBot|SERank\w+|Barkrowler|serpstatbot|MJ12bot", ua)[0]
    banned = robots.get_data(as_text=True).split("Disallow: /\n")[0]
    assert f"User-agent: {name}\n" in banned


def test_chrome_without_chrome_headers_is_refused(app):
    # Not the client fixture: it always sends an Accept-Language.
    assert (
        app.test_client().get("/", headers={"User-Agent": BROWSER_UA}).status_code
        == 429
    )


@pytest.mark.parametrize(
    "headers",
    [
        {"User-Agent": BROWSER_UA, **ACCEPT_LANGUAGE},
        {"User-Agent": BROWSER_UA, "sec-ch-ua": '"Chromium";v="126"'},
        # No Chrome claim, or an openly declared bot: nothing to contradict.
        {
            "User-Agent": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; "
            "compatible; Googlebot/2.1; +http://www.google.com/bot.html) "
            "Chrome/158.0.0.0 Safari/537.36"
        },
        {
            "User-Agent": "facebookexternalhit/1.1 "
            "(+http://www.facebook.com/externalhit_uatext.php)"
        },
        {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Safari/605.1.15"
        },
        {"User-Agent": "iOS/27.2.1 (24B156) dataaccessd/1.0"},
    ],
)
def test_real_clients_are_not_taken_for_fake_chrome(app, headers):
    assert app.test_client().get("/", headers=headers).status_code == 200


def test_filtered_lists_are_closed_to_crawlers_but_feeds_are_not(client):
    lines = client.get("/robots.txt").get_data(as_text=True).splitlines()
    for prefix in ("", "/fr", "/it", "/en"):
        assert f"Disallow: {prefix}/bands/?" in lines
        assert f"Disallow: {prefix}/venues/?" in lines
    # Calendar apps may obey robots.txt; a rule here could end subscriptions.
    assert not any("calendar.ics" in line for line in lines)


def test_missing_user_agent_is_unaffected(client):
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
