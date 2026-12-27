"""Shared utilities for diytracker."""

import re

from markupsafe import Markup, escape

# ---------------------------------------------------------------------------
# Canton normalisation
# ---------------------------------------------------------------------------

_VALID_CODES = {
    "AG",
    "AI",
    "AR",
    "BE",
    "BL",
    "BS",
    "FR",
    "GE",
    "GL",
    "GR",
    "JU",
    "LU",
    "NE",
    "NW",
    "OW",
    "SG",
    "SH",
    "SO",
    "SZ",
    "TG",
    "TI",
    "UR",
    "VD",
    "VS",
    "ZG",
    "ZH",
}

# What Venue.canton may hold (models.Venue's CHECK constraint, ingest and venue
# creation all use this). Liechtenstein is on the calendar alongside the
# Swiss cantons; venues anywhere else are refused.
ALLOWED_VENUE_CANTONS = frozenset(_VALID_CODES | {"LI"})


def N_(s):  # noqa: N802 - Babel extraction marker, must keep this exact name
    """Babel extraction marker (in Babel's DEFAULT_KEYWORDS); identity at runtime."""
    return s


# Code → canonical display name, in the canton's locally dominant language
# (bilingual cantons use the majority language: BE→Bern, FR→Fribourg,
# VS→Valais, GR→Graubünden). Canonical names drive the /<canton-slug>/
# landing-page URLs via slugify(); display is localized through gettext.
CANTONS = {
    "AG": N_("Aargau"),
    "AI": N_("Appenzell Innerrhoden"),
    "AR": N_("Appenzell Ausserrhoden"),
    "BE": N_("Bern"),
    "BL": N_("Basel-Landschaft"),
    "BS": N_("Basel-Stadt"),
    "FR": N_("Fribourg"),
    "GE": N_("Genève"),
    "GL": N_("Glarus"),
    "GR": N_("Graubünden"),
    "JU": N_("Jura"),
    "LU": N_("Luzern"),
    "NE": N_("Neuchâtel"),
    "NW": N_("Nidwalden"),
    "OW": N_("Obwalden"),
    "SG": N_("St. Gallen"),
    "SH": N_("Schaffhausen"),
    "SO": N_("Solothurn"),
    "SZ": N_("Schwyz"),
    "TG": N_("Thurgau"),
    "TI": N_("Ticino"),
    "UR": N_("Uri"),
    "VD": N_("Vaud"),
    "VS": N_("Valais"),
    "ZG": N_("Zug"),
    "ZH": N_("Zürich"),
}

