"""One-off clean-up of rows saved before the save-time normalisation existed.

New writes already go through squash_ws / official_city_name (venue.py) and
strip_title_suffix / strip_tracking_params (events._apply). This applies the
same rules to what is already stored; `flask cleanup data` drives it.
"""

from dataclasses import dataclass, field

from diytracker.models import Event, Venue, db
from diytracker.services.audit import record
from diytracker.services.events import strip_title_suffix
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.utils import official_city_name, squash_ws, strip_tracking_params


@dataclass
class CleanupReport:
    # (kind, id, field, old, new) for every value that changes.
    changes: list = field(default_factory=list)
    # (venue id, would-be (name, city, plz), id of the venue already there):
    # left alone, for a merge in /admin/dedup/venues.
    collisions: list = field(default_factory=list)
    # (venue id, name) of venues without a postcode, for fixing by hand.
    missing_plz: list = field(default_factory=list)


def _set(report, row, kind, attr, new):
    old = getattr(row, attr)
    if new != old:
        report.changes.append((kind, row.id, attr, old, new))
        setattr(row, attr, new)


def _fields(report, since):
    return ", ".join(change[2] for change in report.changes[since:])


def clean_existing_rows(actor="cli"):
    """Stage the clean-up and return a CleanupReport. Does not commit: the
    caller commits, or rolls back for a dry run.
    """
    report = CleanupReport()

    venues = Venue.query.order_by(Venue.id).all()
    taken = {(v.name, v.city, v.plz): v.id for v in venues}
    for venue in venues:
        key = (
            squash_ws(venue.name),
            official_city_name(venue.city),
            squash_ws(venue.plz),
        )
        owner = taken.get(key)
        if owner is not None and owner != venue.id:
            report.collisions.append((venue.id, key, owner))
            continue
        before = len(report.changes)
        _set(report, venue, "venue", "name", key[0])
        _set(report, venue, "venue", "city", key[1])
        _set(report, venue, "venue", "plz", key[2])
        _set(report, venue, "venue", "address", squash_ws(venue.address) or None)
        if len(report.changes) != before:
            taken[key] = venue.id
            record("venue.cleanup", "venue", venue.id, actor, _fields(report, before))
        if not venue.plz and venue.name != PLACEHOLDER_VENUE_NAME:
            report.missing_plz.append((venue.id, venue.name))

    for event in Event.query.order_by(Event.id).all():
        before = len(report.changes)
        venue = event.venue
        _set(
            report,
            event,
            "event",
            "name",
            strip_title_suffix(event.name, venue.name, venue.city, event.date),
        )
        if event.ticket_link:
            _set(
                report,
                event,
                "event",
                "ticket_link",
                strip_tracking_params(squash_ws(event.ticket_link)),
            )
        if event.source_url:
            _set(
                report,
                event,
                "event",
                "source_url",
                strip_tracking_params(squash_ws(event.source_url)),
            )
        if len(report.changes) != before:
            record("event.cleanup", "event", event.id, actor, _fields(report, before))

    db.session.flush()
    return report
