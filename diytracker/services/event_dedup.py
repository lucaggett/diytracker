"""Calendar event deduplication: pairing same-day near-duplicates and
merging them (/admin/dedup/events).

Back from the diytracker-admin TUI, where it lived while only the TUI used
it, so admins without server access can merge duplicates too.
"""

from sqlalchemy.orm import joinedload

from diytracker.models import Event, EventDailyViews, ScrapedEvent, db
from diytracker.services.audit import record
from diytracker.services.events import delete_event, upcoming_filter
from diytracker.services.venue import normalize_name

# The same show is sometimes entered twice (e.g. once scraped, once submitted
# by a promoter under a slightly different title). Sharing this many distinct
# name words on the same date is treated as a candidate worth a human look —
# always confirmed by hand, since name overlap alone doesn't prove duplication.
MIN_SHARED_WORDS = 3

# genre_links is the event's genre list (event_genre rows): it counts as
# filled when the event has at least one genre.
_FILLED_FIELDS = (
    "ticket_link",
    "genre_links",
    "acts",
    "description",
    "source_url",
    "flyer",
)


def _name_words(name):
    return set(normalize_name(name).split())


def find_event_dedup_candidates(events):
    """Pair up events on the same date whose names share at least
    MIN_SHARED_WORDS words. Returns (event_a, event_b, shared_words) tuples,
    sorted by date then id.
    """
    by_date = {}
    for event in events:
        by_date.setdefault(event.date.date(), []).append(event)

    pairs = []
    for _day, unsorted in sorted(by_date.items()):
        day_events = sorted(unsorted, key=lambda e: e.id)
        for i, event_a in enumerate(day_events):
            words_a = _name_words(event_a.name)
            for event_b in day_events[i + 1 :]:
                shared = words_a & _name_words(event_b.name)
                if len(shared) >= MIN_SHARED_WORDS:
                    pairs.append((event_a, event_b, shared))
    return pairs


def scan(include_past=False):
    """(n_scanned, [(event_a, event_b, sorted shared words)])."""
    query = Event.query.options(joinedload(Event.venue))
    if not include_past:
        query = query.filter(upcoming_filter())
    events = query.all()
    pairs = find_event_dedup_candidates(events)
    return len(events), [(a, b, sorted(shared)) for a, b, shared in pairs]


def _filled(value):
    return bool((value or "").strip()) if isinstance(value, str) else bool(value)


def completeness_score(event):
    """How many optional fields are filled — used to pick the survivor."""
    return sum(_filled(getattr(event, field)) for field in _FILLED_FIELDS)


def select_survivor(group):
    """Pick the event to keep: most filled fields, then oldest (lowest id)."""
    ranked = sorted(group, key=lambda e: (-completeness_score(e), e.id))
    return ranked[0], ranked[1:]


def merge_preview(losers):
    """What merge_events would do, for the confirm page."""
    loser_ids = [loser.id for loser in losers]
    return {
        "scraped_events_repointed": ScrapedEvent.query.filter(
            ScrapedEvent.approved_event_id.in_(loser_ids)
        ).count(),
        "view_rows_dropped": EventDailyViews.query.filter(
            EventDailyViews.event_id.in_(loser_ids)
        ).count(),
        "events_deleted": len(losers),
    }


def merge_events(survivor, losers, actor):
    """Fold *losers* into *survivor*: repoint scrape-queue approval links,
    drop the losers' per-day view rows (their counts can't be folded into the
    survivor's without double-counting shared days), then delete the losers.
    Each loser's URL 301s to the survivor afterwards. Stages; the caller
    commits. Returns a stats dict.
    """
    loser_ids = [loser.id for loser in losers]
    record(
        "event.merge",
        "event",
        survivor.id,
        actor=actor,
        detail="; ".join(
            f"#{loser.id} name={loser.name!r} date={loser.date} "
            f"venue={loser.venue.name if loser.venue else None!r} "
            f"acts={loser.acts!r} ticket_link={loser.ticket_link!r} "
            f"source_url={loser.source_url!r}"
            for loser in losers
        ),
    )
    stats = {
        "scraped_events_repointed": ScrapedEvent.query.filter(
            ScrapedEvent.approved_event_id.in_(loser_ids)
        ).update({"approved_event_id": survivor.id}, synchronize_session=False),
        "view_rows_dropped": EventDailyViews.query.filter(
            EventDailyViews.event_id.in_(loser_ids)
        ).delete(synchronize_session=False),
        "events_deleted": len(losers),
    }
    for loser in losers:
        delete_event(loser, actor, replaced_by=survivor.id)
    db.session.flush()
    return stats
