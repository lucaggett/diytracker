"""Genre landing pages: group upcoming events by parent genre.

One pass over the upcoming events and their genres (loaded together). "Other"
is excluded on purpose: it is a catch-all, not a genre anyone
searches for, and would make a thin, incoherent page.

genre_directory() holds the genres with an upcoming event (footer, filters,
llms.txt); known_genre_directory() also keeps genres that had a show in the
last two years. Pages and the sitemap use the known one, so a genre going
quiet keeps its URL instead of flapping to 404.
"""

from datetime import datetime

from dateutil.relativedelta import relativedelta
from sqlalchemy import or_
from sqlalchemy.orm import contains_eager

from diytracker.models import Event, Venue
from diytracker.services.cache import cache
from diytracker.services.events import upcoming_filter
from diytracker.services.genre_catalog import OTHER, genre_slugs
from diytracker.services.seo import slugify
from diytracker.utils import CANTONS, resolve_canton

# How far back a genre's shows keep its page alive: the same two-year horizon
# the sitemap uses for past events.
KNOWN_HORIZON = relativedelta(years=2)


def _build_directory(event_filter):
    events = (
        Event.query.join(Venue, Event.venue_id == Venue.id)
        .options(contains_eager(Event.venue))
        .filter(event_filter)
        .all()
    )

    by_name = {}
    for event in events:
        venue_id = event.venue.id
        canton_slug = None
        code = resolve_canton(event.venue.canton, event.venue.city)
        canton_name = CANTONS.get(code)
        if canton_name:
            canton_slug = slugify(canton_name)
        for name in event.parent_genre_names:
            if name == OTHER:
                continue
            entry = by_name.setdefault(
                name,
                {
                    "name": name,
                    "event_count": 0,
                    "venue_ids": set(),
                    "canton_slugs": set(),
                },
            )
            entry["event_count"] += 1
            entry["venue_ids"].add(venue_id)
            if canton_slug:
                entry["canton_slugs"].add(canton_slug)

    return {
        slug: by_name[name] for slug, name in genre_slugs().items() if name in by_name
    }


@cache.memoize()
def genre_directory():
    """{slug: {"name", "event_count", "venue_ids", "canton_slugs"}} for every
    parent genre (except Other) with an upcoming event. Venues and cantons are
    resolved the same way as canton_directory(); venues whose canton resolves
    to nothing still count for the genre but add no canton link. Cached;
    bust_cache() on any event/venue write invalidates it.
    """
    return _build_directory(upcoming_filter())


@cache.memoize()
def known_genre_directory():
    """Every parent genre with a show in the last two years or coming up.

    Same shape as genre_directory(), but event_count counts upcoming shows
    only (0 for a quiet genre) while venue_ids and canton_slugs cover the
    whole window, so a genre page between shows still lists where it plays.
    """
    since = datetime.now() - KNOWN_HORIZON
    directory = _build_directory(or_(Event.date >= since, upcoming_filter()))
    upcoming = genre_directory()
    for slug, info in directory.items():
        info["event_count"] = upcoming[slug]["event_count"] if slug in upcoming else 0
    return directory


def top_genres(limit=6):
    """(slug, name) pairs for the footer, most upcoming events first."""
    directory = genre_directory()
    ranked = sorted(
        directory.items(), key=lambda item: (-item[1]["event_count"], item[0])
    )
    return [(slug, info["name"]) for slug, info in ranked[:limit]]
