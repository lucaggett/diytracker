"""Band pages: acts parsed out of the free-text line-ups, local acts only.

`Event.acts` is whatever the submitter or scraper wrote: "Morbyda (DE) /
Blackened Speed Metal", "MADBALL [US] + Guests", "FRI:" headers, bullets.
split_lineup() turns that into clean names plus the bracketed tags next to
them ("DE", "CH", "Grind - St Gallen"), and slugify() gives each name its
/bands/<slug>/ address.

Only local acts get a page: bands from Switzerland, Liechtenstein or the
border region. Touring bands from further away are what every other listing
site already covers. Origin lives in the Act table, one row per slug, and the
row's source decides who may overwrite it: admin > research > tag. A slug with
no row, or an "unknown" one, gets no page until someone decides.
"""

import re
from collections import Counter

from diytracker.models import Act, Event, db
from diytracker.services.cache import cache
from diytracker.services.events import upcoming_filter
from diytracker.services.seo import slugify
from diytracker.utils import CANTONS, infer_canton_from_city

ORIGINS = ("local", "foreign", "unknown", "not_a_band")
SOURCES = ("tag", "research", "admin")
_SOURCE_RANK = {source: rank for rank, source in enumerate(SOURCES)}

# A page needs at least this much to say: one show coming up, or two in all.
MIN_SHOWS_PAST_ONLY = 2

# --- Line-up parsing ---------------------------------------------------------

_BRACKETED = re.compile(r"[(\[]\s*([^)\]]{1,60}?)\s*[)\]]")
_SPLIT = re.compile(r"\n|,|\||//| \+ |;")
# Collaborations ("Blaufinger x Plutopower2000"), split only after the
# descriptor is cut, so "PISSE - LE REZ-USINE x BONGO JOE" stays one act.
_COLLAB = re.compile(r" [xX] ")
_PLACEHOLDER = re.compile(r"\x01(\d+)\x01")
# What follows these is a genre, a venue or a note: "Morbyda / Blackened
# Speed Metal", "PISSE - LE REZ-USINE", "PICTURE THIS @ Alhambra". Spaces
# required on both sides, so AC/DC and Rez-Usine stay whole.
_DESCRIPTOR = re.compile(r" / | - | – | — | @ ")
_DAY_PREFIX = re.compile(
    r"^(?:mo|di|mi|do|fr|sa|so|mon|tue|wed|thu|fri|sat|sun|lu|ma|me|je|ve|di)"
    r"\.?\s*\d{0,2}\.?\d{0,2}\.?\s*:\s*",
    re.IGNORECASE,
)
_STOPLIST = frozenset(
    {
        "tba",
        "tbc",
        "tba.",
        "guest",
        "guests",
        "special guest",
        "special guests",
        "support",
        "supports",
        "more",
        "and more",
        "u.a.",
        "and many more",
        "dj",
        "djs",
        "live",
        "line-up",
        "lineup",
        "doors",
        "afterparty",
        "aftershow party",
        "open air",
        # Day headers written without a colon ("FREITAG (Rock / Garage)").
        "montag",
        "dienstag",
        "mittwoch",
        "donnerstag",
        "freitag",
        "samstag",
        "sonntag",
        "friday",
        "saturday",
        "sunday",
        "vendredi",
        "samedi",
        "dimanche",
    }
)
# Not bands: DJs and party slots ("DJ Bravocado", "Afterparty by Mr. Decay",
# "Warm-up & Afterparty by Elektrobar", "by Sternsnoops").
_NOT_A_BAND = re.compile(
    r"^(?:dj|djs|by)\b|after\s*-?\s*party|aftershow|warm-?up|\bdj[- ]set\b",
    re.IGNORECASE,
)
_MAX_CHARS = 60
_MAX_WORDS = 6


