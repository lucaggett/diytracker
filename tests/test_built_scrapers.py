"""/admin/scrapers: the switches, the builder and what its scrapers put in the
queue. Offline: fetch_text is replaced, except where a local server stands in.
"""

import threading
from datetime import date, time, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from diytracker.blueprints import scrapers
from diytracker.models import ScrapedEvent, Scraper, SkippedUrl, db
from diytracker.services import scrape_events, scraper, venue_sources
from diytracker.services.built_scrapers import dates, feeds, fetch, run
from diytracker.services.built_scrapers.dates import parse_date, parse_time
from diytracker.services.built_scrapers.extract import (
    ConfigError,
    check_block,
    check_config,
    extract,
)
from diytracker.services.built_scrapers.fetch import FetchError
from diytracker.services.built_scrapers.page import clean, render
from diytracker.services.venue import merge_group

TODAY = date(2026, 12, 1)
SOON = date.today() + timedelta(days=20)
URL = "https://v.example/"
PAGE = "<ul>" + "".join(
    f"<li><a href='/{n}'><b>{n}</b></a> <i>{SOON} 20:00</i></li>"
    for n in ("Eins", "Zwei", "Pub Quiz")
)
CONFIG = {
    "item": "li",
    "fields": {"title": "b", "date": "i", "link": "a"},
    "block": {"title": ["pub quiz"]},
}


