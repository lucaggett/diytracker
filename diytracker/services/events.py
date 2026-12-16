"""Event writes shared by the submit, queue-approve and admin-edit routes,
plus the one definition of what "upcoming" means.

Writes only stage (see services/transaction.py): the routes commit.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, time

from sqlalchemy import or_

from diytracker.models import Event, ScrapedEvent, Venue, db
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.redirects import record_redirect
from diytracker.services.tags import resolve_tags, set_event_tags
from diytracker.services.transaction import after_commit
from diytracker.services.venue import (
    VenueOutsideSwitzerlandError,
    get_or_create_venue,
    resolve_existing_venue,
)
from diytracker.utils import squash_ws, strip_tracking_params

# A title segment separator: a dash, pipe, bullet or slash with spaces around
# it ("Kiff - Aarau" splits, "Rez-Usine" does not), or "@".
_TITLE_SEPARATOR = re.compile(r"\s+[-–—|·/@]\s+|\s+@")


def _title_key(text):
    return " ".join(text.casefold().split()).strip(" ,.()")


def _date_spellings(date):
    """Ways a scraped title writes *date*: 18.12.2026, 18.12.26, 18.12.,
    18.12, 2026-12-18 (day and month with or without a leading zero).
    """
    if date is None:
        return set()
    d, m, y = date.day, date.month, date.year
    out = {date.strftime("%Y-%m-%d")}
    for dd in {f"{d}", f"{d:02d}"}:
        for mm in {f"{m}", f"{m:02d}"}:
            out |= {
                f"{dd}.{mm}.{y}",
                f"{dd}.{mm}.{y % 100:02d}",
                f"{dd}.{mm}.",
                f"{dd}.{mm}",
            }
    return out


def strip_title_suffix(name, venue_name, city, date):
    """*name* without a trailing "– Venue, City – dd.mm.yyyy" that only
    repeats the event's own venue and date ("Mental Cruelty – Kiff, Aarau –
    18.12.2026" → "Mental Cruelty"). Segments are dropped from the end while
    they match this event; a segment naming another venue or date stops it,
    and the name never ends up empty.
    """
    name = squash_ws(name) or ""
    venue_key = _title_key(venue_name or "")
    city_key = _title_key(city or "")
    targets = set(_date_spellings(date))
    if venue_key:
        targets |= {
            venue_key,
            f"{venue_key}, {city_key}",
            f"{venue_key} {city_key}",
            f"{venue_key} ({city_key})",
        }
    while True:
        pieces = _TITLE_SEPARATOR.split(name)
        if len(pieces) < 2:
            return name
        tail = _title_key(pieces[-1])
        if tail not in targets:
            return name
        # Cut at the last separator only, keeping earlier ones as written.
        cut = list(_TITLE_SEPARATOR.finditer(name))[-1].start()
        head = name[:cut].rstrip(" ,")
        if not head:
            return name
        name = head


def upcoming_filter(now=None):
    """SQLAlchemy filter for "this event has not finished yet".

    A festival that started yesterday but runs through the weekend is still
    upcoming, so the end date decides when there is one — checking only
    `Event.date` drops a multi-day event from a listing on its second
    morning while the calendar still shows it. Both columns hold local Swiss
    wall-clock time (see models.utcnow), hence datetime.now().

    Whole days: Event.date is stored at midnight (the hour is in
    Event.doors), so comparing it to the current time would drop a show on
    the morning of its own day. Event.is_past is the same rule for a loaded
    event.
    """
    today = (now or datetime.now()).date()
    return or_(Event.date >= datetime.combine(today, time.min), Event.end_date >= today)


def detach_scrape_approvals(event_id):
    """Null out scrape-queue approval links before deleting an event — the
    FK on scraped_event.approved_event_id would reject the delete otherwise.
    Does not commit.
    """
    return ScrapedEvent.query.filter_by(approved_event_id=event_id).update(
        {"approved_event_id": None}
    )


# Event.status values, matching EventForm's choices.
EVENT_STATUSES = ("scheduled", "cancelled", "postponed")


def normalise_event_status(raw):
    """Map a scraped schema.org eventStatus onto Event.status.

    Sources write whatever their JSON-LD said — "https://schema.org/
    EventCancelled", "EventCancelled" or a bare "cancelled". Event.status
    drives the visible badge and the schema.org output, and the queue
    approval used to drop the staged value entirely, so a show a venue had
    already called off was published as if it were still happening.

    Only the two unambiguous states are mapped. EventRescheduled and the rest
    fall through to "scheduled": the staged row already carries the new date,
    and a wrong badge is worse than none.
    """
    state = (raw or "").strip().rsplit("/", 1)[-1].lower().removeprefix("event")
    if state in ("cancelled", "canceled"):
        return "cancelled"
    if state == "postponed":
        return "postponed"
    return "scheduled"


def resolve_venue_from_form(form, require_new_venue_details=False):
    """Resolve the venue selection shared by the submit and admin-edit forms.

    `venue_id` is either a numeric id of an existing venue or "new"/empty for
    the inline venue fields. Returns (venue, created, error) where error is
    None on success, "not_found" for a bad id, "missing_details" when
    `require_new_venue_details` is set and name/city/plz are incomplete, or
    "outside_switzerland" when a new venue has no Swiss canton (or LI) and
    none can be worked out from its city.
    Does not commit (get_or_create_venue only flushes).
    """
    venue_id = form.venue_id.data
    if venue_id and venue_id != "new":
        venue = db.session.get(Venue, int(venue_id)) if venue_id.isdigit() else None
        if not venue:
            return None, False, "not_found"
        return venue, False, None
    if require_new_venue_details and not (
        form.venue_name.data and form.venue_city.data and form.venue_plz.data
    ):
        return None, False, "missing_details"
    # Reuse the venue this obviously is before falling back to the exact
    # (name, city, plz) lookup, which treats a blank PLZ or a different casing
    # as a different place. Only a certain match short-circuits here; the
    # queue is the one path that stops and asks about the doubtful ones.
    existing, _candidates = resolve_existing_venue(
        form.venue_name.data,
        form.venue_city.data,
        form.venue_plz.data,
        form.venue_address.data,
    )
    if existing:
        return existing, False, None
    try:
        venue, created = get_or_create_venue(
            name=form.venue_name.data,
            address=form.venue_address.data,
            city=form.venue_city.data,
            canton=form.venue_canton.data,
            plz=form.venue_plz.data,
            coords=form.venue_coords.data,
        )
    except VenueOutsideSwitzerlandError:
        return None, False, "outside_switzerland"
    return venue, created, None


@dataclass
class EventData:
    """What an event is, apart from its venue: the fields the submit form,
    the admin edit and queue approval all set. *genres* are Genre rows, from
    genre_catalog.resolve_genres(); *tags* are Tag rows, from
    tags.resolve_tags(), or None to leave an event's tags as they are (queue
    approval has none to give).
    """

    name: str
    date: datetime
    doors: object  # datetime.time
    genres: list = field(default_factory=list)
    tags: list | None = None
    acts: str = ""
    ticket_price: str = ""
    ticket_link: str = ""
    end_date: object = None  # datetime.date
    is_festival: bool = False
    status: str = "scheduled"
    label_id: int | None = None
    description: str | None = None
    source_url: str | None = None
    # A saved upload's path; None keeps the current flyer on update.
    flyer: str | None = None


def event_data_from_form(form, actor, *, flyer=None, with_status=False):
    """The one mapping from EventForm to EventData.

    *flyer* is the already saved upload (saving is the route's job, once its
    checks have passed). The status is only taken when *with_status*: the
    public submit form doesn't show the field, so a posted value there is
    ignored and the event starts "scheduled".
    """
    # Lazy import: genre_catalog imports upcoming_filter from this module.
    from diytracker.services.genre_catalog import resolve_genres, split_off_tags

    genre_names, tag_names = split_off_tags(form.genre.data or [])
    return EventData(
        name=form.name.data,
        date=form.date.data,
        end_date=form.end_date.data,
        is_festival=form.is_festival.data,
        doors=form.doors.data,
        genres=resolve_genres(genre_names, actor),
        tags=resolve_tags([*(form.tags.data or []), *tag_names], actor),
        acts=form.acts.data,
        ticket_price=form.ticket_price.data,
        ticket_link=form.ticket_link.data,
        status=form.status.data if with_status else "scheduled",
        label_id=int(form.label_id.data) if form.label_id.data else None,
        flyer=flyer,
    )


def _apply(event, data, venue):
    # Lazy import: genre_catalog imports upcoming_filter from this module.
    from diytracker.services.genre_catalog import set_event_genres

    event.name = strip_title_suffix(data.name, venue.name, venue.city, data.date)
    event.date = data.date
    event.end_date = data.end_date
    event.is_festival = data.is_festival
    event.doors = data.doors
    event.acts = data.acts
    event.ticket_price = data.ticket_price
    event.ticket_link = strip_tracking_params(squash_ws(data.ticket_link))
    event.status = data.status
    event.label_id = data.label_id
    event.venue_id = venue.id
    if data.description is not None:
        event.description = data.description
    if data.source_url is not None:
        event.source_url = strip_tracking_params(squash_ws(data.source_url))
    if data.flyer:
        event.flyer = data.flyer
    set_event_genres(event, data.genres)
    if data.tags is not None:
        set_event_tags(event, data.tags)


def create_event(data, *, venue, submitter):
    """Stage a new event from *data* at *venue*. Duplicate detection is the
    caller's job, before this is called: see
    services.ingest_dedup.find_calendar_duplicates.
    """
    event = Event(submitter_id=submitter.id if submitter else None)
    _apply(event, data, venue)
    db.session.add(event)
    after_commit(bust_cache)
    return event


def update_event(event, data, *, venue, actor):
    """Stage an edit of *event* and its audit entry. Returns the label id it
    had before, so the caller can tell the label's promoter after the commit.
    """
    old_label_id = event.label_id
    _apply(event, data, venue)
    label_note = (
        f" label {old_label_id}->{event.label_id}"
        if event.label_id != old_label_id
        else ""
    )
    record(
        "event.edit",
        "event",
        event.id,
        actor=actor,
        detail=f"name={event.name!r} date={event.date}{label_note}",
    )
    after_commit(bust_cache)
    return old_label_id


def delete_event(event, actor, replaced_by=None):
    """Stage deleting *event*, with its audit entry.

    replaced_by: the ID of the event this one duplicated. Its URL then 301s
    there instead of 404ing, so links and ranking carry over.
    """
    detach_scrape_approvals(event.id)
    record(
        "event.delete",
        "event",
        event.id,
        actor=actor,
        detail=(
            f"name={event.name!r} date={event.date} "
            f"venue={event.venue.name if event.venue else None!r}"
            + (f" replaced_by={replaced_by}" if replaced_by else "")
        ),
    )
    if replaced_by:
        record_redirect("event", event.id, replaced_by)
    db.session.delete(event)
    after_commit(bust_cache)