def split_lineup(raw, event_name=None):
    """[(name, [tags])] from a free-text line-up, deduplicated by slug.

    Tags are the bracketed bits next to a name, uppercased: "(DE)" → "DE",
    "[Grind - St Gallen]" → "GRIND - ST GALLEN". The event's own name is
    dropped when it turns up in the line-up (series like "Metal Monday").
    """
    event_key = slugify(event_name) if event_name else None
    seen = set()
    out = []
    for line in (raw or "").split("\n"):
        # Brackets become placeholders first, so "[SYNTH PUNK, DE]" isn't
        # split at its comma and each name keeps the tags written next to it.
        tags_by_index = []

        def _stash(match, tags_by_index=tags_by_index):
            tags_by_index.append(match.group(1).strip().upper())
            return f" \x01{len(tags_by_index) - 1}\x01 "

        stashed = _BRACKETED.sub(_stash, line)
        pieces = []
        for piece in _SPLIT.split(stashed):
            head = _DESCRIPTOR.split(piece, maxsplit=1)[0]
            tags = [tags_by_index[int(i)] for i in _PLACEHOLDER.findall(piece)]
            pieces += [(part, tags) for part in _COLLAB.split(head)]
        for piece, piece_tags in pieces:
            tags = list(piece_tags)
            name = _clean_name(_PLACEHOLDER.sub(" ", piece))
            if not name:
                continue
            # A bare country code after the name: "Expellow CH",
            # "Sharks In Your Mouth IT".
            words = name.split()
            if (
                len(words) > 1
                and words[-1].upper() in _ALL_CODES
                and words[-1].isupper()
            ):
                tags.append(words[-1])
                name = " ".join(words[:-1])
            slug = slugify(name)
            if not slug or slug in seen or slug == event_key:
                continue
            seen.add(slug)
            out.append((name, tags))
    return out


def _clean_name(piece):
    name = _DESCRIPTOR.split(piece, maxsplit=1)[0]
    name = name.strip(" \t-–—•*·>")
    name = _DAY_PREFIX.sub("", name)
    name = re.sub(r"\s+", " ", name).strip(" .:;!-–—")
    if not name or name.casefold() in _STOPLIST:
        return ""
    if name.casefold().startswith(("special guest", "support:", "+ guest")):
        return ""
    if _NOT_A_BAND.search(name):
        return ""
    if len(name) > _MAX_CHARS or len(name.split()) > _MAX_WORDS:
        return ""
    return name


# --- Origin from tags -----------------------------------------------------

