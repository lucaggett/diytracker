"""Per-venue scrapers for the DIY spaces the aggregators never list.

metalgigs and petzi between them cover the big rooms. The venues here — squats,
autonomous centres, small bars — publish their programme only on their own
site, so every show was being typed in by hand. Each function below reads one
venue and returns rows in the same shape ``ingest_event()`` takes, the same
contract as ``parse_petzi_event``.

Two things differ from the aggregator scrapers and both matter:

* **Most of these are listing fetchers.** One HTTP request returns the whole
  programme, so a fetcher returns a *list* of rows rather than parsing one
  event page into one row. Only Gare de Lion and Safari Bar need a second
  request per event, and they say so.

* **Rows without a per-event URL must not set ``url``.** ``ScrapedEvent.url``
  is UNIQUE, so putting the listing page on every row would make all but the
  first collide and vanish as duplicates. Those venues set ``source_id``
  instead — a stable digest of date+title — which dedups through the
  ``UniqueConstraint("source", "source_id")`` on the model.

Venue name/address/PLZ come from the registry in ``venue_sources.py`` and are
the values already in the database, not whatever the site prints, so ingest
matches the existing venue instead of creating a near-duplicate.
"""

import contextlib
import csv
import hashlib
import io
import json
import re
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from diytracker.services.scrape_events import (
    fetch_json,
    fetch_url,
    html_to_text,
    logger,
    parse_ical_feed,
    parse_rss_items,
    to_swiss_local,
)

# Shows more than a day in the past are dropped: several of these sites keep
# their whole archive on the listing page, and re-importing years of finished
# concerts would bury the moderation queue. One day of slack so a show that
# ran past midnight still counts as current.
_PAST_GRACE = timedelta(days=1)

GERMAN_MONTHS = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "maerz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}


def _today() -> date:
    """Indirection so tests can freeze the clock.

    Every fetcher filters against "now", and the fixtures hold real captured
    dates that would otherwise start failing the day they age past the grace
    window.
    """
    return date.today()


def _is_current(start_date: date | None) -> bool:
    return bool(start_date) and start_date >= _today() - _PAST_GRACE


def _source_id(*parts) -> str:
    """Stable per-source record id for rows that have no URL of their own."""
    joined = "|".join(str(p or "") for p in parts)
    return hashlib.sha1(joined.encode("utf-8"), usedforsecurity=False).hexdigest()[:32]


def _fmt_date(value) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def _fmt_time(value) -> str:
    return value.strftime("%H:%M") if value else ""


def _clean_time(value: str) -> str:
    """Normalise the many ways these sites write a clock time to HH:MM.

    Deliberately accepts only ``:`` and ``h`` as separators. A dot would also
    read as a time on these pages, but ``07.08.2026`` would then parse as
    07:08 — every German date on the page would become a bogus door time.
    """
    if not value:
        return ""
    match = re.search(r"(\d{1,2})\s*[:h]\s*(\d{2})", str(value))
    if not match:
        match = re.search(r"^\s*(\d{1,2})\s*h\s*$", str(value))
        if match:
            return f"{int(match.group(1)):02d}:00"
        return ""
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return ""
    return f"{hour:02d}:{minute:02d}"


def _german_dates(text: str) -> list[date]:
    """Every "9. August 2026" style date in a string, in order."""
    found = []
    for day, name, year in re.findall(
        r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\s+(\d{4})", text
    ):
        month = GERMAN_MONTHS.get(name.strip().lower())
        if not month:
            continue
        try:
            found.append(date(int(year), month, int(day)))
        except ValueError:
            continue
    return found


def _year_nearest_today(month: int, day: int) -> date | None:
    """Pick the year that puts month/day closest to today.

    For the sites that print a day and month but no year. Choosing "the next
    occurrence" instead would push a stale May entry read in August out to the
    following May and invent an event that was never scheduled; nearest-year
    keeps it in the past where _is_current() then drops it.
    """
    today = _today()
    best = None
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((candidate - today).days) < abs((best - today).days):
            best = candidate
    return best


def _price(value: str) -> str:
    """Pull a bare number out of a price string, or '' for free/unknown."""
    if not value:
        return ""
    text = str(value)
    if re.search(r"frei|gratis|libre|free|kollekte", text, re.IGNORECASE):
        return "0"
    match = re.search(r"(\d+(?:[.,]\d{1,2})?)", text)
    return match.group(1).replace(",", ".") if match else ""


# Regular fixtures that are clearly no concert. Only for sites that don't label
# their entries; where a venue does, its own label decides.
_NOT_A_SHOW = re.compile(
    r"^keine?\b|^vv\b|^djs?\b|vollversammlung|stammtisch|fritigsbar|\bläso\b"
    r"|theater|lesung|comedy|\bslam\b|kara(?:o|ö)ke|\bquiz|bingo|\blotto|bazar"
    r"|flohmarkt|\bmarkt\b|art-market|repair|töggeli|ping ?pong|spielverein"
    r"|spiel(?:e)?nachmittag|\bd&d\b|workshop|\bkurs\b|\bjam\b|open house"
    r"|\bdisco\b|rollschuh|\bdrag\b|silvester|abgesagt: open|mäntigsbar"
    r"|\bparty\b|geburtstag|offene bühne",
    re.IGNORECASE,
)


def _not_a_show(title: str) -> bool:
    title = title or ""
    # "EP-Release & Christmas Party" is a concert with a party attached.
    if re.search(r"release|taufe|konzert\b", title, re.IGNORECASE):
        return False
    return bool(_NOT_A_SHOW.search(title))


# Month names as these sites abbreviate them, German and French. Longest
# prefix first, so "juil" is not read as "jui(n)".
_MONTH_PREFIXES = (
    ("juil", 7), ("juin", 6), ("jan", 1), ("fév", 2), ("fev", 2), ("feb", 2),
    ("mär", 3), ("mar", 3), ("avr", 4), ("apr", 4), ("mai", 5), ("jun", 6),
    ("jul", 7), ("aoû", 8), ("aou", 8), ("aug", 8), ("sep", 9), ("okt", 10),
    ("oct", 10), ("nov", 11), ("dez", 12), ("déc", 12), ("dec", 12),
)  # fmt: skip


def _month(name: str) -> int | None:
    name = (name or "").strip().lower()
    return next((n for prefix, n in _MONTH_PREFIXES if name.startswith(prefix)), None)


def _coming_date(month: int | None, day: int) -> date | None:
    """The date for a day and month on a page that only lists what is coming.

    Unlike _year_nearest_today() this reaches almost a year ahead, because such
    pages do. Up to a month back still counts as past, so an entry the venue
    forgot to take down is dropped rather than moved to next year.
    """
    if not month:
        return None
    today = _today()
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= today - timedelta(days=30):
            return candidate
    return None


def _numeric_date(text: str) -> date | None:
    """The first "13.2.27" or "13.02.2027" in a string."""
    match = re.search(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})\b", text or "")
    if not match:
        return None
    day, month, year = (int(g) for g in match.groups())
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def _hours(text: str) -> list[str]:
    """Clock times written "20 Uhr", "20.30 Uhr" or "19:30", in order."""
    found = []
    for hour, minute in re.findall(
        r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(?:Uhr|h\b)|\b\d{1,2}:\d{2}\b", text or ""
    ):
        if hour:
            found.append(f"{int(hour):02d}:{minute or '00'}")
    return found or [
        t for t in map(_clean_time, re.findall(r"\d{1,2}:\d{2}", text or "")) if t
    ]


def _part(tag, selector: str) -> str:
    """Text of the first match below *tag*, whitespace collapsed, or ''."""
    found = tag.select_one(selector)
    return " ".join(found.get_text(" ", strip=True).split()) if found else ""


def _row(source: str, **fields) -> dict[str, str]:
    """Build a row with every key ingest knows about defaulted to ''."""
    row = {
        "source": source,
        "url": "",
        "title": "",
        "performers": "",
        "styles": "",
        "description": "",
        "start_date": "",
        "end_date": "",
        "doors_open": "",
        "start_time": "",
        "ticket_price": "",
        "ticket_currency": "",
        "ticket_url": "",
        "organizer": "",
        "event_status": "",
        "source_id": "",
    }
    row.update({k: v for k, v in fields.items() if v is not None})
    return row


def _soup(url: str) -> BeautifulSoup | None:
    html = fetch_url(url)
    if not html:
        logger.error(f"Could not fetch listing page {url}")
        return None
    return BeautifulSoup(html, "html.parser")


# ---------------------------------------------------------------------------
# The two zureich.rip squats. Both run WordPress Events Manager and both
# advertise an iCal export that turns out to be unusable — see fetch_altepost.
# ---------------------------------------------------------------------------