# Code → locale → the complete "in <canton>" phrase, preposition included.
# A single hardcoded preposition can't work: German contracts to "im" for the
# masculine cantons and takes "in der" for Waadt, French switches between "à"
# (city cantons), "en", "au" and "dans le(s)", and Italian between "a", "in"
# and "nel(i)". Consumed by services.i18n.canton_in(); the landing-page strings
# interpolate the whole phrase as %(in_canton)s.
CANTON_LOCATIVE = {
    "AG": {
        "de": "im Aargau",
        "fr": "en Argovie",
        "it": "in Argovia",
        "en": "in Aargau",
    },
    "AI": {
        "de": "in Appenzell Innerrhoden",
        "fr": "en Appenzell Rhodes-Intérieures",
        "it": "in Appenzello Interno",
        "en": "in Appenzell Innerrhoden",
    },
    "AR": {
        "de": "in Appenzell Ausserrhoden",
        "fr": "en Appenzell Rhodes-Extérieures",
        "it": "in Appenzello Esterno",
        "en": "in Appenzell Ausserrhoden",
    },
    "BE": {"de": "in Bern", "fr": "à Berne", "it": "a Berna", "en": "in Bern"},
    "BL": {
        "de": "in Basel-Landschaft",
        "fr": "à Bâle-Campagne",
        "it": "a Basilea Campagna",
        "en": "in Basel-Landschaft",
    },
    "BS": {
        "de": "in Basel-Stadt",
        "fr": "à Bâle-Ville",
        "it": "a Basilea Città",
        "en": "in Basel-Stadt",
    },
    "FR": {
        "de": "in Freiburg",
        "fr": "à Fribourg",
        "it": "a Friburgo",
        "en": "in Fribourg",
    },
    "GE": {"de": "in Genf", "fr": "à Genève", "it": "a Ginevra", "en": "in Genève"},
    "GL": {"de": "in Glarus", "fr": "à Glaris", "it": "a Glarona", "en": "in Glarus"},
    "GR": {
        "de": "in Graubünden",
        "fr": "dans les Grisons",
        "it": "nei Grigioni",
        "en": "in Graubünden",
    },
    "JU": {"de": "im Jura", "fr": "dans le Jura", "it": "nel Giura", "en": "in Jura"},
    "LU": {"de": "in Luzern", "fr": "à Lucerne", "it": "a Lucerna", "en": "in Luzern"},
    "NE": {
        "de": "in Neuenburg",
        "fr": "à Neuchâtel",
        "it": "a Neuchâtel",
        "en": "in Neuchâtel",
    },
    "NW": {
        "de": "in Nidwalden",
        "fr": "à Nidwald",
        "it": "a Nidvaldo",
        "en": "in Nidwalden",
    },
    "OW": {
        "de": "in Obwalden",
        "fr": "à Obwald",
        "it": "a Obvaldo",
        "en": "in Obwalden",
    },
    "SG": {
        "de": "in St. Gallen",
        "fr": "à Saint-Gall",
        "it": "a San Gallo",
        "en": "in St. Gallen",
    },
    "SH": {
        "de": "in Schaffhausen",
        "fr": "à Schaffhouse",
        "it": "a Sciaffusa",
        "en": "in Schaffhausen",
    },
    "SO": {
        "de": "in Solothurn",
        "fr": "à Soleure",
        "it": "a Soletta",
        "en": "in Solothurn",
    },
    "SZ": {"de": "in Schwyz", "fr": "à Schwytz", "it": "a Svitto", "en": "in Schwyz"},
    "TG": {
        "de": "im Thurgau",
        "fr": "en Thurgovie",
        "it": "in Turgovia",
        "en": "in Thurgau",
    },
    "TI": {"de": "im Tessin", "fr": "au Tessin", "it": "in Ticino", "en": "in Ticino"},
    "UR": {"de": "in Uri", "fr": "à Uri", "it": "a Uri", "en": "in Uri"},
    "VD": {
        "de": "in der Waadt",
        "fr": "dans le canton de Vaud",
        "it": "nel Canton Vaud",
        "en": "in Vaud",
    },
    "VS": {"de": "im Wallis", "fr": "en Valais", "it": "in Vallese", "en": "in Valais"},
    "ZG": {"de": "in Zug", "fr": "à Zoug", "it": "a Zugo", "en": "in Zug"},
    "ZH": {"de": "in Zürich", "fr": "à Zurich", "it": "a Zurigo", "en": "in Zürich"},
}

# Canonical CANTONS name → code, for callers that only carry the display name.
CANTON_CODE_BY_NAME = {name: code for code, name in CANTONS.items()}