# Canton codes that are also common country codes: "(FR)" next to a band is
# France far more often than Fribourg, "(BE)" Belgium or Bern. They decide
# nothing on their own.
_AMBIGUOUS_CODES = frozenset(
    {"BE", "FR", "GE", "GR", "NE", "AR", "SG", "SO", "LU", "GL"}
)
_LOCAL_CODES = frozenset({"CH", "SUI", "SWI", "LI", "FL"}) | (
    frozenset(CANTONS) - _AMBIGUOUS_CODES
)
_LOCAL_WORDS = frozenset(
    {
        "switzerland",
        "schweiz",
        "suisse",
        "svizzera",
        "swiss",
        "liechtenstein",
        "züri",
        "zueri",
        "zureich",
        "zurich",
        "geneva",
        "genf",
        "lausanne",
        "basel",
        "bern",
        "biel",
        "bienne",
        "luzern",
        "lucerne",
        "st gallen",
        "st. gallen",
        "winterthur",
        "fribourg",
        "freiburg ch",
        "neuchâtel",
        "neuchatel",
        "lugano",
        "chur",
        "thun",
        "olten",
        "aarau",
        "baden",
        "zug",
        "schaffhausen",
        "solothurn",
        "sion",
        "west switzerland",
        "romandie",
    }
)
# Border towns whose bands are part of the local scene (user decision,
# 2026-12): Konstanz, the Basel and Geneva agglomerations, Vorarlberg, the
# lakes south of Ticino.
BORDER_PLACES = frozenset(
    {
        "konstanz",
        "lörrach",
        "loerrach",
        "weil am rhein",
        "singen",
        "waldshut",
        "annemasse",
        "saint-louis",
        "st-louis",
        "saint louis",
        "thonon",
        "pontarlier",
        "bregenz",
        "feldkirch",
        "dornbirn",
        "vorarlberg",
        "como",
        "varese",
        "chiasso",
    }
)
_FOREIGN_CODES = frozenset(
    {
        "DE",
        "GER",
        "AT",
        "AUT",
        "IT",
        "ITA",
        "ES",
        "ESP",
        "PT",
        "NL",
        "UK",
        "GB",
        "IE",
        "DK",
        "SE",
        "SWE",
        "NO",
        "FI",
        "FIN",
        "IS",
        "PL",
        "CZ",
        "SK",
        "HU",
        "SI",
        "HR",
        "RS",
        "RO",
        "BG",
        "GR",
        "TR",
        "UA",
        "RU",
        "US",
        "USA",
        "CA",
        "MX",
        "BR",
        "AU",
        "NZ",
        "JP",
        "JPN",
        "KR",
        "CN",
        "IL",
        "ZA",
    }
)
_FOREIGN_WORDS = frozenset(
    {
        "germany",
        "deutschland",
        "austria",
        "italy",
        "italia",
        "france",
        "spain",
        "uk",
        "england",
        "japan",
        "usa",
        "canada",
        "sweden",
        "norway",
        "finland",
        "denmark",
        "netherlands",
        "belgium",
        "poland",
        "berlin",
        "hamburg",
        "munich",
        "münchen",
        "wien",
        "vienna",
        "paris",
        "london",
        "milano",
    }
)


_ALL_CODES = _LOCAL_CODES | _FOREIGN_CODES | _AMBIGUOUS_CODES


def classify_from_tags(tags):
    """("local" | "foreign" | "unknown", place or "") from line-up tags.

    Local evidence: CH/LI, an unambiguous canton code, a Swiss city or a
    border town. Foreign: a country code or name. Both, or neither (or only
    an ambiguous code like BE/FR): unknown.
    """
    local, foreign = set(), set()
    for tag in tags:
        for part in re.split(r"\s*(?:/|\+|,| - |–|—)\s*", tag):
            word = part.strip().casefold()
            if not word:
                continue
            code = part.strip().upper()
            if word in BORDER_PLACES:
                local.add(part.strip().title())
            elif code in _LOCAL_CODES or word in _LOCAL_WORDS:
                local.add(_local_place(code, word))
            elif infer_canton_from_city(word):
                local.add(part.strip().title())
            elif code in _FOREIGN_CODES or word in _FOREIGN_WORDS:
                foreign.add(code)
            else:
                # Place words inside a longer tag: "WEST SWITZERLAND
                # HARDCORE", "ZÜRI PUNK", "DEATHMETAL WINTERTHUR".
                tokens = set(re.findall(r"[\w.]+", word))
                if tokens & (_LOCAL_WORDS | BORDER_PLACES):
                    local.add("")
                elif tokens & _FOREIGN_WORDS:
                    foreign.add(word.upper())
    if local and not foreign:
        named = sorted(p for p in local if p)
        return "local", named[0] if named else ""
    if foreign and not local:
        return "foreign", min(foreign)
    return "unknown", ""


def _local_place(code, word):
    if code in CANTONS:
        return CANTONS[code]
    if code in {"CH", "SUI", "SWI"} or word in {
        "switzerland",
        "schweiz",
        "suisse",
        "swiss",
    }:
        return ""
    if code in {"LI", "FL"} or word == "liechtenstein":
        return "Liechtenstein"
    return word.title()


# --- The directory ----------------------------------------------------------