def fetch_altepost() -> list[dict[str, str]]:
    """Alte Post, Zürich Seebach — Events Manager listing page.

    Both zureich.rip venues expose ``?ical=1``, which looked like the obvious
    source, but that export returns the *oldest* fifty events and ignores both
    ``scope=future`` and ``limit`` — so it is a stale archive that contains
    none of the current programme. The rendered listing is the only place the
    upcoming shows appear, hence HTML.
    """
    soup = _soup("https://altepost.zureich.rip/events/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".em-item.em-event"):
        title_link = item.select_one(".em-item-title a")
        if not title_link:
            continue
        date_block = item.select_one(".em-event-date")
        dates = _german_dates(
            date_block.get_text(" ", strip=True) if date_block else ""
        )
        if not dates:
            continue
        start = dates[0]
        if not _is_current(start):
            continue
        time_block = item.select_one(".em-event-time")
        raw_time = time_block.get_text(" ", strip=True) if time_block else ""
        desc = item.select_one(".em-item-desc")
        rows.append(
            _row(
                "altepost",
                url=title_link.get("href") or "",
                title=html_to_text(title_link.get_text(" ", strip=True)),
                description=html_to_text(
                    desc.get_text(" ", strip=True) if desc else ""
                ),
                start_date=_fmt_date(start),
                end_date=_fmt_date(dates[1]) if len(dates) > 1 else "",
                # "All Day" yields no time, which is correct for the
                # multi-day closures these listings also carry.
                start_time=_clean_time(raw_time),
            )
        )
    return rows


def fetch_postsquat() -> list[dict[str, str]]:
    """Post Squat, Zürich Wipkingen — themed Events Manager listing.

    Same plugin as Alte Post but a different theme, so different markup: each
    show is one `a.event_link` whose text reads
    "So., 9. August 2026 – 18:30" followed by the title. The venue's iCal
    export has the same oldest-fifty problem described in fetch_altepost().
    """
    soup = _soup("https://post.zureich.rip/kalender-alle/")
    if not soup:
        return []
    rows = []
    for link in soup.select("a.event_link"):
        date_tag = link.select_one(".event_datum")
        title_tag = link.select_one(".event_title")
        if not date_tag or not title_tag:
            continue
        dates = _german_dates(date_tag.get_text(" ", strip=True))
        if not dates or not _is_current(dates[0]):
            continue
        # The time sits in the anchor's own text after the date span.
        after = date_tag.next_sibling
        raw_time = str(after) if after else ""
        rows.append(
            _row(
                "postsquat",
                url=link.get("href") or "",
                title=html_to_text(title_tag.get_text(" ", strip=True)),
                start_date=_fmt_date(dates[0]),
                end_date=_fmt_date(dates[1]) if len(dates) > 1 else "",
                start_time=_clean_time(raw_time),
            )
        )
    return rows


# ---------------------------------------------------------------------------
# Venues that publish a machine-readable feed — CSV, REST, RSS or embedded JSON
# ---------------------------------------------------------------------------


def fetch_horstklub() -> list[dict[str, str]]:
    """Horstklub, Kreuzlingen — the CSV its own front page loads.

    The site is static HTML that fetches events.csv client-side and renders it
    with PapaParse, so reading the CSV is reading exactly what a visitor sees,
    at one request instead of many. Columns are German; `Art` separates
    concerts from darts nights and plain bar openings.
    """
    text = fetch_url("https://horstklub.ch/events.csv")
    if not text:
        return []
    rows = []
    for record in csv.DictReader(io.StringIO(text)):
        kind = (record.get("Art") or "").strip().lower()
        if kind not in ("concert", "horstevent"):
            continue
        try:
            # Two-digit years: 04.10.25 -> 2025-10-04.
            start = datetime.strptime((record.get("Datum") or "").strip(), "%d.%m.%y")
        except ValueError:
            logger.debug(f"Horstklub: unparseable date {record.get('Datum')!r}")
            continue
        if not _is_current(start.date()):
            continue
        bands = [(record.get(f"Band{n}") or "").strip() for n in range(1, 5)]
        performers = ", ".join(b for b in bands if b)
        title = performers or (record.get("Textdavor") or "").strip()
        rows.append(
            _row(
                "horstklub",
                title=title,
                performers=performers,
                styles=html_to_text(record.get("Genres") or ""),
                description=html_to_text(record.get("Textdavor") or ""),
                start_date=_fmt_date(start),
                doors_open=_clean_time(record.get("Startzeit")),
                start_time=_clean_time(record.get("Konzertstart")),
                ticket_price=_price(record.get("Damage")),
                ticket_currency="CHF",
                source_id=_source_id("horstklub", start.date(), title),
            )
        )
    return rows


def fetch_treppenhaus() -> list[dict[str, str]]:
    """Café Bar Treppenhaus, Rorschach — custom WP REST `events` post type.

    The theme stores date/time/price in a `details` meta block, already split
    into fields, so no HTML parsing is needed at all.
    """
    data = fetch_json("https://treppenhaus.ch/wp-json/wp/v2/events?per_page=50")
    if not isinstance(data, list):
        return []
    rows = []
    for entry in data:
        details = entry.get("details") or {}

        def first(key, details=details):
            value = details.get(key)
            return (value[0] if isinstance(value, list) and value else "") or ""

        try:
            start = datetime.strptime(first("date_full"), "%Y%m%d")
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        title = html_to_text((entry.get("title") or {}).get("rendered", ""))
        rows.append(
            _row(
                "treppenhaus",
                url=entry.get("link") or "",
                title=title,
                styles=first("category"),
                description=html_to_text(
                    (entry.get("excerpt") or {}).get("rendered", "")
                ),
                start_date=_fmt_date(start),
                start_time=_clean_time(first("time")),
                ticket_price=_price(first("price")),
                ticket_currency="CHF",
                ticket_url=first("ticket"),
                source_id=str(entry.get("id") or "") or None,
            )
        )
    return rows


def fetch_eldorado() -> list[dict[str, str]]:
    """Eldorado, Biel/Bienne — The Events Calendar REST API.

    `start_date` is already local time in the venue's own timezone, so it is
    used as-is rather than the `utc_start_date` sibling field.
    """
    data = fetch_json(
        "https://eldoradobielbienne.ch/wp-json/tribe/events/v1/events?per_page=50"
    )
    if not isinstance(data, dict):
        return []
    rows = []
    for entry in data.get("events") or []:
        try:
            start = datetime.strptime(entry.get("start_date", ""), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        end = None
        with contextlib.suppress(ValueError):
            end = datetime.strptime(entry.get("end_date", ""), "%Y-%m-%d %H:%M:%S")
        rows.append(
            _row(
                "eldorado",
                url=entry.get("url") or "",
                title=html_to_text(entry.get("title") or ""),
                description=html_to_text(entry.get("description") or ""),
                start_date=_fmt_date(start),
                end_date=_fmt_date(end) if end and end.date() > start.date() else "",
                start_time=_fmt_time(start),
                ticket_price=_price(entry.get("cost") or ""),
                ticket_currency="CHF" if entry.get("cost") else "",
                ticket_url=entry.get("website") or "",
                source_id=str(entry.get("id") or "") or None,
            )
        )
    return rows


def fetch_taptab() -> list[dict[str, str]]:
    """TapTab, Schaffhausen — Joomla RSS.

    The plain /feed path 404s; the programme feed is the query-string form.
    `pubDate` carries the actual event date and time (not a publication
    timestamp), which the `YYYY_MM_DD_` title prefix corroborates.
    """
    text = fetch_url("https://taptab.ch/?format=feed&type=rss")
    if not text:
        return []
    rows = []
    for item in parse_rss_items(text):
        start = None
        try:
            start = datetime.strptime(
                item["pub_date"][:25].strip(), "%a, %d %b %Y %H:%M:%S"
            )
        except ValueError, KeyError:
            # Fall back to the date encoded in the permalink slug.
            match = re.search(r"/(\d{4})-(\d{2})-(\d{2})", item.get("link", ""))
            if match:
                start = datetime(*(int(g) for g in match.groups()))
        if not start or not _is_current(start.date()):
            continue
        # Titles are filenames: 2026_08_29_HAUSFEST_2 -> HAUSFEST 2
        title = re.sub(r"^\d{4}[_-]\d{2}[_-]\d{2}[_-]?", "", item.get("title", ""))
        title = title.replace("_", " ").strip() or item.get("title", "")
        rows.append(
            _row(
                "taptab",
                url=item.get("link") or "",
                title=title,
                description=html_to_text(item.get("description") or ""),
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
                source_id=_source_id("taptab", start.date(), title),
            )
        )
    return rows


def fetch_provitreff() -> list[dict[str, str]]:
    """Provitreff, Zürich — the JSON Next.js embeds in the homepage.

    There is no feed, but the page ships its own hydration payload with the
    programme already structured, which beats parsing the rendered markup.
    Dates are the weak point: `eventTime` is written by hand as "08.05 / 23:00"
    or "23.5. / 22:00" with no year, so the year is inferred from the month
    block the entry sits in.
    """
    html = fetch_url("https://provitreff.ch/")
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        logger.error("Provitreff: __NEXT_DATA__ payload missing (site redesigned?)")
        return []
    try:
        data = json.loads(tag.string)
    except ValueError:
        logger.error("Provitreff: __NEXT_DATA__ is not valid JSON")
        return []

    blocks: list[dict] = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("__typename") == "program_programm_BlockType":
                blocks.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)

    rows = []
    for block in blocks:
        month = GERMAN_MONTHS.get((block.get("month") or "").strip().lower())
        for entry in block.get("selected_events") or []:
            if entry.get("__typename") != "events_event_Entry":
                continue
            raw = (entry.get("eventTime") or "").strip()
            match = re.match(r"(\d{1,2})\s*[./]\s*(\d{1,2})", raw)
            if not match:
                continue
            day, entry_month = int(match.group(1)), int(match.group(2))
            entry_month = entry_month or month or 0
            if not (1 <= entry_month <= 12 and 1 <= day <= 31):
                continue
            # No year anywhere in the payload, so infer the nearest one. The
            # page keeps finished months around, and those must stay in the
            # past to be dropped rather than being rolled forward a year into
            # events that were never scheduled.
            start = _year_nearest_today(entry_month, day)
            if not _is_current(start):
                continue
            title = html_to_text(entry.get("title") or "")
            time_match = re.search(r"/\s*(\d{1,2}[:.]\d{2})", raw)
            rows.append(
                _row(
                    "provitreff",
                    title=title,
                    description=html_to_text(entry.get("eventInfo") or ""),
                    start_date=_fmt_date(start),
                    start_time=_clean_time(time_match.group(1)) if time_match else "",
                    source_id=_source_id("provitreff", start, title),
                )
            )
    return rows


# ---------------------------------------------------------------------------
# Listing pages with stable hooks — no feed, but markup worth trusting
# ---------------------------------------------------------------------------


def fetch_badbonn() -> list[dict[str, str]]:
    """Bad Bonn, Düdingen — each listing anchor carries data-* attributes.

    The club hangs title, date, time and price straight off the link, so the
    listing page alone has everything and no event page needs fetching.
    """
    soup = _soup("https://club.badbonn.ch/")
    if not soup:
        return []
    rows = []
    for anchor in soup.select("a[data-date]"):
        try:
            start = datetime.strptime(anchor["data-date"].strip(), "%d.%m.%Y")
        except ValueError, KeyError:
            continue
        if not _is_current(start.date()):
            continue
        title = (anchor.get("data-title") or "").strip()
        rows.append(
            _row(
                "badbonn",
                url=anchor.get("href") or "",
                title=title,
                performers=title,
                start_date=_fmt_date(start),
                start_time=_clean_time(anchor.get("data-time")),
                ticket_price=_price(anchor.get("data-price")),
                ticket_currency="CHF" if anchor.get("data-price") else "",
                source_id=_source_id("badbonn", start.date(), title),
            )
        )
    return rows


def fetch_werkk() -> list[dict[str, str]]:
    """Werkk Kulturlokal, Baden — REDAXO agenda with <time datetime>.

    The layout renders each event twice (a mobile and a desktop block), so
    rows are deduplicated on the event href.
    """
    soup = _soup("https://werkk-baden.ch/agenda/programm/")
    if not soup:
        return []
    rows = []
    seen = set()
    for element in soup.select("time[datetime]"):
        anchor = element.find_parent("a")
        if not anchor or not anchor.get("href"):
            continue
        href = anchor["href"]
        if href in seen:
            continue
        try:
            start = datetime.strptime(element["datetime"].strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        seen.add(href)
        # title attribute reads "10.08.26 - Metal Monday"
        title = (anchor.get("title") or "").split(" - ", 1)[-1].strip()
        rows.append(
            _row(
                "werkk",
                url=f"https://werkk-baden.ch{href}" if href.startswith("/") else href,
                title=title,
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
                source_id=_source_id("werkk", start.date(), title),
            )
        )
    return rows


def fetch_quaidubas() -> list[dict[str, str]]:
    """QuaiDuBas30, Biel/Bienne — Hugo listing of li.event-card.

    The German locale is requested because the venue is in bilingual Biel and
    the tracker's base language is German; the events themselves are the same
    in every locale.
    """
    soup = _soup("https://quaidubas30.ch/de/events/")
    if not soup:
        return []
    rows = []
    for card in soup.select("li.event-card"):
        time_tag = card.find("time")
        anchor = card.find("a")
        if not time_tag or not time_tag.get("datetime"):
            continue
        try:
            start = datetime.strptime(time_tag["datetime"].strip(), "%Y-%m-%d")
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        title_tag = card.select_one(".event-card-title, h2, h3")
        title = html_to_text(title_tag.get_text(" ", strip=True)) if title_tag else ""
        body = card.select_one(".event-card-body")
        clock = ""
        if body:
            match = re.search(r"\b(\d{1,2}:\d{2})\b", body.get_text(" ", strip=True))
            clock = match.group(1) if match else ""
        rows.append(
            _row(
                "quaidubas",
                url=anchor.get("href") if anchor else "",
                title=title,
                start_date=_fmt_date(start),
                start_time=_clean_time(clock),
                source_id=_source_id("quaidubas", start.date(), title),
            )
        )
    return rows


def fetch_cafete() -> list[dict[str, str]]:
    """Die Cafete, Bern — hand-written static HTML, div.event per show.

    Dates read "Do. 06. August 2026 — 23:30" with a German month name and an
    em-dash before the time.
    """
    soup = _soup("https://cafete.ch/")
    if not soup:
        return []
    rows = []
    for block in soup.select("div.event"):

        def part(name, block=block):
            found = block.select_one(f".{name}")
            return found.get_text(" ", strip=True) if found else ""

        raw_date = part("date")
        match = re.search(r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\s*(\d{4})", raw_date)
        if not match:
            continue
        month = GERMAN_MONTHS.get(match.group(2).strip().lower())
        if not month:
            continue
        try:
            start = date(int(match.group(3)), month, int(match.group(1)))
        except ValueError:
            continue
        if not _is_current(start):
            continue
        title = part("title")
        clock = re.search(r"(\d{1,2}:\d{2})\s*$", raw_date)
        rows.append(
            _row(
                "cafete",
                title=title,
                performers=part("acts").replace("\n", ", "),
                styles=re.sub(r"^Style:\s*", "", part("style"), flags=re.IGNORECASE),
                description=part("description"),
                start_date=_fmt_date(start),
                start_time=_clean_time(clock.group(1)) if clock else "",
                source_id=_source_id("cafete", start, title),
            )
        )
    return rows


def fetch_kuzeb() -> list[dict[str, str]]:
    """KUZEB, Bremgarten — Bootstrap cards, full detail in a paired modal.

    Each card opens a modal carrying the title, the date (or date range) and
    the description, so one request covers the whole programme.
    """
    soup = _soup("https://www.kuzeb.ch/events")
    if not soup:
        return []
    rows = []
    for modal in soup.select("div.modal[data-event-id]"):
        text = modal.get_text("\n", strip=True)
        dates = re.findall(r"(\d{2}\.\d{2}\.\d{4})", text)
        if not dates:
            continue
        try:
            start = datetime.strptime(dates[0], "%d.%m.%Y")
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        end = None
        if len(dates) > 1:
            try:
                end = datetime.strptime(dates[1], "%d.%m.%Y")
            except ValueError:
                end = None
        heading = modal.select_one(".modal-title, h1, h2, h3, h4")
        title = html_to_text(heading.get_text(" ", strip=True)) if heading else ""
        if _not_a_show(title):
            continue
        body = modal.select_one(".modal-body")
        description = html_to_text(body.get_text(" ", strip=True)) if body else ""
        clock = re.search(r"\b(\d{1,2}:\d{2})\b", text)
        rows.append(
            _row(
                "kuzeb",
                title=title,
                description=description,
                start_date=_fmt_date(start),
                end_date=_fmt_date(end) if end and end.date() > start.date() else "",
                start_time=_clean_time(clock.group(1)) if clock else "",
                source_id=str(modal.get("data-event-id") or "") or None,
            )
        )
    return rows


def fetch_nouveaumonde() -> list[dict[str, str]]:
    """Nouveau Monde, Fribourg — ProcessWire agenda of a.poster links.

    `data-toFilter` classifies each entry (crt concert, spt spectacle, fte
    fête…); everything that isn't a concert or a party is dropped, since the
    tracker is a concert calendar. Dates are DD.MM.YYYY but can also be the
    words for today/tomorrow.
    """
    soup = _soup("https://www.nouveaumonde.ch/agenda/")
    if not soup:
        return []
    today = _today()
    relative = {
        "aujourd'hui": today,
        "aujourdhui": today,
        "heute": today,
        "demain": today + timedelta(days=1),
        "morgen": today + timedelta(days=1),
    }
    rows = []
    for anchor in soup.select("a.poster"):
        kinds = (anchor.get("data-tofilter") or "").lower()
        if not re.search(r"concert|fete|fête", kinds):
            continue
        date_tag = anchor.select_one("h3.date")
        if not date_tag:
            continue
        raw = date_tag.get_text(strip=True)
        start = relative.get(raw.strip().lower())
        if start is None:
            try:
                start = datetime.strptime(raw.strip(), "%d.%m.%Y").date()
            except ValueError:
                continue
        if not _is_current(start):
            continue
        title_tag = anchor.select_one("h4:not(.dateHM)")
        title = html_to_text(title_tag.get_text(" ", strip=True)) if title_tag else ""
        clock_tag = anchor.select_one("h4.dateHM")
        href = anchor.get("href") or ""
        rows.append(
            _row(
                "nouveaumonde",
                url=f"https://www.nouveaumonde.ch{href}"
                if href.startswith("/")
                else href,
                title=title,
                performers=title,
                start_date=_fmt_date(start),
                start_time=_clean_time(
                    clock_tag.get_text(strip=True) if clock_tag else ""
                ),
                source_id=_source_id("nouveaumonde", start, title),
            )
        )
    return rows


def fetch_kaschemme() -> list[dict[str, str]]:
    """Kaschemme, Basel — Squarespace event list, parsed from HTML.

    Squarespace also exposes ?format=json and ?format=ical for this page and
    both would be easier, but robots.txt disallows those query forms
    explicitly while leaving the page itself open — so the page it is.
    """
    soup = _soup("https://www.kaschemme.ch/programm")
    if not soup:
        return []
    rows = []
    for article in soup.select("article.eventlist-event"):
        time_tag = article.select_one("time.event-date")
        if not time_tag or not time_tag.get("datetime"):
            continue
        try:
            start = datetime.strptime(time_tag["datetime"].strip(), "%Y-%m-%d").date()
        except ValueError:
            continue
        if not _is_current(start):
            continue
        title_tag = article.select_one(".eventlist-title")
        title = html_to_text(title_tag.get_text(" ", strip=True)) if title_tag else ""
        link = article.select_one("a.eventlist-title-link") or article.find("a")
        href = link.get("href") if link else ""
        # 24hr only — the block also renders a 12-hour variant, and a
        # comma selector would match whichever comes first in the document,
        # turning "6:00 PM" into 06:00.
        start_tag = article.select_one(".event-time-24hr-start")
        excerpt = article.select_one(".eventlist-excerpt")
        rows.append(
            _row(
                "kaschemme",
                url=f"https://www.kaschemme.ch{href}" if href.startswith("/") else href,
                title=title,
                description=html_to_text(
                    excerpt.get_text(" ", strip=True) if excerpt else ""
                ),
                start_date=_fmt_date(start),
                start_time=_clean_time(
                    start_tag.get_text(strip=True) if start_tag else ""
                ),
                source_id=_source_id("kaschemme", start, title),
            )
        )
    return rows


def get_garedelion_event_urls() -> list[str]:
    """Discover Gare de Lion event pages via the WP REST `event` post type.

    The REST rows carry the slug and title but no date, doors or price — those
    only exist in the rendered page — so this is discovery only and
    parse_garedelion_event() does the real work per URL.
    """
    data = fetch_json("https://garedelion.ch/wp-json/wp/v2/event?per_page=50")
    if not isinstance(data, list):
        return []
    return [entry.get("link") for entry in data if entry.get("link")]


def parse_garedelion_event(url: str) -> dict[str, str] | None:
    """Parse one Gare de Lion event page.

    Date, doors, start, genre and price sit in a labelled `.detail-info` grid
    ("Türöffnung", "Start", "Datum", "Genre", "Abendkasse"), which is read by
    label rather than position so a reordered grid still parses.
    """
    soup = _soup(url)
    if not soup:
        return None
    labels = {}
    for element in soup.select(".detail-info .element"):
        label = element.select_one(".label")
        value = element.select_one(".value")
        if label and value:
            labels[label.get_text(strip=True).lower()] = value.get_text(strip=True)

    raw_date = labels.get("datum", "")
    match = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw_date)
    if not match:
        logger.debug(f"Gare de Lion: no date on {url}")
        return None
    try:
        start = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return None
    if not _is_current(start):
        return None
    heading = soup.find("h1")
    return _row(
        "garedelion",
        url=url,
        title=html_to_text(heading.get_text(" ", strip=True)) if heading else "",
        styles=labels.get("genre", ""),
        start_date=_fmt_date(start),
        doors_open=_clean_time(labels.get("türöffnung", "")),
        start_time=_clean_time(labels.get("start", "")),
        ticket_price=_price(labels.get("abendkasse", "")),
        ticket_currency="CHF" if labels.get("abendkasse") else "",
    )


# ---------------------------------------------------------------------------
# Fragile layouts: no structure worth the name, expected to miss events and to
# break sooner than the rest.
# ---------------------------------------------------------------------------


def fetch_ruempeltum() -> list[dict[str, str]]:
    """Rümpeltum, St. Gallen — a portfolio grid, newest first, "31.12. – Band".

    The grid holds the whole archive and prints no year, so a November entry
    from three years ago looks like this year's. Order is the only clue:
    reading stops at the first show that is over. The per-show pages are
    reused for later shows ("/26-11-aufhebung/" became New Year's Eve), so
    their URL can't identify a show and isn't passed on. robots.txt asks for
    crawl-delay 10, and this makes a single request.
    """
    soup = _soup("https://rumpeltum.ch/programm/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".col.element"):
        text = _part(item, "h3") or _part(item, ".work-meta .title")
        match = re.match(r"(\d{1,2})\.\s?(\d{1,2})\.?\s*[–-]\s*(.+)", text)
        if not match:
            continue
        start = _year_nearest_today(int(match.group(2)), int(match.group(1)))
        if not _is_current(start):
            break
        title = match.group(3).strip()
        rows.append(
            _row(
                "ruempeltum",
                title=title,
                styles=", ".join(
                    w.replace("-", " ")
                    for w in (item.get("data-project-cat") or "").split()
                ),
                start_date=_fmt_date(start),
                source_id=_source_id("ruempeltum", start, title),
            )
        )
    return rows


def fetch_safaribar() -> list[dict[str, str]]:
    """Safari Bar, Zürich — one "Konzerte & DJ" page with the whole programme.

    The homepage opens that page in a modal, and its slug is arbitrary, so it
    is looked up there first (two requests). Dates are their own paragraph;
    the first line after one is the act, the rest describes it. The opening
    hours further down also carry dates, hence the .postContent scope.
    """
    home = _soup("https://www.safaribar.ch/")
    link = home.select_one("a[data-targeturl]") if home else None
    soup = _soup(link["data-targeturl"]) if link else None
    content = soup.select_one(".postContent") if soup else None
    if not content:
        return []
    rows = []
    start, lines = None, []

    def flush():
        if not lines or not _is_current(start) or _not_a_show(lines[0]):
            return
        rows.append(
            _row(
                "safaribar",
                title=lines[0],
                description=" ".join(lines[1:]),
                start_date=_fmt_date(start),
                source_id=_source_id("safaribar", start, lines[0]),
            )
        )

    for raw in content.get_text("\n", strip=True).split("\n"):
        line = " ".join(raw.split())
        dates = _german_dates(line)
        if dates:
            flush()
            start, lines = dates[0], []
        elif start and line:
            # What follows "Aftershow" is the DJ, not part of the concert.
            if line.lower().startswith("aftershow"):
                flush()
                start, lines = None, []
            else:
                lines.append(line)
    flush()
    return rows


# ---------------------------------------------------------------------------
# Added December 2026: venues that were busy but showed nothing upcoming.
# Concerts only. Of the party and DJ nights the sources above bring in, almost
# none was ever approved, so here a venue's own category decides, and
# _not_a_show() where it has none.
# ---------------------------------------------------------------------------


def fetch_sedel() -> list[dict[str, str]]:
    """Sedel, Emmenbrücke — Drupal grid with a UTC <time datetime>."""
    soup = _soup("https://sedel.ch/")
    if not soup:
        return []
    rows = []
    for item in soup.select("li.masonry-item"):
        link = item.select_one("h3 a[href]")
        stamp = item.select_one("time[datetime]")
        if not link or not stamp:
            continue
        try:
            start = to_swiss_local(datetime.fromisoformat(stamp["datetime"]))
        except ValueError:
            continue
        title = " ".join(link.get_text(" ", strip=True).split())
        if not _is_current(start.date()) or _not_a_show(title):
            continue
        rows.append(
            _row(
                "sedel",
                url=urljoin("https://sedel.ch/", link["href"]),
                title=title,
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
            )
        )
    return rows


def fetch_ebrietas() -> list[dict[str, str]]:
    """Ebrietas, Zürich — one hand-formatted text block.

    "FREITAG, 18.12." starts a show and every band follows a ♪. Doors, start
    and price are printed once at the bottom, for all shows.
    """
    soup = _soup("https://ebrietas.ch/konzerte")
    if not soup:
        return []
    text = " ".join(soup.get_text(" ", strip=True).split())
    body, _, footer = text.partition("Bei allen Shows gilt")
    doors = re.search(r"(\d{1,2})[.:](\d{2})\s*Türöffnung", footer)
    begin = re.search(r"(\d{1,2})[.:](\d{2})\s*Konzertbeginn", footer)
    price = re.search(r"(\d+)\.-", footer)
    parts = re.split(
        r"(?:MONTAG|DIENSTAG|MITTWOCH|DONNERSTAG|FREITAG|SAMSTAG|SONNTAG),?\s*"
        r"(\d{1,2})\.\s?(\d{1,2})\.",
        body,
    )
    rows = []
    for day, month, block in zip(parts[1::3], parts[2::3], parts[3::3], strict=True):
        start = _coming_date(int(month), int(day))
        intro, *bands = (p.strip() for p in block.split("♪"))
        bands = [b for b in bands if b]
        if not bands or not _is_current(start):
            continue
        rows.append(
            _row(
                "ebrietas",
                title=", ".join(bands),
                performers=", ".join(bands),
                description=intro,
                start_date=_fmt_date(start),
                doors_open=f"{int(doors[1]):02d}:{doors[2]}" if doors else "",
                start_time=f"{int(begin[1]):02d}:{begin[2]}" if begin else "",
                ticket_price=price[1] if price else "",
                ticket_currency="CHF" if price else "",
                source_id=_source_id("ebrietas", start, ", ".join(bands)),
            )
        )
    return rows


def fetch_sudpol() -> list[dict[str, str]]:
    """Südpol, Kriens — a full-year list; data-date is the day, at midnight."""
    soup = _soup("https://www.sudpol.ch/programm")
    if not soup:
        return []
    rows = []
    for item in soup.select(".event-list__item[data-date]"):
        if "Konzert" not in _part(item, ".event-list__category"):
            continue
        start = to_swiss_local(datetime.fromtimestamp(int(item["data-date"]), UTC))
        if not _is_current(start.date()):
            continue
        alias = item.get("data-event-alias")
        rows.append(
            _row(
                "sudpol",
                url=f"https://www.sudpol.ch/programm?event={alias}" if alias else "",
                title=_part(item, ".event-list__title"),
                description=_part(item, ".event-list__subtitle"),
                start_date=_fmt_date(start),
                source_id=item.get("data-event-id"),
            )
        )
    return rows


def fetch_sudhaus() -> list[dict[str, str]]:
    """Sudhaus, Basel — tiles with "Fr 18.12.2026 19:00 - 23:00".

    The links are signed and may change, so the event number inside them is
    used as the id and no URL is passed on.
    """
    soup = _soup("https://sudhaus.ch/programm")
    if not soup:
        return []
    rows = []
    for tile in soup.select(".cd-tile-h-box"):
        title = _part(tile, ".cd-tile-h-main-heading")
        when = _part(tile, ".cd-tile-h-main-subheading")
        start = _numeric_date(when)
        if not title or not _is_current(start) or _not_a_show(title):
            continue
        number = re.search(r"c=(ED\d+)", tile.get("onclick") or "")
        rows.append(
            _row(
                "sudhaus",
                title=title,
                start_date=_fmt_date(start),
                start_time=_clean_time(when),
                source_id=number[1] if number else _source_id("sudhaus", start, title),
            )
        )
    return rows


def fetch_boeroem() -> list[dict[str, str]]:
    """Böröm pöm pöm, Oberentfelden — Elementor list on the homepage."""
    soup = _soup("https://boeroem.ch/")
    if not soup:
        return []
    rows = []
    for stamp in soup.select(".event-liste-datum"):
        dates = _german_dates(stamp.get_text(" ", strip=True))
        link = stamp.select_one("a[href]")
        card = stamp.find_parent(class_="e-con-inner")
        if not dates or not link or not card or not _is_current(dates[0]):
            continue
        title = _part(card, "h2")
        subtitle = _part(card, ".event-liste-untertitel")
        if not title or _not_a_show(f"{title} {subtitle}"):
            continue
        ticket = card.select_one('a[href*="eventfrog"]')
        rows.append(
            _row(
                "boeroem",
                url=link["href"],
                title=title,
                description=subtitle,
                start_date=_fmt_date(dates[0]),
                ticket_url=ticket["href"] if ticket else "",
            )
        )
    return rows


def fetch_isc() -> list[dict[str, str]]:
    """ISC, Bern — "Konzert - Post-Punk, Noise-Rock" above each title."""
    soup = _soup("https://isc-club.ch/programm/")
    if not soup:
        return []
    rows = []
    for card in soup.select("a.event_preview[href]"):
        kind, _, styles = _part(card, ".event_title_info").partition(" - ")
        match = re.match(r"(\d{1,2})\.(\d{1,2})\.", _part(card, ".event_title_date"))
        if not match or not re.search(r"konzert|soli", kind, re.IGNORECASE):
            continue
        start = _coming_date(int(match[2]), int(match[1]))
        if not _is_current(start):
            continue
        rows.append(
            _row(
                "isc",
                url=card["href"],
                title=_part(card, ".event_title_title"),
                styles=styles.replace(" - ", ", "),
                start_date=_fmt_date(start),
            )
        )
    return rows


def _loose_time(value) -> str:
    """ZAK types times by hand: "19:30", "19.00" or just "21"."""
    match = re.match(r"\s*(\d{1,2})(?:[:.h](\d{2}))?\s*$", str(value or ""))
    if not match or int(match[1]) > 23:
        return ""
    return f"{int(match[1]):02d}:{match[2] or '00'}"


def fetch_zak() -> list[dict[str, str]]:
    """ZAK, Jona — WP REST `zak_event`; date, times and price are in `meta`.

    Only the "Live" and "Lokal" categories are concerts. KAZ is the youth club
    in the same building.
    """
    data = fetch_json(
        "https://zak-jona.ch/wp-json/wp/v2/zak_event"
        "?per_page=40&_fields=id,link,title,meta,class_list"
    )
    if not isinstance(data, list):
        return []
    rows = []
    for entry in data:
        meta = entry.get("meta") or {}
        if not {"category-live", "category-lokal"} & set(entry.get("class_list") or []):
            continue
        try:
            start = datetime.strptime(meta.get("zak_event_date") or "", "%Y%m%d")
        except ValueError:
            continue
        title = html_to_text((entry.get("title") or {}).get("rendered", ""))
        if not title or not _is_current(start.date()):
            continue
        price = meta.get("zak_event_ak")
        rows.append(
            _row(
                "zak",
                url=entry.get("link") or "",
                title=title,
                description=html_to_text(meta.get("zak_subtitle") or ""),
                start_date=_fmt_date(start),
                doors_open=_loose_time(meta.get("zak_event_doors")),
                start_time=_loose_time(meta.get("zak_event_showBegin")),
                ticket_price=str(price) if price else "",
                ticket_currency="CHF" if price else "",
                ticket_url=meta.get("zak_event_vvkUrl") or "",
                source_id=str(entry.get("id") or "") or None,
            )
        )
    return rows


def fetch_sas() -> list[dict[str, str]]:
    """SAS, Delémont — cards reading "▽ CONCERT", "VEN. 25 12 2026", bands.

    The next event is printed larger and without its category; it is kept, as
    nothing on the page says what it is.
    """
    soup = _soup("https://www.sasdelemont.ch/programme.html")
    if not soup:
        return []
    rows = []
    for link in soup.select('a[href*="detail/"]'):
        card = link.parent
        kind = next(
            (
                s.get_text(strip=True)
                for s in card.select("span.text-sm")
                if "▽" in s.get_text()
            ),
            "",
        )
        if not re.search(r"concert|prochain", kind, re.IGNORECASE):
            continue
        dated = re.search(
            r"(\d{1,2}) (\d{1,2}) (\d{4})", card.get_text(" ", strip=True)
        )
        if not dated:
            continue
        try:
            start = date(int(dated[3]), int(dated[2]), int(dated[1]))
        except ValueError:
            continue
        if not _is_current(start):
            continue
        # Date and price share the bands' classes but sit in a flex row.
        bands = [
            " ".join(s.get_text(" ", strip=True).split())
            for s in card.select("span.text-2xl.font-bold")
            if "justify-between" not in (s.parent.get("class") or [])
        ]
        price = _part(card, ".justify-between span:nth-of-type(2)")
        image = link.select_one("img[alt]")
        title = (image["alt"] if image else "").strip() or ", ".join(bands)
        if not title:
            continue
        rows.append(
            _row(
                "sas",
                url=urljoin("https://www.sasdelemont.ch/", link["href"]),
                title=title,
                performers=", ".join(b for b in bands if b),
                start_date=_fmt_date(start),
                ticket_price=_price(price),
                ticket_currency="CHF" if _price(price) else "",
            )
        )
    return rows


def fetch_frison() -> list[dict[str, str]]:
    """Fri-Son, Fribourg — Drupal programme, filtered to "Concerts"."""
    soup = _soup("https://www.fri-son.ch/fr/programme?f%5B0%5D=category%3A1")
    if not soup:
        return []
    rows = []
    for card in soup.select("a[data-event-popup-trigger][href]"):
        stamp = card.select_one("time[datetime]")
        if not stamp:
            continue
        try:
            # Stored as the last second of the day, in UTC.
            start = to_swiss_local(datetime.fromisoformat(stamp["datetime"]))
        except ValueError:
            continue
        if not _is_current(start.date()):
            continue
        bands = []
        for tag in card.select(".performer"):
            # <sup> holds the country.
            origin = tag.sup.extract().get_text(strip=True) if tag.sup else ""
            name = " ".join(tag.get_text(" ", strip=True).split())
            name = re.sub(
                r"^(?:support|special guest)s?\s*:\s*", "", name, flags=re.IGNORECASE
            )
            # Notes sit in the same list: "Only Swiss Show", "Solo Piano Tour".
            if re.match(
                r"only |after w/|total |«", name, re.IGNORECASE
            ) or name.endswith(" Tour"):
                continue
            if name:
                bands.append(f"{name} ({origin.strip('()')})" if origin else name)
        if not bands:
            continue
        rows.append(
            _row(
                "frison",
                url=urljoin("https://www.fri-son.ch/", card["href"]),
                title=", ".join(bands),
                performers=", ".join(bands),
                styles=", ".join(
                    g.get_text(strip=True)
                    for g in card.select(".field--name-field-genre .field__item")
                ),
                start_date=_fmt_date(start),
                doors_open=_clean_time(_part(card, ".field--name-field-time-doors")),
            )
        )
    return rows


def fetch_saegegasse() -> list[dict[str, str]]:
    """Kulturhalle Sägegasse, Burgdorf — RSEvents! list with schema.org dates."""
    soup = _soup("https://www.saegegasse.ch/programm")
    if not soup:
        return []
    rows = []
    for item in soup.select("li.rs_event_detail"):
        link = item.select_one("a.rs_event_link[href]")
        stamp = item.select_one('[itemprop="startDate"]')
        title = _part(item, ".rsepro-title-block")
        teaser = _part(item, ".rsepro-small-description-block")
        if not link or not stamp or _not_a_show(f"{title} {teaser}"):
            continue
        try:
            start = datetime.strptime(stamp.get("content", ""), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if not title or not _is_current(start.date()):
            continue
        rows.append(
            _row(
                "saegegasse",
                url=urljoin("https://www.saegegasse.ch/", link["href"]),
                title=title,
                description=teaser,
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
            )
        )
    return rows


def fetch_hirscheneck() -> list[dict[str, str]]:
    """Hirscheneck, Basel — Webflow; "Konzert - Rap" above each title.

    The sections' ids look like dates but some are years old, so the printed
    date is read instead.
    """
    soup = _soup("https://www.hirscheneck.ch/veranstaltungen")
    if not soup:
        return []
    rows = []
    for section in soup.select("section.section-veranstaltung"):
        kind, _, styles = _part(section, ".text-block-2.veranstaltung").partition(" - ")
        start = _numeric_date(_part(section, ".text-block-4.gross"))
        title = _part(section, ".text-block-3")
        if "konzert" not in kind.lower() or not title or not _is_current(start):
            continue
        text = _part(section, ".text-veranstaltung")
        doors = re.search(
            r"(\d{1,2}(?::|h)?\d{0,2}) doors|doors:? (\d{1,2}(?::|h)?\d{0,2})",
            text,
            re.IGNORECASE,
        )
        rows.append(
            _row(
                "hirscheneck",
                title=title,
                styles=styles,
                description=text[:1500],
                start_date=_fmt_date(start),
                doors_open=_loose_time((doors[1] or doors[2]).rstrip("h:"))
                if doors
                else "",
                source_id=_source_id("hirscheneck", start, title),
            )
        )
    return rows


def fetch_manoirpub() -> list[dict[str, str]]:
    """Manoir Pub, St-Maurice — an iCal feed the site offers for subscribing.

    Summaries read "Concert : A + B". The events' URL is a Facebook page, so
    the UID identifies them.
    """
    text = fetch_url("https://manoirpub.ch/programme.ics")
    if not text:
        return []
    rows = []
    for event in parse_ical_feed(text):
        summary = str(event.get("summary") or "")
        head, _, title = summary.rpartition("Concert :")
        start = event.get("start")
        if "Concert :" not in summary or not start or not _is_current(start.date()):
            continue
        info = str(event.get("description") or "")
        doors = re.search(r"portes\s*:\s*(\d{1,2}h\d{2})", info)
        begin = re.search(r"Début\s*:\s*(\d{1,2}h\d{2})", info)
        status = ""
        if re.search(r"annul", head, re.IGNORECASE):
            status = "cancelled"
        elif re.search(r"report", head, re.IGNORECASE):
            status = "postponed"
        rows.append(
            _row(
                "manoirpub",
                title=title.strip(),
                performers=title.strip(),
                styles=info.split("\n", maxsplit=1)[0] if "\n" in info else "",
                start_date=_fmt_date(start),
                doors_open=_clean_time(doors[1]) if doors else "",
                start_time=_clean_time(begin[1]) if begin else "",
                event_status=status,
                source_id=str(event.get("uid") or "")[:64] or None,
            )
        )
    return rows


def fetch_floesserplatz() -> list[dict[str, str]]:
    """Flösserplatz, Aarau — Grav; each entry carries its category."""
    soup = _soup("https://www.floesserplatz.ch/de/programm")
    if not soup:
        return []
    rows = []
    for item in soup.select(".event-item"):
        link = item.select_one("a.b-box__link[href]")
        start = _numeric_date(_part(item, ".c-box__headline"))
        if (
            "Konzert" not in (item.get("data-category") or "")
            or not link
            or not _is_current(start)
        ):
            continue
        rows.append(
            _row(
                "floesserplatz",
                url=urljoin("https://www.floesserplatz.ch/", link["href"]),
                title=_part(item, ".c-box__title"),
                start_date=_fmt_date(start),
            )
        )
    return rows


def fetch_camaleon() -> list[dict[str, str]]:
    """Camäleon, Vaduz — "Open Stage | 12.12.2026" with a date line above."""
    soup = _soup("https://camaleon.li/aktuelles/")
    if not soup:
        return []
    rows = []
    for item in soup.select("#events .events"):
        dates = _german_dates(_part(item, ".pre--title"))
        link = item.select_one("a.read--more[href]")
        title = re.sub(r"\s*\|?\s*\d{1,2}\.\d{1,2}\.\d{4}", "", _part(item, "h2"))
        if (
            not dates
            or not link
            or not title
            or not _is_current(dates[0])
            or _not_a_show(title)
        ):
            continue
        rows.append(
            _row(
                "camaleon",
                url=link["href"],
                title=title,
                start_date=_fmt_date(dates[0]),
            )
        )
    return rows


def _dynamo_events() -> list[dict]:
    """The event objects in the Dynamo page's Next.js payload.

    The page streams its data as JSON strings pushed to self.__next_f; joined,
    they contain one complete Drupal object per event.
    """
    html = fetch_url("https://www.dynamo.ch/events-kurse")
    if not html:
        return []
    chunks = []
    for raw in re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html):
        with contextlib.suppress(ValueError):
            chunks.append(json.loads(raw))
    payload = "".join(chunks)
    decoder = json.JSONDecoder()
    events = {}
    for match in re.finditer(r'\{"type":"node--event","id":"', payload):
        try:
            event, _end = decoder.raw_decode(payload, match.start())
        except ValueError:
            continue
        if event.get("title") and event.get("field_event_date"):
            events.setdefault(event["id"], event)
    return list(events.values())


def _names(value) -> set[str]:
    """Every "name" inside a Drupal reference field, however it is nested."""
    if isinstance(value, list):
        return set().union(*map(_names, value))
    if isinstance(value, dict):
        own = {value["name"]} if isinstance(value.get("name"), str) else set()
        return own.union(*map(_names, value.values()))
    return set()


def _fetch_dynamo(source: str, room: str) -> list[dict[str, str]]:
    """Dynamo, Zürich, one room. The house has two, stored as two venues."""
    rows = []
    for event in _dynamo_events():
        names = _names(event.get("field_categories")) | _names(
            event.get("field_location")
        )
        if room not in names or "Konzert" not in names:
            continue
        try:
            start = datetime.fromisoformat(event["field_event_date"]["value"])
        except KeyError, TypeError, ValueError:
            continue
        if not _is_current(start.date()):
            continue
        # "ABGESAGT: The Buoys - 29.01.2027"
        title = re.sub(r"\s*-\s*\d{1,2}\.\d{1,2}\.\d{4}\s*$", "", event["title"])
        title, cancelled = re.subn(r"^ABGESAGT:?\s*", "", title)
        title = re.sub(r"\s*\(AUSVERKAUFT\)", "", title)
        alias = (event.get("path") or {}).get("alias")
        about = event.get("field_event_description") or {}
        rows.append(
            _row(
                source,
                url=f"https://www.dynamo.ch{alias}" if alias else "",
                title=title,
                styles=", ".join(sorted(names - {room, "Konzert", "Party"})),
                description=html_to_text(about.get("value") or "")[:2000],
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
                event_status="cancelled" if cancelled else "",
                source_id=str(event.get("drupal_internal__nid") or "") or None,
            )
        )
    return rows


def fetch_dynamo_saal() -> list[dict[str, str]]:
    return _fetch_dynamo("dynamosaal", "Saal")


def fetch_dynamo_werk21() -> list[dict[str, str]]:
    return _fetch_dynamo("werk21", "Werk 21")


def fetch_akut() -> list[dict[str, str]]:
    """AKuT, Thun — EventON list; data-time is "start-end" in Unix time."""
    soup = _soup("https://akut-thun.ch/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".eventon_list_event[data-time]"):
        link = item.select_one(".evo_event_schema a[href]")
        title, cancelled = re.subn(
            r"^ABGESAGT:?\s*", "", _part(item, ".evcal_event_title")
        )
        stamp = item["data-time"].split("-")[0]
        if not title or _not_a_show(title) or not stamp.isdigit():
            continue
        start = to_swiss_local(datetime.fromtimestamp(int(stamp), UTC))
        if not _is_current(start.date()):
            continue
        rows.append(
            _row(
                "akut",
                url=link["href"] if link else "",
                title=title,
                description=_part(item, ".eventon_desc_in"),
                start_date=_fmt_date(start),
                start_time=_fmt_time(start),
                event_status="cancelled" if cancelled else "",
                source_id=_source_id("akut", start, title),
            )
        )
    return rows


def fetch_mundwerk() -> list[dict[str, str]]:
    """Mundwerk, Zürich — the homepage lists what is coming, without a year."""
    soup = _soup("https://mw-club.ch/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".event-archive"):
        day = _part(item, ".event-arc-day")
        link = item.select_one(".event-arc-title a[href]")
        if not day.isdigit() or not link:
            continue
        start = _coming_date(_month(_part(item, ".event-arc-month")), int(day))
        title = link.get_text(" ", strip=True)
        if not _is_current(start) or _not_a_show(title):
            continue
        text = _part(item, ".event-arc-text")
        doors = re.search(r"Türöffnung:\s*(\d{1,2}:\d{2})", text)
        begin = re.search(r"Shows?:\s*(\d{1,2}:\d{2})", text)
        price = re.search(r"Preis:\s*(\d+)", text)
        ticket = item.select_one('.event-tickets a[href^="http"]')
        rows.append(
            _row(
                "mundwerk",
                url=link["href"],
                title=title,
                start_date=_fmt_date(start),
                doors_open=_clean_time(doors[1]) if doors else "",
                start_time=_clean_time(begin[1]) if begin else "",
                ticket_price=price[1] if price else "",
                ticket_currency="CHF" if price else "",
                ticket_url=ticket["href"] if ticket else "",
            )
        )
    return rows


def fetch_satellite() -> list[dict[str, str]]:
    """Satellite, Lausanne (EPFL) — cards reading "Mercredi 03 Mars"."""
    soup = _soup("https://satellite.bar/events/")
    if not soup:
        return []
    rows = []
    for link in soup.select("#eventList a.eventLink[href]"):
        text = " ".join(link.get_text(" ", strip=True).split())
        match = re.search(
            r"(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\s+"
            r"(\d{1,2})\s+(\w+)",
            text,
            re.IGNORECASE,
        )
        title = _part(link, ".card-title")
        if (
            not match
            or not title
            or not text.lower().startswith("concert")
            or _not_a_show(title)
        ):
            continue
        start = _coming_date(_month(match[2]), int(match[1]))
        if not _is_current(start):
            continue
        rows.append(
            _row(
                "satellite",
                url=urljoin("https://satellite.bar/events/", link["href"]),
                title=title,
                start_date=_fmt_date(start),
            )
        )
    return rows


def fetch_estrich() -> list[dict[str, str]]:
    """Estri.ch, Winistorf — "15 Jan", a series title and the bands below."""
    soup = _soup("https://www.estri.ch/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".event-small"):
        day, _, month = _part(item, ".event-date").partition(" ")
        if not day.isdigit():
            continue
        start = _coming_date(_month(month), int(day))
        head, bands = _part(item, "h3"), _part(item, "h5")
        if not head or not _is_current(start):
            continue
        title = f"{head}: {bands}" if bands else head
        ticket = item.select_one('a[href*="eventfrog"]')
        rows.append(
            _row(
                "estrich",
                title=title,
                performers=bands or head,
                start_date=_fmt_date(start),
                ticket_url=ticket["href"] if ticket else "",
                source_id=_source_id("estrich", start, title),
            )
        )
    return rows


def fetch_kultturm() -> list[dict[str, str]]:
    """Kult-Turm, Seewen SZ — cards and a "coming soon" list, with labels."""
    soup = _soup("https://www.kult-turm.ch/programm/")
    if not soup:
        return []
    rows = []
    for item in soup.select(".card-event, .coming-soon-list li"):
        pills = [p.get_text(strip=True) for p in item.select(".pill")]
        when = _part(item, ".event-datum")
        start = _numeric_date(when)
        link = item.select_one("a[href]")
        title = _part(item, "h3") or _part(
            item, ".coming-soon-list__titel > span:first-child"
        )
        if "Konzert" not in pills or not link or not title or not _is_current(start):
            continue
        support = _part(item, "h4") or _part(item, ".coming-soon-list__support")
        rows.append(
            _row(
                "kultturm",
                url=link["href"],
                title=title,
                description=support,
                styles=", ".join(p for p in pills if p != "Konzert"),
                start_date=_fmt_date(start),
                start_time=_clean_time(when),
            )
        )
    return rows


def fetch_boschbar() -> list[dict[str, str]]:
    """Boschbar, Zürich — one article per Monday, "Boschbar 21. Dezember 2026".

    Articles are free text. The first line that isn't a time or decoration is
    the act.
    """
    soup = _soup("https://www.boschbar.ch/")
    if not soup:
        return []
    rows = []
    for article in soup.select("article"):
        dates = _german_dates(_part(article, ".title"))
        if not dates or not _is_current(dates[0]):
            continue
        lines = [
            " ".join(p.get_text(" ", strip=True).split())
            for p in article.select("p:not(.title)")
        ]
        title = next(
            (
                line
                for line in lines
                if re.search(r"[^\W\d_]{3}", line)
                and not re.match(
                    r"doors|türe?n?\b|concert|konzert", line, re.IGNORECASE
                )
            ),
            "",
        )
        if not title or _not_a_show(title):
            continue
        rows.append(
            _row(
                "boschbar",
                title=title[:120],
                description=" ".join(lines)[:2000],
                start_date=_fmt_date(dates[0]),
                source_id=_source_id("boschbar", dates[0]),
            )
        )
    return rows


def fetch_helsinki() -> list[dict[str, str]]:
    """Helsinki, Zürich — div.event with day and month name, no year.

    "Bar 20 Uhr / Show 20:45 Uhr" gives doors and start; a "DJ's 23 Uhr" entry
    is a club night. Entries without a date are the gallery further down.
    """
    soup = _soup("https://www.helsinkiklub.ch/")
    if not soup:
        return []
    rows = []
    for item in soup.select("div.event[id]"):
        day = _part(item, ".day")
        if not day.isdigit():
            continue
        start = _coming_date(_month(_part(item, ".month")), int(day))
        for extra in item.select(".support .addition"):
            extra.decompose()
        top, support = _part(item, ".top"), _part(item, ".support")
        title = top or support
        times = _part(item, ".showtime").replace("\xa0", " ")
        if not title or not _is_current(start) or _not_a_show(title) or "DJ" in times:
            continue
        hours = _hours(times)
        ticket = item.select_one('.tickets a[href^="http"]')
        rows.append(
            _row(
                "helsinki",
                title=title,
                performers=", ".join(p for p in (top, support) if p),
                description=_part(item, ".description")[:2000],
                start_date=_fmt_date(start),
                doors_open=hours[0] if hours else "",
                start_time=hours[1] if len(hours) > 1 else "",
                ticket_url=ticket["href"] if ticket else "",
                source_id=item["id"],
            )
        )
    return rows


def _dated_blocks(soup, pattern: str):
    """(match, following lines) for each text line matching *pattern*."""
    blocks = []
    for raw in soup.get_text("\n", strip=True).split("\n"):
        line = " ".join(raw.split())
        match = re.match(pattern, line, re.IGNORECASE)
        if match:
            blocks.append((match, []))
        elif blocks and line:
            blocks[-1][1].append(line)
    return blocks


def fetch_district28() -> list[dict[str, str]]:
    """District 28, Siebnen — "18.12.2026:", then the bands, style and times."""
    soup = _soup("https://www.district28.ch/")
    if not soup:
        return []
    rows = []
    for match, lines in _dated_blocks(soup, r"(\d{2}\.\d{2}\.\d{4}):"):
        start = _numeric_date(match[1])
        if not lines or not _is_current(start) or _not_a_show(lines[0]):
            continue
        # The last block runs into the rest of the page.
        details = " ".join(lines[1:4])
        hours = _hours(details)
        rows.append(
            _row(
                "district28",
                title=lines[0],
                performers=lines[0],
                description=details,
                start_date=_fmt_date(start),
                doors_open=hours[0] if hours else "",
                start_time=hours[1] if len(hours) > 1 else "",
                source_id=_source_id("district28", start, lines[0]),
            )
        )
    return rows


def fetch_apa() -> list[dict[str, str]]:
    """APA KultA, Olten — "SA. 19. Dezember 2026", then bands and labels."""
    soup = _soup("https://www.apa-olten.ch/")
    if not soup:
        return []
    rows = []
    for match, lines in _dated_blocks(
        soup, r"(?:MO|DI|MI|DO|FR|SA|SO)\.?\s+(\d{1,2}\.\s*\w+\s+\d{4})"
    ):
        dates = _german_dates(match[1])
        if not dates or not _is_current(dates[0]):
            continue
        bands, labels = [], {}
        for line in lines:
            label, colon, value = line.partition(":")
            if colon:
                labels[label.strip().lower()] = value.strip()
                if label.strip().lower() == "tickets":
                    break
            elif not labels:
                bands.append(line)
        if not bands or _not_a_show(bands[0]):
            continue
        support = labels.get("support", "")
        doors = _hours(labels.get("doors", ""))
        begin = _hours(labels.get("show", ""))
        rows.append(
            _row(
                "apa",
                title=bands[0],
                # With several lines, the first is the night's name.
                performers=", ".join([*(bands[1:] or bands), *filter(None, [support])]),
                start_date=_fmt_date(dates[0]),
                doors_open=doors[0] if doors else "",
                start_time=begin[0] if begin else "",
                source_id=_source_id("apa", dates[0], bands[0]),
            )
        )
    return rows


def fetch_heavysound() -> list[dict[str, str]]:
    """Heavysound Bar, Olten — the bar's page shows its next concert.

    Often only one at a time, as a heading plus free text with the date in it.
    """
    soup = _soup("https://www.heavysound.ch/Heavysound-Bar.htm")
    if not soup:
        return []
    rows = []
    for heading in soup.find_all(["h1", "h2"]):
        title = " ".join(heading.get_text(" ", strip=True).split())
        title, live = re.subn(
            r"\W*Live in der Heavysound Bar.*$", "", title, flags=re.IGNORECASE
        )
        text = heading.find_next(id="multi_galerie_main_text")
        about = " ".join(text.get_text(" ", strip=True).split()) if text else ""
        dates = _german_dates(about)
        if not live or not title or not dates or not _is_current(dates[0]):
            continue
        rows.append(
            _row(
                "heavysound",
                title=title,
                performers=title.replace(" | ", ", "),
                description=about[:2000],
                start_date=_fmt_date(dates[0]),
                source_id=_source_id("heavysound", dates[0], title),
            )
        )
    return rows


def get_valhalla_event_urls() -> list[str]:
    """Valhalla, Basel — posters linking to Eventfrog, no text at all.

    Only links in Eventfrog's concert category are followed. The site's
    tracking parameters are dropped, so a link copied twice is one URL.
    """
    soup = _soup("https://valhalla-basel.ch/events/")
    if not soup:
        return []
    urls = []
    for link in soup.select('a[href*="eventfrog.ch/"][href*="/konzerte/"]'):
        url = re.split(r"[?#]", link["href"])[0]
        if url not in urls:
            urls.append(url)
    return urls


def parse_valhalla_event(url: str) -> dict[str, str] | None:
    """One Valhalla concert, from the JSON-LD on its Eventfrog page."""
    soup = _soup(url)
    if not soup:
        return None
    event = None
    for script in soup.select('script[type="application/ld+json"]'):
        with contextlib.suppress(ValueError):
            data = json.loads(script.get_text())
            for entry in data if isinstance(data, list) else [data]:
                if isinstance(entry, dict) and entry.get("@type") == "Event":
                    event = event or entry
    if not event:
        return None
    try:
        start = to_swiss_local(datetime.fromisoformat(event["startDate"]))
    except KeyError, ValueError:
        return None
    if not _is_current(start.date()):
        return None
    title = html_to_text(event.get("name") or "")
    offers = event.get("offers") or {}
    price = offers.get("lowPrice") if isinstance(offers, dict) else ""
    return _row(
        "valhalla",
        url=url,
        title=title,
        performers=", ".join(p.strip() for p in title.split("·")),
        description=html_to_text(event.get("description") or ""),
        start_date=_fmt_date(start),
        start_time=_fmt_time(start),
        ticket_price=(price or "").removesuffix(".00"),
        ticket_currency="CHF" if price else "",
        ticket_url=url,
        event_status=event.get("eventStatus") or "",
    )


def _dry_run() -> int:
    """Fetch every registered venue and print what came back, writing nothing.

    The check that matters before trusting any of this:
    ``uv run python -m diytracker.services.venue_parsers``. A parser that
    silently returns zero rows is indistinguishable from a venue with nothing
    booked, so the empty sources are called out at the end for eyeballing
    against the site.
    """
    from diytracker.services.scrape_events import configure_logging
    from diytracker.services.venue_sources import get_sources

    configure_logging()
    empty = []
    total = 0
    for source in get_sources():
        try:
            if source.is_listing:
                rows = source.fetcher() or []
            else:
                rows = [
                    row
                    for row in (source.parser(url) for url in source.discover() or [])
                    if row
                ]
        except Exception as exc:  # noqa: BLE001 - a dry run reports, never dies
            print(f"\n{source.key}: FAILED — {exc!r}")
            empty.append(source.key)
            continue
        total += len(rows)
        print(f"\n{source.key} ({source.venue.name.strip()}): {len(rows)} events")
        if not rows:
            empty.append(source.key)
        for row in rows:
            print(
                f"  {row['start_date']}  {row['start_time'] or '--:--'}  "
                f"{row['title'][:60]}"
            )
    print(f"\n{total} events from {len(get_sources())} sources")
    if empty:
        print(f"no events from: {', '.join(empty)} — check these against the site")
    return 0


if __name__ == "__main__":
    raise SystemExit(_dry_run())
