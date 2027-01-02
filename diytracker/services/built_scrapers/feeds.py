"""Events a site already publishes in machine-readable form: schema.org data
in the page, iCal and RSS. Each reader returns the same rows as extract().
"""

import json
import re
from datetime import timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from diytracker.services.built_scrapers.dates import parse_date, parse_iso, parse_time
from diytracker.services.built_scrapers.extract import new_row
from diytracker.services.built_scrapers.fetch import FetchError, fetch_text
from diytracker.services.scrape_events import (
    html_to_text,
    parse_ical_feed,
    parse_rss_items,
)


def _plain(value):
    return html_to_text(str(value)) if value else ""


def _known_time(moment):
    """Midnight is how feeds write "no time known"."""
    return moment if moment and (moment.hour or moment.minute) else None


# --- schema.org ---------------------------------------------------------------


def _walk(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _walk(child)


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _names(value):
    people = value if isinstance(value, list) else [value]
    names = [p.get("name") if isinstance(p, dict) else p for p in people]
    return ", ".join(_plain(n) for n in names if isinstance(n, str))


def _web_address(base, value):
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("url") or value.get("@id")
    if not isinstance(value, str) or not value:
        return None
    try:
        address = urljoin(base, value)
    except ValueError:
        return None
    return address if address.startswith(("http://", "https://")) else None


def _is_event(node):
    types = node.get("@type")
    return any(
        isinstance(t, str) and (t.endswith("Event") or t == "Festival")
        for t in (types if isinstance(types, list) else [types])
    )


def read_jsonld(html, url):
    rows = []
    for script in BeautifulSoup(html, "html.parser").select(
        'script[type="application/ld+json"]'
    ):
        try:
            data = json.loads(script.get_text(), strict=False)
        except ValueError:
            continue
        for node in _walk(data):
            if (
                not _is_event(node)
                or "startDate" not in node
                or "Cancelled" in str(node.get("eventStatus"))
            ):
                continue
            day, clock = parse_iso(str(node["startDate"]))
            offer = _first(node.get("offers"))
            price = offer.get("price") if isinstance(offer, dict) else None
            rows.append(
                new_row(
                    title=_plain(node.get("name")),
                    date=day,
                    time=_known_time(clock),
                    end_date=parse_iso(str(node.get("endDate") or ""))[0],
                    link=_web_address(url, node.get("url")),
                    price=str(price) if price else None,
                    performers=_names(node.get("performer")),
                    description=_plain(node.get("description")),
                )
            )
    return rows


# --- iCal and RSS -------------------------------------------------------------


def read_ical(text, url):
    # shortcut: a repeating event (RRULE) yields only its first date; expand
    # them if venues turn out to publish weekly events that way.
    # An alarm inside an event has a DESCRIPTION of its own.
    text = re.sub(r"BEGIN:VALARM.*?END:VALARM", "", text, flags=re.DOTALL)
    events = re.findall(r"BEGIN:VEVENT.*?END:VEVENT", text, flags=re.DOTALL)
    going_ahead = [e for e in events if "STATUS:CANCELLED" not in e.upper()]
    rows = []
    for event in parse_ical_feed("\n".join(going_ahead)):
        start, end = event.get("start"), event.get("end")
        last = end.date() if end else None
        # An all-day end is exclusive; a show ending at 3 am is one day.
        if end and end.hour < 12:
            last -= timedelta(days=1)
        rows.append(
            new_row(
                title=event.get("summary"),
                date=start.date() if start else None,
                time=_known_time(start.time()) if start else None,
                end_date=last,
                link=_web_address(url, event.get("url")),
                description=_plain(event.get("description")),
            )
        )
    return rows


def read_rss(text, url):
    """Items whose event date can be read from the title or text. The feed's
    own date is when the post was written, so it is no help.
    """
    rows = []
    for item in parse_rss_items(text):
        title, body = _plain(item["title"]), _plain(item["description"])
        rows.append(
            new_row(
                title=title,
                date=parse_date(title) or parse_date(body),
                time=parse_time(title) or parse_time(body),
                link=_web_address(url, item["link"]),
                description=body,
            )
        )
    return rows


READERS = {"jsonld": read_jsonld, "ical": read_ical, "rss": read_rss}


def _usable(rows):
    """How many rows are events, or 0 if that is less than half of them."""
    good = sum(1 for r in rows if r["title"] and r["date"])
    return good if good * 2 >= len(rows) else 0


def _linked_feeds(html, url):
    """(kind, address) of the feeds a page links to. The first few only: some
    pages link one .ics file per event.
    """
    soup = BeautifulSoup(html, "html.parser")
    for kind, selector in (
        (
            "ical",
            """link[type="text/calendar"][href], a[href^="webcal:"],
            a[href*=".ics"], a[href*="ical=1"]""",
        ),
        ("rss", 'link[type="application/rss+xml"][href]'),
    ):
        links = dict.fromkeys(tag["href"] for tag in soup.select(selector))
        for href in list(links)[:2]:
            address = _web_address(url, re.sub(r"^webcal:", "https:", href))
            if address:
                yield kind, address


def find_feeds(html, url, session):
    """[{"kind", "url", "count"}] for everything readable at or behind *url*."""
    start = html.lstrip("\ufeff \r\n\t")[:300].lower()
    if start.startswith("begin:vcalendar"):
        candidates = [("ical", url, html)]
    elif start.startswith(("<?xml", "<rss")) and "<rss" in start:
        candidates = [("rss", url, html)]
    else:
        candidates = [("jsonld", url, html)]
        for kind, address in _linked_feeds(html, url):
            try:
                text, final_url = fetch_text(address, session)
            except FetchError:
                continue
            candidates.append((kind, final_url, text))
    found = []
    for kind, address, text in candidates:
        count = _usable(READERS[kind](text, address))
        if count:
            found.append({"kind": kind, "url": address, "count": count})
    return found
