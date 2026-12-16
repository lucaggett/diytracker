"""City landing pages: /winterthur/, /biel-bienne/, ...

They share the bare-slug URLs of the canton pages (blueprints/public.py tries
the canton first), and only cities that would earn their own page get one:

- at least MIN_VENUES venues: with a single venue, the city page would repeat
  that venue's page;
- at least MIN_SHOWS shows, past ones included, so a page does not come and go
  with the calendar;
- not named like a canton: /zuerich/ and /bern/ already answer searches for the
  city, and a second page would compete with them.
"""

from sqlalchemy import case

from diytracker.models import Event, Venue, db
from diytracker.services.cache import cache
from diytracker.services.events import upcoming_filter
from diytracker.services.seo import RESERVED_SLUGS, slugify
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.utils import (
    CANTONS,
    normalise_canton,
    official_city_name,
    resolve_canton,
    split_leading_plz,
)

MIN_VENUES = 2
MIN_SHOWS = 5

_CANTON_SLUGS = frozenset(slugify(name) for name in CANTONS.values())


def city_slug(city):
    """The slug a Venue.city value is grouped under ("8400 Winterthur" and
    "WINTERTHUR" → "winterthur"); whether it has a page is city_directory()'s
    call.
    """
    return slugify(official_city_name(split_leading_plz(city)[1]))


def _named_like_canton(city):
    """Any half of a bilingual name counts ("Fribourg/Freiburg"), and so does
    any spelling of the canton ("Zurich", "Genf").
    """
    return any(
        slugify(part) in _CANTON_SLUGS or normalise_canton(part) in CANTONS
        for part in city.split("/")
    )


@cache.memoize()
def city_directory():
    """{slug: {"name", "code", "venue_ids", "show_count", "event_count"}} for
    every city with a page. "code" is the canton's, "event_count" the upcoming
    shows. Cached; bust_cache() on any event/venue write invalidates it.
    """
    rows = (
        db.session.query(
            Venue.id,
            Venue.name,
            Venue.city,
            Venue.canton,
            db.func.count(Event.id),
            db.func.count(case((upcoming_filter(), Event.id))),
        )
        .outerjoin(Event, Event.venue_id == Venue.id)
        .group_by(Venue.id)
        .order_by(Venue.id)
        .all()
    )

    # Keyed by canton too: Buchs AG and Buchs SG are two towns.
    cities = {}
    for venue_id, venue_name, raw_city, canton, shows, upcoming in rows:
        name = official_city_name(split_leading_plz(raw_city)[1])
        slug = slugify(name)
        if not slug or slug in RESERVED_SLUGS or _named_like_canton(name):
            continue
        code = resolve_canton(canton, raw_city)
        entry = cities.setdefault(
            (slug, code),
            {
                "name": name,
                "code": code,
                "venue_ids": [],
                "show_count": 0,
                "event_count": 0,
                "_venues": 0,
                "_top": 0,
            },
        )
        entry["venue_ids"].append(venue_id)
        entry["show_count"] += shows
        entry["event_count"] += upcoming
        # "Unknown venue" holds shows without a known place; it is not one.
        entry["_venues"] += bool(shows) and venue_name != PLACEHOLDER_VENUE_NAME
        # The spelling with the most shows becomes the display name.
        if shows > entry["_top"]:
            entry["name"], entry["_top"] = name, shows

    directory = {}
    for (slug, _code), entry in cities.items():
        venues = entry.pop("_venues")
        del entry["_top"]
        if venues < MIN_VENUES or entry["show_count"] < MIN_SHOWS:
            continue
        # Two towns of one name that both qualify: the busier one has the URL.
        if entry["show_count"] > directory.get(slug, {}).get("show_count", 0):
            directory[slug] = entry
    return directory


def city_page_for(venue):
    """(slug, name) of the page of the venue's city, or None without one."""
    slug = city_slug(venue.city)
    info = city_directory().get(slug)
    # By venue, not by slug alone: the page may belong to the other Buchs.
    if info is None or venue.id not in info["venue_ids"]:
        return None
    return slug, info["name"]


def cities_in_canton(code):
    """[(slug, name)] of the canton's cities with a page, most shows first."""
    ranked = sorted(
        (item for item in city_directory().items() if item[1]["code"] == code),
        key=lambda item: (-item[1]["show_count"], item[0]),
    )
    return [(slug, info["name"]) for slug, info in ranked]
