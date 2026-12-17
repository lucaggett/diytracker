"""What a venue page shows besides its own shows: the local bands that have
played there, and the other venues around.
"""

from diytracker.models import Event, Venue, db
from diytracker.services.acts import band_pages
from diytracker.services.cities import city_slug
from diytracker.services.events import upcoming_filter
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.utils import resolve_canton

NEARBY_LIMIT = 8


def venue_local_bands(event_ids):
    """[(slug, name)] of the bands with a page that played at *event_ids*,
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
    return [(slug, name) for _shows, _key, slug, name in sorted(bands)]


def nearby_venues(venue):
    """Other venues in the same city, or in the same canton when the city has
    no other: {"scope": "city" or "canton", "venues": [...]}. Venues with
    shows coming up first, then by shows listed; those without any are left out.
    """
    code = resolve_canton(venue.canton, venue.city)
    if not code:
        return {"scope": None, "venues": []}
    upcoming = db.func.count(db.case((upcoming_filter(), Event.id)))
    others = [
        other
        for other in db.session.query(Venue)
        .join(Event, Event.venue_id == Venue.id)
        .filter(Venue.id != venue.id, Venue.name != PLACEHOLDER_VENUE_NAME)
        .group_by(Venue.id)
        .order_by(upcoming.desc(), db.func.count(Event.id).desc(), Venue.name)
        if resolve_canton(other.canton, other.city) == code
    ]
    slug = city_slug(venue.city)
    same_city = [other for other in others if city_slug(other.city) == slug]
    if same_city:
        return {"scope": "city", "venues": same_city[:NEARBY_LIMIT]}
    return {"scope": "canton", "venues": others[:NEARBY_LIMIT]}
