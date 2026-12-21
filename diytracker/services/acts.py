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
from difflib import SequenceMatcher

from flask import has_app_context

from diytracker.models import Act, Event, db
from diytracker.services.cache import cache
from diytracker.services.events import upcoming_filter
from diytracker.services.seo import slugify
from diytracker.utils import CANTONS, infer_canton_from_city

ORIGINS = ("local", "foreign", "unknown", "not_a_band")
# Weakest first. "submitter" is a logged-in non-admin's own pick on /submit
# ("New band · local"): recorded, but no page until an admin confirms it,
# because band pages are for reviewed local acts only.
SOURCES = ("submitter", "tag", "research", "admin")
UNREVIEWED_SOURCES = frozenset({"submitter"})
_SOURCE_RANK = {source: rank for rank, source in enumerate(SOURCES)}

# A page needs at least this much to say: one show coming up, or two in all.
MIN_SHOWS_PAST_ONLY = 2

# --- Line-up parsing ---------------------------------------------------------

# A bracket glued to letters on its right is part of the name, not a tag:
# "In'litnm(e)nt". "Farabi(Japan)" is still a tag.
_BRACKETED = re.compile(r"[(\[]\s*([^)\]]{1,60}?)\s*[)\]](?!\w)")
# "&" separates acts only right after a tag, "Ektomorf (HUN) & Fear Lab (CH)";
# elsewhere it is as often part of the name ("betty & the surf-maniacs").
# It also does next to a name from WHOLE_NAMES.
_SPLIT = re.compile(r"\n|,|\||//| \+ |;|(?<=[\x01\x02])\s+&\s+|\s+&\s+(?=\x02)")
# Bands whose name contains a separator. They are read as one act everywhere
# (submit page, queue, event pages), whether or not they are stored yet. Add
# a band here when its name comes out in pieces.
WHOLE_NAMES = (
    "I, Delusionist",
    "Different, Separate Band",
)
_WHOLE = re.compile(r"\x02(\d+)\x02")


def _whole_name_pattern(name):
    """Matches *name* in any case, with its punctuation typed, left out or
    turned into a line break ("I⏎Delusionist").
    """
    words = [re.escape(word) for word in re.findall(r"\w+", name)]
    return re.compile(
        r"(?<!\w)" + r"[^\w()\[\]]{1,4}".join(words) + r"(?!\w)", re.IGNORECASE
    )


_WHOLE_PATTERNS = tuple(_whole_name_pattern(name) for name in WHOLE_NAMES)
# Collaborations ("Blaufinger x Plutopower2000", "VIRAL PAIN X FRANST", "The
# Monsters vs. The Attycs"), split only after the descriptor is cut, so
# "PISSE - LE REZ-USINE x BONGO JOE" stays one act.
_COLLAB = re.compile(r" [xX] | vs\.? ", re.IGNORECASE)
# A credit for a party slot: everything in it goes, collaborators too
# ("by Sternsnoops x KIFF Allstars").
_CREDIT = re.compile(r"^[\s\-–—•*·>]*by\s", re.IGNORECASE)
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
# Dates left over from day headers ("Mittwoch, 01. Juli 2026" splits at the
# comma): "01. Juli 2026", "3 août", "12.06.", "12.06.2026".
_DATE = re.compile(
    r"^\d{1,2}\.?\s*(?:jan|feb|m[äa]r|apr|ma[iy]|jun|jul|aug|ao[uû]|sep|o[ck]t"
    r"|nov|de[zc]|d[ée]c|janv|f[ée]v|avr|juin|juil|gen|giu|lug|ago|set|ott|dic)"
    r"[a-zéû]*\.?(?:\s+\d{2,4})?$"
    r"|^\d{1,2}\.\d{1,2}\.(?:\d{2,4})?$",
    re.IGNORECASE,
)
_MAX_CHARS = 60
_MAX_WORDS = 6


