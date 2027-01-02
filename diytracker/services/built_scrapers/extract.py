"""Applying selectors to a page: {"item": sel, "fields": {name: sel}}.

A field's selector is relative to the item; "" means the item itself. An
optional "detail": {name: sel} is applied to the <body> of the event's own page,
the one its link leads to. An optional "block": {name: [text, ...]}, which works
for feeds too, drops events with one of the texts in that field.
"""

from contextlib import contextmanager
from urllib.parse import urljoin

from soupsieve import SelectorSyntaxError

from diytracker.services.built_scrapers.dates import parse_date, parse_iso, parse_time
from diytracker.services.built_scrapers.page import base_url, clean
from diytracker.services.venue import normalize_name as fold

FIELDS = (
    "title",
    "date",
    "time",
    "end_date",
    "link",
    "price",
    "performers",
    "description",
)
# Title and date identify an event, so they have to be on the list.
DETAIL_FIELDS = tuple(f for f in FIELDS if f not in ("title", "date", "link"))
# What a blocklist of a coded scraper can look at: keys of its rows.
CODED_BLOCK_FIELDS = (
    "title",
    "performers",
    "styles",
    "description",
    "venue_name",
    "city",
    "organizer",
)
MAX_ITEMS = 500


class ConfigError(ValueError):
    """Message is shown to the user."""


@contextmanager
def _selector_errors():
    try:
        yield
    except (SelectorSyntaxError, NotImplementedError) as exc:
        raise ConfigError(f"Invalid selector: {str(exc).splitlines()[0]}") from None


def _selectors(found, allowed):
    return {
        name: sel.strip()
        for name, sel in found.items()
        if name in allowed and isinstance(sel, str)
    }


def check_block(config, fields=FIELDS):
    """The {"block": ...} part of a config from the browser, or {}."""
    found = config.get("block") if isinstance(config, dict) else None
    if not isinstance(found, dict):
        return {}
    block = {}
    for name, texts in found.items():
        if name not in fields or not isinstance(texts, list):
            continue
        # fold() can leave nothing, and "" is contained in everything.
        kept = [t.strip() for t in texts if isinstance(t, str) and fold(t)]
        if len(kept) > 100 or any(len(t) > 200 for t in kept):
            raise ConfigError("A blocklist is too long.")
        if kept:
            block[name] = kept
    return {"block": block} if block else {}


def as_text(name, value):
    """A row's value as the builder shows it and blocklists see it."""
    return value.strftime("%H:%M") if name == "time" and value else str(value or "")


def is_blocked(row, config):
    return any(
        fold(text) in fold(as_text(name, row.get(name)))
        for name, texts in config.get("block", {}).items()
        for text in texts
    )


def check_config(config):
    """A clean copy of a config from the browser. Raises ConfigError."""
    if not isinstance(config, dict) or not isinstance(config.get("fields"), dict):
        raise ConfigError("Malformed selectors.")
    item = config.get("item")
    if not isinstance(item, str) or not item.strip():
        raise ConfigError("Pick an event on the page first.")
    detail = config.get("detail") or {}
    if not isinstance(detail, dict):
        raise ConfigError("Malformed selectors.")
    fields = _selectors(config["fields"], FIELDS)
    detail = _selectors(detail, DETAIL_FIELDS)
    if any(len(s) > 500 for s in (item, *fields.values(), *detail.values())):
        raise ConfigError("A selector is too long.")
    checked = {"item": item.strip(), "fields": fields}
    if detail:
        if "link" not in fields:
            raise ConfigError("Details from the event's page need the link to it.")
        checked["detail"] = detail
    return checked | check_block(config)


def new_row(**values):
    return dict.fromkeys(FIELDS) | values


def _text(tag):
    return " ".join(tag.get_text(" ", strip=True).split())


def _href(tag):
    link = tag if tag.name == "a" else tag.select_one("a[href]") or tag.find_parent("a")
    return link.get("href") if link else None


def _moment(tag):
    """(date, time) of an element: its machine-readable value, else its text."""
    node = tag if tag.get("datetime") else tag.select_one("[datetime]") or tag
    day, clock = parse_iso(node.get("datetime") or tag.get("content"))
    text = _text(tag)
    return day or parse_date(text), clock or parse_time(text)


def _fill(row, root, selectors, base):
    for name, selector in selectors.items():
        tag = root.select_one(selector) if selector else root
        if tag is None:
            continue
        if name == "date":
            row["date"], clock = _moment(tag)
            row["time"] = row["time"] or clock
        elif name == "time":
            row["time"] = parse_time(_text(tag)) or row["time"]
        elif name == "end_date":
            row["end_date"] = _moment(tag)[0]
        elif name == "link":
            found = _href(tag)
            try:
                found = urljoin(base, found.strip()) if found else ""
            except ValueError:  # malformed address on the page
                found = ""
            if found.startswith(("http://", "https://")):
                row[name] = found
        else:
            row[name] = _text(tag)


@_selector_errors()
def extract(config, html, url):
    """One row per event block. Rows may lack a title or date; the caller
    decides what to do with those. Raises ConfigError on a bad selector.
    """
    soup = clean(html)
    base = base_url(soup, url)
    rows = []
    for item in soup.select(config["item"], limit=MAX_ITEMS):
        row = new_row()
        _fill(row, item, config["fields"], base)
        rows.append(row)
    return rows


@_selector_errors()
def extract_detail(row, detail, html, url):
    """Add to *row* what the event's own page says. Raises ConfigError."""
    soup = clean(html)
    _fill(row, soup.body or soup, detail, base_url(soup, url))