# Maps lowercase full/alternative canton names → 2-letter code.
# Covers German, French, and Italian names plus common variants.
_CANTON_NAME_TO_CODE = {
    # German
    "aargau": "AG",
    "appenzell ausserrhoden": "AR",
    "appenzell a.rh.": "AR",
    "appenzell a.-rh.": "AR",
    "appenzell innerrhoden": "AI",
    "appenzell i.rh.": "AI",
    "appenzell i.-rh.": "AI",
    "basel-landschaft": "BL",
    "basel landschaft": "BL",
    "baselland": "BL",
    "basel-stadt": "BS",
    "basel stadt": "BS",
    "bern": "BE",
    "freiburg": "FR",
    "genf": "GE",
    "glarus": "GL",
    "graubünden": "GR",
    "graubunden": "GR",
    "grisons": "GR",
    "jura": "JU",
    "luzern": "LU",
    "nidwalden": "NW",
    "obwalden": "OW",
    "schaffhausen": "SH",
    "schwyz": "SZ",
    "solothurn": "SO",
    "st. gallen": "SG",
    "st gallen": "SG",
    "saint-gallen": "SG",
    "thurgau": "TG",
    "tessin": "TI",
    "uri": "UR",
    "waadt": "VD",
    "wallis": "VS",
    "zug": "ZG",
    "zürich": "ZH",
    "zurich": "ZH",
    # French
    "argovie": "AG",
    "appenzell rhodes-extérieures": "AR",
    "appenzell rhodes-intérieures": "AI",
    "bâle-campagne": "BL",
    "bale-campagne": "BL",
    "bâle-ville": "BS",
    "bale-ville": "BS",
    "berne": "BE",
    "fribourg": "FR",
    "genève": "GE",
    "geneve": "GE",
    "glaris": "GL",
    "lucerne": "LU",
    "neuchâtel": "NE",
    "neuchatel": "NE",
    "nidwald": "NW",
    "obwald": "OW",
    "saint-gall": "SG",
    "schaffhouse": "SH",
    "soleure": "SO",
    "thurgovie": "TG",
    "ticino": "TI",
    "vaud": "VD",
    "valais": "VS",
    "zoug": "ZG",
    # Italian
    "argovia": "AG",
    "appenzello esterno": "AR",
    "appenzello interno": "AI",
    "basilea campagna": "BL",
    "basilea città": "BS",
    "berna": "BE",
    "friburgo": "FR",
    "ginevra": "GE",
    "glarona": "GL",
    "grigioni": "GR",
    "giura": "JU",
    "lucerna": "LU",
    "nidvaldo": "NW",
    "obvaldo": "OW",
    "sciaffusa": "SH",
    "svitto": "SZ",
    "soletta": "SO",
    "san gallo": "SG",
    "turgovia": "TG",
    "valdo": "VD",
    "vallese": "VS",
    "zugo": "ZG",
}

# Maps lowercase city name → canton code for the most common Swiss cities.
# Used as a last-resort fallback when the region field is empty.
_CITY_TO_CANTON = {
    "aarau": "AG",
    "altdorf": "UR",
    "appenzell": "AI",
    "arbon": "TG",
    "arlesheim": "BL",
    "arth": "SZ",
    "arth-goldau": "SZ",
    "arth goldau": "SZ",
    "arth - goldau": "SZ",
    "baar": "ZG",
    "basel": "BS",
    "bellinzona": "TI",
    "bern": "BE",
    "berne": "BE",
    "bettlach": "SO",
    "biel": "BE",
    "bienne": "BE",
    "brig": "VS",
    "brugg": "AG",
    "buchs": "SG",
    "bulle": "FR",
    "burgdorf": "BE",
    "chur": "GR",
    "davos": "GR",
    "delémont": "JU",
    "delemont": "JU",
    "diessenhofen": "TG",
    "dietikon": "ZH",
    "dübendorf": "ZH",
    "dubendorf": "ZH",
    "emmen": "LU",
    "flawil": "SG",
    "frauenfeld": "TG",
    "freiburg": "FR",
    "fribourg": "FR",
    "frenkendorf": "BL",
    "genève": "GE",
    "geneve": "GE",
    "geneva": "GE",
    "genf": "GE",
    "glarus": "GL",
    "gossau": "SG",
    "grenchen": "SO",
    "herisau": "AR",
    "horgen": "ZH",
    "horw": "LU",
    "illnau": "ZH",
    "illnau-effretikon": "ZH",
    "ittigen": "BE",
    "kloten": "ZH",
    "kreuzlingen": "TG",
    "köniz": "BE",
    "koniz": "BE",
    "kriens": "LU",
    "küsnacht": "ZH",
    "küssnacht": "SZ",
    "kussnacht": "SZ",
    "la chaux-de-fonds": "NE",
    "langenthal": "BE",
    "lancy": "GE",
    "lausanne": "VD",
    "lenzburg": "AG",
    "liestal": "BL",
    "locarno": "TI",
    "lugano": "TI",
    "luzern": "LU",
    "lucerne": "LU",
    "männedorf": "ZH",
    "mannedorf": "ZH",
    "martigny": "VS",
    "meyrin": "GE",
    "monthey": "VS",
    "morges": "VD",
    "morat": "FR",
    "münchenbuchsee": "BE",
    "münsingen": "BE",
    "murten": "FR",
    "naters": "VS",
    "neftenbach": "ZH",
    "neuchâtel": "NE",
    "neuchatel": "NE",
    "niederurnen": "GL",
    "nyon": "VD",
    "oberwil": "BL",
    "oftringen": "AG",
    "olten": "SO",
    "onex": "GE",
    "opfikon": "ZH",
    "pfäffikon": "SZ",
    "pfaffikon": "SZ",
    "pratteln": "BL",
    "rapperswil": "SG",
    "rapperswil-jona": "SG",
    "regensdorf": "ZH",
    "reinach": "BL",
    "rheinfelden": "AG",
    "riehen": "BS",
    "romanshorn": "TG",
    "rorschach": "SG",
    "rüti": "ZH",
    "ruti": "ZH",
    "sarnen": "OW",
    "schaffhausen": "SH",
    "schlieren": "ZH",
    "schwyz": "SZ",
    "sierre": "VS",
    "sion": "VS",
    "sitten": "VS",
    "solothurn": "SO",
    "spiez": "BE",
    "spreitenbach": "AG",
    "stans": "NW",
    "st. gallen": "SG",
    "st gallen": "SG",
    "st.gallen": "SG",
    "thun": "BE",
    "thalwil": "ZH",
    "uster": "ZH",
    "visp": "VS",
    "volketswil": "ZH",
    "volketswill": "ZH",
    "wädenswil": "ZH",
    "wadenswil": "ZH",
    "weinfelden": "TG",
    "wettingen": "AG",
    "wil": "SG",
    "winterthur": "ZH",
    "wollerau": "SZ",
    "wünnewil": "FR",
    "yverdon-les-bains": "VD",
    "yverdon": "VD",
    "zollikon": "ZH",
    "zug": "ZG",
    "zürich": "ZH",
    "zurich": "ZH",
    "zwingen": "BL",
}


