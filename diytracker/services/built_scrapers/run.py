"""Reading a scraper built in the browser into rows for ingest_event()."""

import time
from collections import Counter
from datetime import date, timedelta

from diytracker.models import ScrapedEvent
from diytracker.services.built_scrapers.extract import (
    extract,
    extract_detail,
    is_blocked,
)
from diytracker.services.built_scrapers.feeds import READERS
from diytracker.services.built_scrapers.fetch import (
    FetchError,
    fetch_text,
    open_session,
)
from diytracker.services.venue import normalize_name
from diytracker.services.venue_parsers import _price, _source_id

MAX_URL = 300  # ScrapedEvent.url; a cut-off address leads nowhere


def read_rows(kind, url, feed_url, config, session, page=None):
    """The rows of a source as it is now. *page* is an already fetched
    (html, url) of the listing page. Raises FetchError or ConfigError.
    """
    if kind in ("ical", "rss"):
        return READERS[kind](*fetch_text(feed_url, session))
    html, final_url = page or fetch_text(url, session)
    if kind == "jsonld":
        return READERS[kind](html, final_url)
    return extract(config, html, final_url)


def is_current(row):
    """Yesterday still counts, for shows running past midnight."""
    last = max(row["date"], row["end_date"] or row["date"])
    return last >= date.today() - timedelta(days=1)


def _keyed(key, rows):
    """{source id: row} of the coming events, without duplicates."""
    keyed = {}
    for row in filter(is_current, rows):
        parts = (key, row["date"], normalize_name(row["title"]))
        source_id = _source_id(*parts)
        if source_id in keyed:  # matinee and evening show
            if keyed[source_id]["time"] == row["time"]:
                continue
            source_id = _source_id(*parts, row["time"])
        keyed.setdefault(source_id, row)
    return keyed


def _payload(scraper, source_id, row, url):
    venue = scraper.venue
    end = row["end_date"]
    price = _price(row["price"])
    return {
        "source": scraper.key,
        "source_id": source_id,
        "url": url,
        "title": row["title"],
        "performers": row["performers"],
        "description": row["description"],
        "start_date": row["date"],
        "end_date": end if end and end > row["date"] else None,
        "start_time": row["time"],
        "ticket_price": price,
        "ticket_currency": "CHF" if price else None,
        "venue_name": venue.name,
        "street_address": venue.address,
        "city": venue.city,
        "region": venue.canton,
        "postal_code": venue.plz,
    }


def collect(scraper, known_urls, seconds):
    """(payloads of the new events, number of events found). Raises FetchError
    or ConfigError. New events whose own page there was no time for are left
    out, so the next run picks them up complete.
    """
    known_ids = {
        i
        for (i,) in ScrapedEvent.query.with_entities(ScrapedEvent.source_id).filter_by(
            source=scraper.key
        )
    }
    detail = scraper.config.get("detail")
    payloads = []
    with open_session(seconds) as session:
        rows = read_rows(
            scraper.kind, scraper.url, scraper.feed_url, scraper.config, session
        )
        usable = [r for r in rows if r["title"] and r["date"]]
        # Only an address of its own identifies an event: a link that several
        # rows share (the programme, a ticket shop) would make them duplicates.
        uses = Counter(r["link"] for r in usable)
        for source_id, row in _keyed(scraper.key, usable).items():
            link = row["link"]
            own = bool(link) and uses[link] == 1 and len(link) <= MAX_URL
            if (
                source_id in known_ids
                or (own and link in known_urls)
                or is_blocked(row, scraper.config)
            ):
                continue
            if detail and link:
                time.sleep(0.5)
                try:
                    extract_detail(row, detail, *fetch_text(link, session))
                except FetchError:
                    if time.monotonic() > session.deadline:
                        break
                # shortcut: an event blocked for a detail is read again every
                # run; remember blocked ids if that takes too long.
                if is_blocked(row, scraper.config):
                    continue
            payloads.append(_payload(scraper, source_id, row, link if own else None))
    return payloads, len(usable)