@pytest.fixture(autouse=True)
def site(monkeypatch, tmp_path):
    """{address: html} of the pages that exist."""
    pages = {URL: PAGE}

    def fake(url, session=None):
        if url not in pages:
            raise FetchError("gone")
        return pages[url], url

    for module in (scrapers, run, feeds):
        monkeypatch.setattr(module, "fetch_text", fake)
    monkeypatch.setattr(scrapers, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(run.time, "sleep", lambda _s: None)
    return pages


@pytest.fixture
def built(make_venue):
    row = Scraper(
        key="web-halle",
        kind="html",
        enabled=True,
        url=URL,
        config=CONFIG,
        venue=make_venue(name="Halle"),
    )
    db.session.add(row)
    db.session.commit()
    return row


def _titles():
    return sorted(e.title for e in ScrapedEvent.query)


@pytest.mark.parametrize(
    ("text", "day", "clock"),
    [
        ("Sa, 5. März 2027, 20 Uhr", date(2027, 3, 5), time(20)),
        ("samedi 1er août 2027 20h30", date(2027, 8, 1), time(20, 30)),
        ("13.02.2027 20:30", date(2027, 2, 13), time(20, 30)),
        ("Fr 15.1.", date(2027, 1, 15), None),  # no year: the coming one
        ("20. Nov.", date(2026, 11, 20), None),  # just over: stays in the past
        ("Marktgasse 5", None, None),
        ("31.02.2027", None, None),
    ],
)
def test_dates(text, day, clock):
    assert parse_date(text, TODAY) == day
    assert parse_time(text) == clock


def test_iso_times_in_utc_become_local():
    assert dates.parse_iso("2027-01-05T19:00:00Z") == (date(2027, 1, 5), time(20))


def test_bad_configs_are_refused():
    with pytest.raises(ConfigError):
        extract({"item": "div[", "fields": {}}, "<div>", URL)
    with pytest.raises(ConfigError):
        check_config({"item": "", "fields": {}})
    with pytest.raises(ConfigError, match="link"):
        check_config({"item": "li", "fields": {}, "detail": {"time": "p"}})
    # An empty text is contained in everything.
    assert check_block({"block": {"title": [" "], "x": ["a"]}}) == {}


def test_feeds():
    ical = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Show\r\n"
        "DTSTART:20270105T190000Z\r\nDTEND:20270106T020000Z\r\n"
        "BEGIN:VALARM\r\nDESCRIPTION:Reminder\r\nEND:VALARM\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nSUMMARY:Festival\r\nDTSTART;VALUE=DATE:20270710\r\n"
        "DTEND;VALUE=DATE:20270713\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nSUMMARY:Off\r\nDTSTART;VALUE=DATE:20270711\r\n"
        "STATUS:CANCELLED\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    show, festival = feeds.read_ical(ical, URL)
    assert (show["date"], show["time"]) == (date(2027, 1, 5), time(20))
    assert (show["end_date"], show["description"]) == (date(2027, 1, 5), "")
    assert (festival["time"], festival["end_date"]) == (None, date(2027, 7, 12))

    jsonld = """<script type="application/ld+json">{"@graph": [
      {"@type": "MusicEvent", "name": "A &amp; B", "startDate": "2027-01-05T20:00:00+01:00",
       "url": "/e/1", "offers": {"price": 20}, "performer": [{"name": "A"}, {"name": "B"}]},
      {"@type": "Event", "name": "Off", "startDate": "2027-01-06",
       "eventStatus": "https://schema.org/EventCancelled"}]}</script>"""
    (row,) = feeds.read_jsonld(jsonld, URL)
    assert (row["title"], row["time"], row["price"]) == ("A & B", time(20), "20")
    assert (row["link"], row["performers"]) == ("https://v.example/e/1", "A, B")

    rss = """<?xml version="1.0"?><rss><channel><item><title>05.03.2027 Konzert</title>
      <guid>https://v.example/k</guid>
      <description><![CDATA[<b>Türe</b> 20:00]]></description></item></channel></rss>"""
    (row,) = feeds.read_rss(rss, URL)
    assert (row["date"], row["time"]) == (date(2027, 3, 5), time(20))
    assert row["link"] == "https://v.example/k"
    assert feeds.find_feeds(rss, URL, None)[0]["kind"] == "rss"


def test_shown_page_runs_nothing():
    nasty = """<head><base href="/sub/"><meta http-equiv=refresh content="0;url=//evil">
    <script>alert(1)</script></head><body onload="x()"><a href=" JavaScript:x()">a</a>
    <iframe src=x></iframe><table><tr><td onclick=x>cell</table></body>"""
    shown = render(nasty, "https://v.example/page", "let a = 1 < 2;", "n0nce")
    soup = BeautifulSoup(shown, "html5lib")
    assert [s.get("nonce") for s in soup.select("script")] == ["n0nce"]
    assert not soup.select("iframe, meta[http-equiv]")
    assert not [a for t in soup.find_all(True) for a in t.attrs if a.startswith("on")]
    assert "href" not in soup.a.attrs
    assert clean(nasty).select("table > tbody > tr > td")  # as browsers build it


@pytest.fixture
def local_server():
    """Starts servers that answer with a given handler; yields (start, asked)."""
    asked, servers = [], []

    def start(host, redirect=None):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(f"{host}{self.path}")
                self.send_response(302 if redirect else 200)
                if redirect:
                    self.send_header("Location", redirect)
                self.end_headers()
                if not redirect:
                    self.wfile.write(b"User-agent: *\nDisallow: /secret")

            def log_message(self, *args):
                pass

        server = HTTPServer((host, 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://{host}:{server.server_port}/"

    yield start, asked
    for server in servers:
        server.shutdown()
        server.server_close()


def test_private_addresses_are_never_asked(local_server, monkeypatch):
    start, asked = local_server
    target = start("127.0.0.1")
    with pytest.raises(FetchError, match="public internet"):
        fetch.fetch_text(target)
    # Nor through a redirect from an address that counts as public.
    monkeypatch.setattr(fetch, "is_public_address", lambda a: a == "127.0.0.2")
    with pytest.raises(FetchError, match="public internet"):
        fetch.fetch_text(start("127.0.0.2", redirect=target))
    assert not [a for a in asked if a.startswith("127.0.0.1")]
    with pytest.raises(FetchError):
        fetch.fetch_text("file:///etc/passwd")


def test_robots_and_the_time_limit_are_respected(local_server, monkeypatch):
    start, _asked = local_server
    url = start("127.0.0.1")
    monkeypatch.setattr(fetch, "is_public_address", lambda _a: True)
    assert "Disallow" in fetch.fetch_text(url)[0]
    with pytest.raises(FetchError, match="robots"):
        fetch.fetch_text(f"{url}secret")
    with fetch.open_session(-1) as session, pytest.raises(FetchError, match="slow"):
        fetch.fetch_text(url, session)


def test_only_admins_get_in(client, login, make_user, built):
    login(make_user())
    for path in ("", "new", f"{built.id}/", f"{built.id}/page"):
        assert client.get(f"/admin/scrapers/{path}").status_code in (302, 403)
    for path in ("web-halle/switch?on=0", f"{built.id}/run", f"{built.id}/delete"):
        assert client.post(f"/admin/scrapers/{path}").status_code in (302, 403)
    assert Scraper.query.one().enabled


def test_build_save_run_and_delete(client, login, admin, make_venue):
    login(admin)
    venue = make_venue(name="Halle", address="Weg 1")
    made = client.post("/admin/scrapers/new", data={"url": URL, "venue_id": venue.id})
    row = Scraper.query.one()
    assert (row.key, row.enabled) == ("web-halle", False)
    base = f"/admin/scrapers/{row.id}/"
    assert made.location.endswith(base)
    assert client.get(base).status_code == 200

    page = client.get(f"{base}page")
    assert page.headers["Content-Security-Policy"].startswith("sandbox allow-scripts;")
    assert page.headers["X-Frame-Options"] == "SAMEORIGIN"

    choice = {"kind": "html", "config": CONFIG}
    shown = client.post(f"{base}preview", json=choice).json
    assert (shown["good"], shown["blocked"], shown["skipped"]) == (2, 1, 0)
    assert shown["rows"][0]["time"] == "20:00"
    no_date = {"kind": "html", "config": {"item": "li", "fields": {"title": "b"}}}
    assert client.post(f"{base}save", json=no_date).status_code == 422
    assert client.post(f"{base}save", json=choice).status_code == 200
    assert row.enabled

    client.post(f"{base}run")
    assert _titles() == ["Eins", "Zwei"]
    event = ScrapedEvent.query.filter_by(title="Eins").one()
    assert (event.venue_name, event.street_address) == ("Halle", "Weg 1")
    assert (event.source, event.url) == ("web-halle", "https://v.example/Eins")
    assert row.last_count == 3  # blocking is not the site falling silent
    client.post(f"{base}run")
    assert ScrapedEvent.query.count() == 2

    assert "Halle" in client.get("/admin/scrapers/").get_data(as_text=True)
    client.post(f"{base}delete")
    assert Scraper.query.count() == 0
    assert ScrapedEvent.query.count() == 2


def test_unreachable_page_is_reported_in_the_form(client, login, admin, make_venue):
    login(admin)
    data = {"url": "https://v.example/nope", "venue_id": make_venue().id}
    assert "gone" in client.post("/admin/scrapers/new", data=data).get_data(True)
    assert Scraper.query.count() == 0


def test_details_come_from_the_events_own_pages(built, site):
    built.config = CONFIG | {"detail": {"price": ".p"}}
    site["https://v.example/Eins"] = "<p class=p>25.-</p>"
    rows, found = run.collect(built, set(), 40)
    # The page of "Zwei" is gone: it is staged without details.
    assert {r["title"]: r["ticket_price"] for r in rows} == {"Eins": "25", "Zwei": ""}
    assert found == 3
    # Known events are not opened again.
    assert run.collect(built, {f"{URL}Eins", f"{URL}Zwei"}, 40)[0] == []
    # Out of time: new events wait for the next run.
    del site["https://v.example/Eins"]
    assert run.collect(built, set(), -1)[0] == []


def test_a_link_shared_by_all_events_identifies_none(built, site):
    site[URL] = PAGE.replace("/Eins", "/tickets").replace("/Zwei", "/tickets")
    rows, _found = run.collect(built, set(), 40)
    assert [r["url"] for r in rows] == [None, None]
    assert len({r["source_id"] for r in rows}) == 2


@pytest.fixture
def coded(monkeypatch):
    """One coded source, and no aggregators."""
    asked = []

    def fetcher():
        asked.append("testvenue")
        return [
            {
                "source": "testvenue",
                "title": "Coded",
                "start_date": str(SOON),
                "source_id": "1",
            }
        ]

    source = SimpleNamespace(
        key="testvenue",
        is_listing=True,
        fetcher=fetcher,
        venue=SimpleNamespace(name="Coded Venue", city="Bern", as_fields=dict),
    )
    for module in (venue_sources, scrapers):
        monkeypatch.setattr(module, "get_sources", lambda: (source,))
    monkeypatch.setattr(scrape_events, "get_sitemap_event_urls", lambda *_a, **_k: [])
    monkeypatch.setattr(scrape_events, "get_petzi_event_urls", list)
    return SimpleNamespace(asked=asked, source=source)


def test_scheduled_run_reads_both_kinds_and_respects_switches(
    app, client, login, admin, built, coded
):
    login(admin)
    assert scraper._scrape_and_import(app)["created"] == 3
    assert _titles() == ["Coded", "Eins", "Zwei"]
    rows = {r.key: r for r in Scraper.query}
    assert set(rows) == {"web-halle", "testvenue", "metalgigs", "petzi"}
    assert (rows["testvenue"].last_count, rows["web-halle"].last_count) == (1, 3)

    for key in ("testvenue", "web-halle"):
        client.post(f"/admin/scrapers/{key}/switch?on=0")
    coded.asked.clear()
    ScrapedEvent.query.delete()
    db.session.commit()
    assert scraper._scrape_and_import(app)["created"] == 0
    assert coded.asked == []
    assert client.post("/admin/scrapers/nope/switch?on=0").status_code == 404


def test_failures_are_recorded_and_stop_nobody(app, built, coded, site):
    def broken():
        raise ValueError("new markup")

    coded.source.fetcher = broken
    assert scraper._scrape_and_import(app)["created"] == 2
    assert Scraper.query.filter_by(key="testvenue").one().last_error == (
        "ValueError: new markup"
    )
    site.clear()
    assert scraper._scrape_and_import(app) is not None
    assert built.last_error == "gone"
    assert built.last_good_count == 3


def test_merging_venues_keeps_the_scraper(built, make_venue):
    survivor = make_venue(name="Halle 1")
    merge_group(survivor, [built.venue])
    db.session.commit()
    assert Scraper.query.one().venue_id == survivor.id


def test_blocklist_of_a_coded_scraper(app, client, login, admin, coded, monkeypatch):
    login(admin)
    url = "https://petzi.example/en/events/1"
    read = []

    def parse(address):
        read.append(address)
        return {
            "source": "petzi",
            "url": address,
            "title": "Comedy Café",
            "styles": "concert",
            "start_date": str(SOON),
        }

    monkeypatch.setattr(scrape_events, "get_petzi_event_urls", lambda: [url])
    monkeypatch.setattr(scrape_events, "parse_petzi_event", parse)
    page = "/admin/scrapers/petzi/blocklist"
    client.post(page, data={"title": "quiz, CAFE, ", "styles": ""})
    assert Scraper.query.one().config == {"block": {"title": ["quiz", "CAFE"]}}
    assert Scraper.query.one().enabled
    assert "quiz, CAFE" in client.get(page).get_data(as_text=True)
    assert "(2)" in client.get("/admin/scrapers/").get_data(as_text=True)

    # Only petzi's shows are dropped, and the page isn't downloaded every run.
    for _run in range(2):
        scraper._scrape_and_import(app)
    assert _titles() == ["Coded"]
    assert read == [url]

    # An emptied list lets the show back in.
    client.post(page, data={})
    assert SkippedUrl.query.count() == 0
    scraper._scrape_and_import(app)
    assert _titles() == ["Coded", "Comedy Café"]

    assert client.post(page, data={"title": "x" * 201}).status_code == 200
    assert Scraper.query.filter_by(key="petzi").one().config == {}
    assert client.get("/admin/scrapers/nope/blocklist").status_code == 404