def normalise_canton(value: str) -> str:
    """Normalise a canton value to its 2-letter ISO 3166-2:CH code.

    Accepts:
    - already-correct 2-letter codes (any case)  → uppercased
    - full canton names in German, French, or Italian → code
    - leading/trailing whitespace                 → stripped first

    Returns the original value unchanged if no match is found.
    """
    if not value:
        return value
    stripped = value.strip()
    upper = stripped.upper()
    if upper in _VALID_CODES:
        return upper
    lower = stripped.lower()
    return _CANTON_NAME_TO_CODE.get(lower, stripped)


_LEADING_PLZ = re.compile(r"^(\d{4})\s+(.*)$")


def split_leading_plz(value: str) -> tuple:
    """Split a leading Swiss postal code off a city string.

    ``"8005 Zürich"`` → ``("8005", "Zürich")``; no leading PLZ →
    ``("", value)``. Shared by canton inference, venue dedup and the
    scrapers so the PLZ convention lives in one place.
    """
    match = _LEADING_PLZ.match((value or "").strip())
    if match:
        return match.group(1), match.group(2)
    return "", (value or "").strip()


def infer_canton_from_city(city: str) -> str:
    """Attempt to infer a canton code from a city name.

    The city string may be prefixed with a Swiss postal code
    (e.g. ``"8005 Zürich"``); this is stripped before lookup.

    Returns an empty string if no match can be found.
    """
    if not city:
        return ""
    _plz, city_clean = split_leading_plz(city)
    key = city_clean.lower()
    if key in _CITY_TO_CANTON:
        return _CITY_TO_CANTON[key]
    # Official bilingual names ("Biel/Bienne"): either half will do.
    for part in key.split("/"):
        if part.strip() in _CITY_TO_CANTON:
            return _CITY_TO_CANTON[part.strip()]
    return ""


def resolve_canton(region: str, city: str) -> str:
    """Return the best-effort 2-letter canton code.

    First tries to normalise the *region* field directly.  If that
    produces nothing useful (empty or unchanged non-code value), falls
    back to inferring from the *city* name.
    """
    candidate = normalise_canton(region or "")
    if candidate and candidate.upper() in _VALID_CODES:
        return candidate
    return infer_canton_from_city(city or "") or candidate


