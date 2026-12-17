"""The /venues/ directory, and what a venue page shows besides its own shows:
the genres it hosts, the local bands that have played there, and the other
venues around.
"""

from collections import Counter

from sqlalchemy.orm import joinedload, selectinload

from diytracker.models import Event, EventGenre, Venue, db
from diytracker.services.acts import band_pages
from diytracker.services.cache import cache
from diytracker.services.cities import city_slug
from diytracker.services.events import upcoming_filter
from diytracker.services.genres import known_genre_directory
from diytracker.services.seo import slugify
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.services.venue_profiles import GONE, is_gone
from diytracker.utils import CANTONS, resolve_canton

NEARBY_LIMIT = 8
# Genres named per venue, in the directory and on its page.
TOP_GENRES = 3


def venue_genres(events):
    """[(slug, name)] of the parent genres of *events* that have a page, most
    frequent first.
    """
    known = known_genre_directory()
    counts = Counter(name for event in events for name in event.parent_genre_names)
    return [
        (slugify(name), name)
        for name, _count in counts.most_common()
        if slugify(name) in known
    ]


@cache.memoize()
def venue_directory():
    """One entry per venue with a show, for /venues/, in display order: venues
    with shows coming up first (soonest first), then the rest by shows listed.

    Keys: id, name, city, canton (slug or None), upcoming, shows, next_date,
    genres (its TOP_GENRES most frequent, [(slug, name)]), genre_slugs (all of
    them, for the filter), type (a venue_profiles.VENUE_TYPES key or None), image, gone (closed or moved,
    and nothing coming up: those are listed last). Past shows that were cancelled or postponed don't
    count, as on the venue page. Cached; bust_cache() on any event or venue
    write invalidates it.
    """
    by_venue = {}
    for event in (
        Event.query.join(Event.venue)
        .options(
            joinedload(Event.venue).joinedload(Venue.profile),
            selectinload(Event.genre_links).joinedload(EventGenre.genre),
        )
        .filter(Venue.name != PLACEHOLDER_VENUE_NAME)
        .order_by(Event.date.asc())
    ):
        if event.is_past and event.status != "scheduled":
            continue
        by_venue.setdefault(event.venue, []).append(event)

    entries = []
    for venue, shows in by_venue.items():
        upcoming = [event for event in shows if not event.is_past]
        canton_name = CANTONS.get(resolve_canton(venue.canton, venue.city))
        genres = venue_genres(shows)
        profile = venue.profile
        entries.append(
            {
                "id": venue.id,
                "name": venue.name.strip(),
                "city": venue.city,
                "canton": slugify(canton_name) if canton_name else None,
                "upcoming": len(upcoming),
                "shows": len(shows),
                "next_date": upcoming[0].date if upcoming else None,
                "genres": genres[:TOP_GENRES],
                "genre_slugs": frozenset(slug for slug, _name in genres),
                "type": profile.venue_type if profile else None,
                "image": profile.image if profile else None,
                # A show announced at a "closed" venue means the status is
                # out of date, so the show wins.
                "gone": bool(profile and profile.status in GONE and not upcoming),
            }
        )

    def order(entry):
        if entry["next_date"]:
            return (0, entry["next_date"].timestamp(), entry["name"].casefold())
        return (2 if entry["gone"] else 1, -entry["shows"], entry["name"].casefold())

    return sorted(entries, key=order)


def venue_local_bands(event_ids):
    """[(slug, name, shows)] of the bands with a page that played at *event_ids*,
    most shows first.
    """
    played = set(event_ids)
    if not played:
        return []
    bands = []
    for slug, info in band_pages().items():
        shows = len(played.intersection(info["event_ids"]))
        if shows:
            bands.append((-shows, info["name"].casefold(), slug, info["name"]))
    return [(slug, name, -shows) for shows, _key, slug, name in sorted(bands)]


def nearby_venues(venue):
    """Other venues in the same city, or in the same canton when the city has
    no other: {"scope": "city" or "canton", "venues": [...]}. Venues with
    shows coming up first, then by shows listed; those without any, and closed
    or moved ones, are left out.
    """
    code = resolve_canton(venue.canton, venue.city)
    if not code:
        return {"scope": None, "venues": []}
    upcoming = db.func.count(db.case((upcoming_filter(), Event.id)))
    others = [
        other
        for other in db.session.query(Venue)
        .options(joinedload(Venue.profile))
        .join(Event, Event.venue_id == Venue.id)
        .filter(Venue.id != venue.id, Venue.name != PLACEHOLDER_VENUE_NAME)
        .group_by(Venue.id)
        .order_by(upcoming.desc(), db.func.count(Event.id).desc(), Venue.name)
        if resolve_canton(other.canton, other.city) == code and not is_gone(other)
    ]
    slug = city_slug(venue.city)
    same_city = [other for other in others if city_slug(other.city) == slug]
    if same_city:
        return {"scope": "city", "venues": same_city[:NEARBY_LIMIT]}
    return {"scope": "canton", "venues": others[:NEARBY_LIMIT]}