@cache.memoize()
def act_directory():
    """{slug: {...}} for every act in any line-up, with its stored origin.

    Built from all events (not a two-year window), so a band never loses its
    page because its old shows aged out. Keys per act: name, event_ids,
    upcoming_ids, venue_ids, tags, origin, place, source, has_page.
    """
    upcoming = {row.id for row in db.session.query(Event.id).filter(upcoming_filter())}
    acts = {}
    spellings = {}
    rows = db.session.query(
        Event.id, Event.name, Event.acts, Event.venue_id, Event.updated_at
    ).filter(Event.acts.isnot(None))
    for event_id, event_name, raw, venue_id, updated_at in rows:
        for name, tags in split_lineup(raw, event_name):
            slug = slugify(name)
            entry = acts.setdefault(
                slug,
                {
                    "slug": slug,
                    "event_ids": [],
                    "upcoming_ids": [],
                    "venue_ids": set(),
                    "tags": Counter(),
                    "lastmod": None,
                },
            )
            if updated_at and (
                entry["lastmod"] is None or updated_at > entry["lastmod"]
            ):
                entry["lastmod"] = updated_at
            entry["event_ids"].append(event_id)
            if event_id in upcoming:
                entry["upcoming_ids"].append(event_id)
            entry["venue_ids"].add(venue_id)
            entry["tags"].update(tags)
            spellings.setdefault(slug, Counter())[name] += 1

    stored = {act.slug: act for act in Act.query}
    for slug, entry in acts.items():
        act = stored.get(slug)
        entry["name"] = act.name if act else _preferred_spelling(spellings[slug])
        entry["origin"] = act.origin if act else "unknown"
        entry["place"] = (act.place or "") if act else ""
        entry["source"] = act.source if act else None
        entry["has_page"] = entry["origin"] == "local" and meets_show_threshold(entry)
    return acts


def meets_show_threshold(entry):
    return bool(entry["upcoming_ids"]) or len(entry["event_ids"]) >= MIN_SHOWS_PAST_ONLY


def _preferred_spelling(counter):
    # Most frequent; on a tie, mixed case over ALL CAPS, then alphabetical.
    return max(counter.items(), key=lambda kv: (kv[1], not kv[0].isupper(), kv[0]))[0]


def band_pages():
    """{slug: entry} for the acts that have a public page."""
    return {slug: e for slug, e in act_directory().items() if e["has_page"]}


def act_links(event):
    """[(name, slug or None)] for an event's line-up; slug only when the act
    has a page.
    """
    directory = act_directory()
    links = []
    for name, _tags in split_lineup(event.acts, event.name):
        entry = directory.get(slugify(name))
        links.append((name, entry["slug"] if entry and entry["has_page"] else None))
    return links


# --- Writing origins --------------------------------------------------------


def set_origin(slug, origin, source, *, name=None, place=None, evidence=None):
    """Stage an origin decision for *slug*. Returns False (and changes
    nothing) when an existing row came from a stronger source.
    """
    if origin not in ORIGINS:
        raise ValueError(f"unknown origin: {origin!r}")
    if source not in SOURCES:
        raise ValueError(f"unknown source: {source!r}")
    act = Act.query.filter_by(slug=slug).first()
    if act is not None and _SOURCE_RANK[act.source] > _SOURCE_RANK[source]:
        return False
    if act is None:
        act = Act(slug=slug, name=name or slug)
        db.session.add(act)
    if name:
        act.name = name
    act.origin = origin
    act.source = source
    if place is not None:
        act.place = place or None
    if evidence is not None:
        act.evidence = evidence or None
    return True


def classify_unrowed_from_tags():
    """Write `tag` rows for acts that meet the show threshold, have no row
    yet, and whose tags decide their origin. Returns {origin: count}.
    """
    counts = Counter()
    for slug, entry in act_directory().items():
        if entry["source"] is not None or not meets_show_threshold(entry):
            continue
        origin, place = classify_from_tags(entry["tags"])
        if origin == "unknown":
            continue
        set_origin(slug, origin, "tag", name=entry["name"], place=place)
        counts[origin] += 1
    return dict(counts)