# ---------------------------------------------------------------------------
# Ticket URL cleanup
# ---------------------------------------------------------------------------

# Generic "buy tickets" landing pages per source. Matched after stripping
# query/fragment/trailing slash and lowercasing.
_GENERIC_TICKET_URLS = {
    "metalgigs": {"https://metalgigs.ch/tickets/kaufen"},
}


def is_safe_link(url):
    """True if *url* is an absolute http(s) URL, i.e. safe to put in an href.

    Anything else — most importantly `javascript:` and `data:` — would
    execute in the visitor's browser when the link is clicked, so links are
    rendered only when this passes. Leading whitespace and mixed case are
    stripped first because browsers ignore both when resolving a scheme.
    """
    if not url:
        return False
    return url.strip().lower().startswith(("http://", "https://"))


# Longest a festival may run. The calendar lists an event under each of its
# days, so a mistyped end year (2206) would render hundreds of MB of HTML.
MAX_EVENT_DAYS = 60


_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def linkify(text):
    """Escape *text* and wrap plain http(s) URLs in anchors.

    The whole text is escaped first, then only substrings that pass
    is_safe_link() become links — the href is never built from anything
    that fails that check, so a `javascript:` string stays inert text.
    Returns Markup for direct template use.
    """
    if not text:
        return Markup("")
    result = []
    pos = 0
    for match in _URL_RE.finditer(text):
        result.append(escape(text[pos : match.start()]))
        url = match.group(0).rstrip(".,;:)")
        rest = match.group(0)[len(url) :]
        if is_safe_link(url):
            result.append(
                Markup(
                    '<a href="{0}" rel="nofollow noopener" target="_blank">{0}</a>'
                ).format(url)
            )
        else:
            result.append(escape(url))
        result.append(escape(rest))
        pos = match.end()
    result.append(escape(text[pos:]))
    return Markup("").join(result)


def clean_ticket_url(url, source):
    """Return None when *url* is unusable as a ticket link for *source*.

    Returns None for empty input, a non-http(s) URL (see is_safe_link) or a
    matched generic landing page; otherwise returns the stripped original.
    """
    if not url:
        return None
    trimmed = url.strip()
    if not trimmed:
        return None
    if not is_safe_link(trimmed):
        return None
    normalised = trimmed.split("?", 1)[0].split("#", 1)[0].rstrip("/").lower()
    generics = _GENERIC_TICKET_URLS.get((source or "").lower(), set())
    if normalised in generics:
        return None
    return trimmed


# --- Ticket price display ---------------------------------------------------

# Placeholder prices that mean "nobody knows": shown as nothing at all.
_UNKNOWN_PRICES = frozenset(
    {
        "",
        "-",
        "unknown",
        "unkown",
        "unbekannt",
        "tba",
        "t.b.a.",
        "tbd",
        "no info",
        "no data",
        "not found",
    }
)
# A bare amount, optionally with "CHF", a leading "~" and a Swiss ".-"/".–"/
# ".--" tail, followed by an optional free-text note: "20", "20.00",
# "46,60.-", "CHF 25", "~ 15.- CA$H ONLY", "20.- (CA$H)".
_PLAIN_PRICE = re.compile(
    r"^(?P<approx>~\s*)?(?:CHF\s*)?"
    r"(?P<int>\d{1,4})(?:[.,](?P<dec>\d{1,2}))?"
    r"(?:\s*\.?[-–—]{1,2})?(?:\s*CHF)?"
    r"(?P<note>\s+\S.*)?$",
    re.IGNORECASE,
)


