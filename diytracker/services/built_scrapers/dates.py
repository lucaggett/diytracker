"""Reading dates and times off venue pages, in German, French, Italian and
English. For scrapers built in the browser, which have to cope with any page;
the coded ones use the narrower helpers in venue_parsers.py.
"""

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from diytracker.services.venue import normalize_name as fold

ZURICH = ZoneInfo("Europe/Zurich")

# Whole words only (accents already folded): "Marktgasse 5" is not March.
_MONTHS = {
    word: number
    for number, words in enumerate(
        (
            "januar janvier gennaio january jan janv gen jaenner janner",
            "februar fevrier febbraio february feb fev fevr febr",
            "marz maerz mars marzo march mar mrz maer",
            "april avril aprile apr avr",
            "mai maggio may mag",
            "juni juin giugno june jun giu",
            "juli juillet luglio july jul juil lug",
            "august aout agosto aug aou ago",
            "september septembre settembre sep sept set sett",
            "oktober octobre ottobre october okt oct ott",
            "november novembre nov",
            "dezember decembre dicembre december dez dec dic",
        ),
        1,
    )
    for word in words.split()
}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?"
_DAY = r"(?<!\d)(\d{1,2})(?:er|st|nd|rd|th|°|º)?"
_YEAR = r"(?:,?\s*(\d{4})(?!\d))?"

_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})")
_NUMERIC = re.compile(
    r"(?<!\d)(\d{1,2})(?:\.\s?|/|-)(\d{1,2})(?:\.\s?|/|-)(\d{4})(?!\d)"
    r"|(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{2})(?![\d:])"
)
# "5.-7. März 2027": the first day, with the month and year of the last.
_RANGE = re.compile(
    rf"{_DAY}\.?\s*(?:-|–|—|/|bis|au|al|to|\+|&|und|et|e)\s*\d{{1,2}}\.?\s*{_MONTH}{_YEAR}"
)
_DAY_MONTH = re.compile(rf"{_DAY}\.?\s*(?:of |de |di )?{_MONTH}{_YEAR}")
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s*(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:]){_YEAR}")
_NO_YEAR = re.compile(
    r"(?<!\d)(\d{1,2})\.\s?(\d{1,2})\.(?!\s?\d{4})|(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)"
)
_BARE = re.compile(r"\D*(\d{1,2})\.(\d{1,2})\s*")


def _make(year, month, day, today):
    try:
        if year:
            return date(year, month, day)
    except ValueError:
        return None
    # No year printed: the next time this day comes round. Up to 30 days back
    # still counts as past, so an entry the venue forgot to remove is dropped
    # instead of reappearing a year later.
    for candidate_year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(candidate_year, month, day)
        except ValueError:
            continue
        if candidate >= today - timedelta(days=30):
            return candidate
    return None


def parse_date(text, today=None):
    """The first date in *text*, or None."""
    today = today or date.today()
    text = fold(text)
    if m := _ISO.search(text):
        return _make(int(m[1]), int(m[2]), int(m[3]), today)
    if m := _NUMERIC.search(text):
        day, month, year = (int(x) for x in m.groups() if x)
        return _make(year + 2000 if year < 100 else year, month, day, today)
    named = [m for m in (p.search(text) for p in (_RANGE, _DAY_MONTH)) if m]
    if named:
        m = min(named, key=lambda m: m.start())
        return _make(int(m[3] or 0), _MONTHS[m[2]], int(m[1]), today)
    if m := _MONTH_DAY.search(text):
        return _make(int(m[3] or 0), _MONTHS[m[1]], int(m[2]), today)
    if m := _NO_YEAR.search(text) or _BARE.fullmatch(text):
        day, month = (int(x) for x in m.groups() if x)
        return _make(0, month, day, today)
    return None


# A dot separates hours and minutes only next to "Uhr"/"h" or alone in its
# field; elsewhere 07.08. is a date.
_TIMES = (
    re.compile(r"(?<![\d.:])(\d{1,2}):(\d{2})(?!\d)(?:\s*([ap])\.?m)?"),
    re.compile(r"(?<![\d.])(\d{1,2})(?:\.(\d{2}))?\s*(?:uhr|h\b)"),
    re.compile(r"(?<!\d)(\d{1,2})\s?h\s?(\d{2})(?!\d)"),
    re.compile(r"(?<![\d.])(\d{1,2})()\s*([ap])\.?m\b"),
    re.compile(r"\bore (\d{1,2})(?:[.:](\d{2}))?(?!\d)"),
    re.compile(r"^(\d{1,2})\.(\d{2})$"),
)


def parse_time(text):
    """The first clock time in *text*, or None."""
    text = fold(text)
    found = [m for m in (p.search(text) for p in _TIMES) if m]
    if not found:
        return None
    # On a tie the longer match: "20h30" also reads as "20h".
    m = min(found, key=lambda m: (m.start(), -m.end()))
    hour, minute = int(m[1]), int(m[2] or 0)
    if m.re.groups == 3 and m[3]:
        hour = hour % 12 + (12 if m[3] == "p" else 0)
    try:
        return time(hour % 24 if hour == 24 else hour, minute)
    except ValueError:
        return None


def parse_iso(value):
    """(date, time or None) of a machine-readable value such as
    "2027-03-05T19:30:00Z", in local time; (None, None) if it isn't one.
    """
    value = (value or "").strip()
    try:
        if len(value) <= 10:
            return date.fromisoformat(value), None
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None, None
    if moment.tzinfo:
        moment = moment.astimezone(ZURICH)
    return moment.date(), moment.time().replace(tzinfo=None, second=0, microsecond=0)
