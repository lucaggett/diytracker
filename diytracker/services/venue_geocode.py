"""Coordinates for venues that have an address but no place on the map, from
the federal address register (swisstopo search, free and without a key).

Only an exact hit counts: same street, same house number and same postcode
(or same town, when the venue has no postcode). Anything else is left for a
person, since a wrong pin is worse than none. Used by `flask venues geocode`.
"""

import html
import re
from itertools import pairwise

import requests

from diytracker.services.venue import normalize_city, normalize_name

SEARCH_URL = "https://api3.geo.admin.ch/rest/services/api/SearchServer"

_NUMBER = r"\d{1,3}\s?[a-z]?"
_STREET_FIRST = re.compile(
    rf"^(?P<street>.*[^\d\s].*?)\s+(?P<number>{_NUMBER})$", re.IGNORECASE
)
_NUMBER_FIRST = re.compile(
    rf"^(?P<number>{_NUMBER})\s+(?P<street>.*[^\d\s].*)$", re.IGNORECASE
)
_LABEL = re.compile(r"^(?P<street>.*?)\s*<b>(?P<plz>\d{4}) (?P<city>.*)</b>$")
_ABBREVIATIONS = {
    "rte": "route",
    "av": "avenue",
    "ave": "avenue",
    "ch": "chemin",
    "pl": "place",
    "prom": "promenade",
    "bd": "boulevard",
}


def split_address(address):
    """(street, house number) of a free-text address, or None. Copes with
    "1, rue X", "Rue X, 1", a building name in front and the town behind.
    """
    parts = [" ".join(p.split()) for p in (address or "").split(",")]
    parts = [p for p in parts if p]
    joined = [f"{a} {b}" for a, b in pairwise(parts)]
    for text in parts + joined:
        match = _STREET_FIRST.match(text) or _NUMBER_FIRST.match(text)
        if match:
            return match["street"], match["number"].replace(" ", "").lower()
    return None


def _street_key(street):
    text = re.sub(r"[.\-'’]", " ", normalize_name(street))
    words = [_ABBREVIATIONS.get(word, word) for word in text.split()]
    key = "".join(words)
    return re.sub(r"strasse$|str$", "str", key)


def search(text):
    """The register's hits for *text*, as it returns them."""
    response = requests.get(
        SEARCH_URL,
        params={
            "type": "locations",
            "origins": "address",
            "sr": "4326",
            "limit": "20",
            "searchText": text,
        },
        headers={"User-Agent": "diytracker"},
        timeout=20,
    )
    response.raise_for_status()
    return [hit["attrs"] for hit in response.json().get("results", [])]


def locate(venue):
    """({"coords", "plz"}, None) for *venue*, or (None, why not)."""
    wanted = split_address(venue.address)
    if wanted is None:
        return None, "no street and house number"
    street, number = wanted
    plz = (venue.plz or "").strip()
    if not plz and (inside := re.search(r"\b[1-9]\d{3}\b", venue.address)):
        plz = inside[0]
    hits = {}
    for attrs in search(" ".join(f"{street} {number} {plz} {venue.city}".split())):
        label = _LABEL.match(html.unescape(attrs.get("label", "")))
        found = split_address(label["street"]) if label else None
        if (
            found
            # Bilingual towns: "Quai du Bas / Unterer Quai 30".
            and _street_key(street) in map(_street_key, found[0].split("/"))
            and found[1] == number
            and (
                label["plz"] == plz
                if plz
                else normalize_city(label["city"]) == normalize_city(venue.city)
            )
        ):
            hits[label[0]] = {
                "coords": f"{attrs['lat']:.5f},{attrs['lon']:.5f}",
                "plz": label["plz"],
            }
    if len(hits) != 1:
        return None, "several matches" if hits else "no exact match"
    return next(iter(hits.values())), None