def format_price(raw):
    """Display form of the free-text ticket_price column, or None to show
    nothing.

    Only plain amounts are rewritten, in the Swiss style: "20.-"/"20.00" →
    "CHF 20.–", "46,60.-" → "CHF 46.60", keeping a trailing note
    ("CHF 20.– (CA$H)"). Placeholders ("?", "unknown", "tba", …) and
    sub-franc amounts (broken scrapes like "0.35") give None. Everything else
    ("Kollekte <3", "Prix libre (8)", "VVK 15.- AK 20.-") is the organiser's
    own wording and passes through unchanged.
    """
    text = " ".join((raw or "").split())
    if not text:
        return None
    folded = text.casefold()
    if folded in _UNKNOWN_PRICES or set(text) <= set("?？ "):
        return None
    match = _PLAIN_PRICE.match(text)
    if not match or text == "0":
        return text  # a bare "0" stays as written: free or unknown, who knows
    whole = int(match["int"])
    cents = int((match["dec"] or "0").ljust(2, "0"))
    if whole == 0:
        return None
    amount = f"{whole}.{cents:02d}" if cents else f"{whole}.–"
    approx = "~ " if match["approx"] else ""
    note = match["note"] or ""
    return f"{approx}CHF {amount}{note}"


# --- Save-time text clean-up ------------------------------------------------


def squash_ws(value):
    """*value* trimmed, with every whitespace run collapsed to one space
    ("Alte Post " → "Alte Post", "Quai du Bas 30,  Bienne" → "Quai du Bas
    30, Bienne"). None stays None.
    """
    if value is None:
        return None
    return " ".join(str(value).split())


# Click-tracking parameters that ride along on copied links. Dropped on save;
# everything else in the query string is kept in its order.
_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "_ga",
        "_gl",
        "ref_src",
    }
)


def strip_tracking_params(url):
    """*url* without utm_* and click-id parameters (fbclid, gclid, mc_eid, …).
    The parameters that stay are kept byte for byte, in order (no
    re-encoding). Anything that isn't an http(s) URL comes back unchanged.
    """
    from urllib.parse import urlsplit, urlunsplit

    if not url or "?" not in url:
        return url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return url
    pairs = parts.query.split("&")
    kept = []
    for pair in pairs:
        key = pair.split("=", 1)[0].lower()
        if not pair or key in _TRACKING_PARAMS or key.startswith("utm_"):
            continue
        kept.append(pair)
    if len(kept) == len(pairs):
        return url
    return urlunsplit(parts._replace(query="&".join(kept)))


# Bilingual towns: whatever language a source used, the venue is stored under
# the official bilingual name so the German, French and Italian pages agree.
_BILINGUAL_TOWNS = (
    # (official name, every spelling seen for it)
    ("Biel/Bienne", ("biel", "bienne")),
    ("Fribourg/Freiburg", ("fribourg", "freiburg", "freiburg im üechtland")),
    ("Murten/Morat", ("murten", "morat")),
    ("Sierre/Siders", ("sierre", "siders")),
)
_OFFICIAL_CITY_NAMES = {}
for _official, _names in _BILINGUAL_TOWNS:
    for _a in _names:
        _OFFICIAL_CITY_NAMES[_a] = _official
        for _b in _names:
            if _a != _b:
                # Both orders: "Biel/Bienne" and "Bienne-Biel" are seen.
                _OFFICIAL_CITY_NAMES[f"{_a}/{_b}"] = _official
_CITY_SEPARATOR = re.compile(r"\s*[/-]\s*")

# City → locale → name, for the cities whose name differs between languages.
# A missing locale means the stored name is right there. Consumed by
# services.i18n.city_label() and city_in().
CITY_LOCAL_NAMES = {
    "Basel": {"fr": "Bâle", "it": "Basilea"},
    "Biel/Bienne": {"de": "Biel", "fr": "Bienne", "it": "Bienne"},
    "Chur": {"fr": "Coire", "it": "Coira"},
    "Lausanne": {"it": "Losanna"},
    "Murten/Morat": {"de": "Murten", "fr": "Morat", "it": "Morat"},
    "Sierre/Siders": {"de": "Siders", "fr": "Sierre", "it": "Sierre"},
    "Thun": {"fr": "Thoune"},
    "Winterthur": {"fr": "Winterthour"},
}


def official_city_name(city):
    """The official name for a bilingual town ("Bienne", "Biel / Bienne",
    "Bienne-Biel" → "Biel/Bienne"), else *city* with its whitespace squashed.
    """
    city = squash_ws(city)
    if not city:
        return city
    key = _CITY_SEPARATOR.sub("/", city.casefold())
    return _OFFICIAL_CITY_NAMES.get(key, city)