def split_lineup(raw, event_name=None, keep=()):
    """[(name, [tags])] from a free-text line-up, deduplicated by slug.

    Tags are the bracketed bits next to a name, uppercased: "(DE)" → "DE",
    "[Grind - St Gallen]" → "GRIND - ST GALLEN". The event's own name is
    dropped when it turns up in the line-up (series like "Metal Monday").

    *keep* is the slugs of names known to be whole (stored acts). Two
    neighbouring pieces that join into one are one act, whatever split them
    ("I, Delusionist", or "I⏎Delusionist" from the submit form), and a known
    name keeps a last word that looks like a code ("OG LU"). WHOLE_NAMES
    are kept whole without being in *keep*.
    """
    event_key = slugify(event_name) if event_name else None
    keep = frozenset(keep)
    raw = raw or ""
    for i, pattern in enumerate(_WHOLE_PATTERNS):
        raw = pattern.sub(f"\x02{i}\x02", raw)
    named = []
    for line in raw.split("\n"):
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
            if _CREDIT.match(head):
                continue
            tags = [tags_by_index[int(i)] for i in _PLACEHOLDER.findall(piece)]
            pieces += [(part, tags) for part in _COLLAB.split(head)]
        for piece, raw_tags in pieces:
            name = _clean_name(_PLACEHOLDER.sub(" ", piece))
            if not name:
                continue
            name = _WHOLE.sub(lambda m: WHOLE_NAMES[int(m.group(1))], name)
            piece_tags = raw_tags
            if named and slugify(f"{named[-1][0]} {name}") in keep:
                prev, prev_tags = named.pop()
                name, piece_tags = f"{prev}, {name}", prev_tags + piece_tags
            named.append((name, list(piece_tags)))
    seen = set()
    out = []
    for raw_name, tags in named:
        name = raw_name
        # A bare country code after the name: "Expellow CH",
        # "Sharks In Your Mouth IT". In an ALL-CAPS name (scraped line-ups
        # often are) a code that is also an everyday word is just the
        # last word: "LET IT BE", "JUST SAY NO", "ALL OF US".
        words = name.split()
        if (
            len(words) > 1
            and words[-1].upper() in _ALL_CODES
            and words[-1].isupper()
            and not (name.isupper() and words[-1] in _WORD_CODES)
            and slugify(name) not in keep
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
    if _NOT_A_BAND.search(name) or _DATE.match(name):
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
COUNTRY_AND_CANTON_CODES = _ALL_CODES
# Codes that are also ordinary words (EN/DE/FR/IT/ES), so a bare one ending
# an ALL-CAPS name is more likely part of it than a country tag. Bracketed,
# "(IT)" is still a tag.
_WORD_CODES = frozenset(
    {"AT", "BE", "ES", "IL", "IS", "IT", "NE", "NO", "SE", "SI", "SO", "US"}
)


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


# Halves of "A & B" that never make it a pair of bands ("SiAM! & Band").
_GENERIC_PARTNERS = frozenset(
    {"band", "the band", "his band", "her band", "friends", "guests", "co"}
)


def _compact(slug):
    # "cry-o-state-cannibalism" and "cryostate-cannibalism" are one band.
    return slug.replace("-", "")


@cache.memoize()
def _directory():
    """(acts, links): the act directory, and for each slug a line-up can
    produce, the [(display name, directory slug)] it stands for.

    Spellings fold into one act: slugs that differ only in hyphens, and
    slugs with an Act row whose alias_of names another. "A & B" counts as
    two acts when either half also plays on its own.
    """
    upcoming = {row.id for row in db.session.query(Event.id).filter(upcoming_filter())}
    stored = {act.slug: act for act in Act.query}
    rows = db.session.query(
        Event.id, Event.name, Event.acts, Event.venue_id, Event.updated_at
    ).filter(Event.acts.isnot(None))
    lineups = [
        (event_id, venue_id, updated_at, split_lineup(raw, event_name, keep=stored))
        for event_id, event_name, raw, venue_id, updated_at in rows
    ]

    # "A & B" slugs that stand for two acts → their halves.
    solo = {slugify(name) for *_, names in lineups for name, _ in names}
    pairs = {}
    for *_, names in lineups:
        for name, _tags in names:
            slug = slugify(name)
            if slug not in pairs:
                pairs[slug] = _split_pair(name, slug, solo, stored)

    def halves(name):
        return pairs.get(slugify(name)) or [name]

    # Each name slug → the slug of the act it belongs to.
    seen = Counter(
        slugify(half)
        for *_, names in lineups
        for name, _tags in names
        for half in halves(name)
    )
    seen.update(dict.fromkeys(stored, 0))
    canonical = _canonical_slugs(seen, stored)

    acts = {}
    spellings = {}
    for event_id, venue_id, updated_at, names in lineups:
        for name, tags in names:
            for half in halves(name):
                slug = canonical[slugify(half)]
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
                spellings.setdefault(slug, Counter())[half] += 1
                if entry["event_ids"] and entry["event_ids"][-1] == event_id:
                    continue  # two spellings in one line-up
                if updated_at and (
                    entry["lastmod"] is None or updated_at > entry["lastmod"]
                ):
                    entry["lastmod"] = updated_at
                entry["event_ids"].append(event_id)
                if event_id in upcoming:
                    entry["upcoming_ids"].append(event_id)
                entry["venue_ids"].add(venue_id)
                entry["tags"].update(tags)

    for slug, entry in acts.items():
        act = stored.get(slug)
        entry["name"] = act.name if act else _preferred_spelling(spellings[slug])
        entry["spellings"] = sorted(set(spellings[slug]) - {entry["name"]})
        entry["origin"] = act.origin if act else "unknown"
        entry["place"] = (act.place or "") if act else ""
        entry["source"] = act.source if act else None
        entry["has_page"] = (
            entry["origin"] == "local"
            and entry["source"] not in UNREVIEWED_SOURCES
            and meets_show_threshold(entry)
        )

    links = {
        slug: [(half, canonical[slugify(half)]) for half in pair]
        for slug, pair in pairs.items()
        if pair
    }
    links.update(
        (slug, [(None, target)])
        for slug, target in canonical.items()
        if slug not in links
    )
    return acts, links


@cache.memoize()
def _kept_slugs():
    """Slugs of every stored act: names split_lineup keeps whole."""
    return frozenset(slug for (slug,) in db.session.query(Act.slug))


def known_act_slugs():
    """Public face of _kept_slugs() (memoized in the shared cache). Empty
    outside an app context, so pure-text callers still split, just without
    the known-name joins ("I, Delusionist").
    """
    if not has_app_context():
        return frozenset()
    return _kept_slugs()


def _split_pair(name, slug, solo, stored):
    """The halves of "A & B" when it is two bands: one half plays on its own
    elsewhere, and nobody stored a decision for the pair. Else None.
    """
    if " & " not in name or slug in stored:
        return None
    halves = [half.strip() for half in name.split(" & ")]
    if any(
        not slugify(half) or half.casefold() in _GENERIC_PARTNERS for half in halves
    ):
        return None
    if any(slugify(half) in solo for half in halves):
        return halves
    return None


def _canonical_slugs(seen, stored):
    """{slug: slug of its act} for every slug in *seen* ({slug: shows}).

    Explicit aliases first, then variants that differ only in hyphens. In a
    group, the act with the strongest stored decision keeps its slug, so a
    decided band's URL never moves; undecided groups take the most-seen one.
    """
    # An alias also catches its own hyphen variants, as a decision does.
    alias_rows = {_compact(slug): act for slug, act in stored.items() if act.alias_of}

    def follow(slug):
        for _ in range(5):  # alias chains are short; this also stops cycles
            act = stored.get(slug)
            if act is None:
                act = alias_rows.get(_compact(slug))
            if act is None or not act.alias_of or act.alias_of == slug:
                break
            slug = act.alias_of
        return slug

    target = {slug: follow(slug) for slug in seen}
    shows = Counter()
    for slug, t in target.items():
        shows[t] += seen[slug]
    groups = {}
    for slug in set(target.values()):
        groups.setdefault(_compact(slug), []).append(slug)

    def rank(slug):
        act = stored.get(slug)
        decided = act is not None and not act.alias_of
        weight = _SOURCE_RANK[act.source] if decided else -1
        return (weight, shows[slug], [-ord(c) for c in slug])

    winner = {}
    for members in groups.values():
        best = max(members, key=rank)
        for member in members:
            winner[member] = best
    return {slug: winner[t] for slug, t in target.items()}


def act_directory():
    """{slug: {...}} for every act in any line-up, with its stored origin.

    Built from all events (not a two-year window), so a band never loses its
    page because its old shows aged out. Keys per act: name, spellings,
    event_ids, upcoming_ids, venue_ids, tags, origin, place, source,
    has_page.
    """
    return _directory()[0]


def canonical_slug(slug):
    """The directory slug for *slug*, which may be another spelling."""
    links = _directory()[1].get(slug)
    return links[0][1] if links and len(links) == 1 else slug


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
    directory, resolved = _directory()
    links = []
    for name, _tags in split_lineup(event.acts, event.name, keep=_kept_slugs()):
        slug = slugify(name)
        for display, target in resolved.get(slug, [(name, slug)]):
            entry = directory.get(target)
            links.append(
                (display or name, target if entry and entry["has_page"] else None)
            )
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
    act.alias_of = None
    if place is not None:
        act.place = place or None
    if evidence is not None:
        act.evidence = evidence or None
    return True


def set_alias(slug, target, source, *, name=None, evidence=None):
    """Stage *slug* as another spelling of *target*: its shows count for
    that band and its URL redirects there. Same source rule as set_origin.
    """
    if source not in SOURCES:
        raise ValueError(f"unknown source: {source!r}")
    if not target or target == slug:
        raise ValueError(f"{slug}: alias_of must name another band")
    act = Act.query.filter_by(slug=slug).first()
    if act is not None and _SOURCE_RANK[act.source] > _SOURCE_RANK[source]:
        return False
    if act is None:
        act = Act(slug=slug, name=name or slug)
        db.session.add(act)
    if name:
        act.name = name
    act.origin = "unknown"
    act.source = source
    act.alias_of = target
    act.place = None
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


# --- Matching a new line-up -------------------------------------------------

# A misspelling scores high against the band it belongs to ("goodbye-jonnys"
# vs "goodbye-johnnys": 0.96); two different short names rarely do.
_SIMILAR_CUTOFF = 0.85
_MAX_SUGGESTIONS = 3


def _similar(slug, directory):
    """[(slug, entry)] of up to three known acts whose slug is close to
    *slug*: a probable misspelling, offered for the admin to confirm.
    """
    key = _compact(slug)
    if len(key) < 4:
        return []
    scored = []
    for other, entry in directory.items():
        other_key = _compact(other)
        if abs(len(other_key) - len(key)) > max(2, len(key) // 4):
            continue
        matcher = SequenceMatcher(None, key, other_key)
        if matcher.quick_ratio() < _SIMILAR_CUTOFF:
            continue
        ratio = matcher.ratio()
        if ratio >= _SIMILAR_CUTOFF:
            scored.append((ratio, len(entry["event_ids"]), other, entry))
    scored.sort(key=lambda s: (-s[0], -s[1], s[2]))
    return [(other, entry) for _r, _n, other, entry in scored[:_MAX_SUGGESTIONS]]


def lineup_index():
    """What match_lineup() looks names up in. Pass it in when matching many
    line-ups: loading it from the cache is most of the work of one match.
    """
    directory, resolved = _directory()
    by_compact = {}
    for slug, entry in directory.items():
        by_compact.setdefault(_compact(slug), entry["slug"])
    return directory, resolved, by_compact, _kept_slugs()


def match_lineup(raw, event_name=None, suggest=True, index=None):
    """What each act in a line-up that is about to be published matches.

    [{name, slug, tags, match, kind, suggestions, tag_origin, tag_place}] in
    line-up
    order. *slug* is the name's own slug, the key the queue's choices are
    posted under. kind:

    - "known": the name (or a hyphen variant, or an alias) is already a
      band; *match* is its directory entry. The event joins it by itself.
    - "new": no band by that name. *suggestions* are close spellings of
      known bands, [(slug, entry)], which the admin may pick instead.

    *tag_origin* is what the line-up's own tag says ("(CH)" → "local"), so a
    new band can be classified the moment it arrives. Looking for close
    spellings is the slow part; *suggest* turns it off.
    """
    directory, resolved, by_compact, kept = index or lineup_index()
    out = []
    for name, tags in split_lineup(raw, event_name, keep=kept):
        own = slugify(name)
        # A spelling no line-up has used yet still folds by its hyphens.
        default = [(name, by_compact.get(_compact(own), own))]
        for display, target in resolved.get(own, default):
            shown = display or name
            origin, place = classify_from_tags(Counter(tags))
            slug = slugify(shown)
            entry = directory.get(target)
            item = {
                "name": shown,
                "slug": slug,
                "tags": tags,
                "tag_origin": origin,
                "tag_place": place,
                "match": None,
                "kind": "new",
                "suggestions": [],
            }
            if entry is not None:
                item.update(match=entry, kind="known")
            elif suggest:
                item["suggestions"] = _similar(slug, directory)
            out.append(item)
    return out


NEW_BAND = "new"
NEW_LOCAL = "new:local"
NEW_FOREIGN = "new:foreign"


def apply_lineup_choices(raw, event_name, choices, source="admin"):
    """Stage what the queue decided about the bands of a line-up that has
    just been published. Returns a list of "slug=decision" strings for the
    audit log.

    *choices*: {name slug: value} with value "new" (default), "new:local",
    "new:foreign", or the slug of a known band this name is another spelling
    of. Keys that aren't in the line-up any more (the admin edited the acts)
    are ignored. Whatever the admin doesn't decide, the line-up's own tags
    may: a new band billed "(CH)" is stored as local with source "tag".
    """
    directory = _directory()[0]
    applied = []
    for item in match_lineup(raw, event_name):
        slug, name = item["slug"], item["name"]
        if item["kind"] == "known":
            entry = item["match"]
            # A known band nobody has decided on yet: its tag may decide it.
            if entry["source"] is None and item["tag_origin"] != "unknown":
                set_origin(
                    entry["slug"],
                    item["tag_origin"],
                    "tag",
                    name=entry["name"],
                    place=item["tag_place"],
                )
                applied.append(f"{entry['slug']}={item['tag_origin']}(tag)")
            continue
        choice = (choices.get(slug) or NEW_BAND).strip()
        if choice in (NEW_LOCAL, NEW_FOREIGN):
            origin = choice.split(":", 1)[1]
            set_origin(slug, origin, source, name=name)
            applied.append(f"{slug}={origin}")
        elif choice != NEW_BAND:
            target = canonical_slug(slugify(choice))
            if target and target != slug and target in directory:
                set_alias(slug, target, source, name=name)
                applied.append(f"{slug}->{target}")
        elif item["tag_origin"] != "unknown":
            set_origin(
                slug, item["tag_origin"], "tag", name=name, place=item["tag_place"]
            )
            applied.append(f"{slug}={item['tag_origin']}(tag)")
    return applied


def choices_from_form(form):
    """{name slug: choice} from a band picker's fields: ``band__<slug>`` is
    the select, ``band_other__<slug>`` the free "same as…" field, which wins
    when filled. Used by the queue and the submit page.
    """
    choices = {
        key.removeprefix("band__"): value
        for key, value in form.items()
        if key.startswith("band__") and value
    }
    for key, value in form.items():
        if key.startswith("band_other__") and value.strip():
            choices[key.removeprefix("band_other__")] = value.strip()
    return choices


def lineup_preview(raw, event_name=None):
    """match_lineup() as plain JSON for the submit page's live picker."""

    def brief(entry):
        return {
            "slug": entry["slug"],
            "name": entry["name"],
            "shows": len(entry["event_ids"]),
            "origin": entry["origin"],
        }

    return [
        {
            "name": item["name"],
            "slug": item["slug"],
            "kind": item["kind"],
            "tag_origin": item["tag_origin"],
            "match": brief(item["match"]) if item["match"] else None,
            "suggestions": [brief(entry) for _slug, entry in item["suggestions"]],
        }
        for item in match_lineup(raw, event_name)
    ]


def known_band_names():
    """Every band name in the directory, for the "same as…" autocomplete."""
    return sorted(
        {entry["name"] for entry in act_directory().values()}, key=str.casefold
    )
