"""Approving and rejecting staged (scraped or pushed) events.

The web queue (blueprints/submissions.py) only turns the request into
``ApprovalValues`` and the outcome into a page. Everything that decides what
gets published lives here:

- ``ApprovalValues.from_staged``: the staged row plus the admin's overrides,
  with the fallback rules (title, the doors/start-time order, the festival
  span, the ticket-link check).
- ``approve``: the venue and duplicate gates, then the event. Returns
  ``Approved`` or ``NeedsConfirmation``; in the second case nothing has been
  staged, and the route asks the admin and posts the same values again with
  their answer.
- ``reject`` / ``reject_many``.

Like every service here these only stage; the caller commits
(services/transaction.py).
"""

import contextlib
from dataclasses import dataclass, field
from datetime import date as date_type
from datetime import datetime
from datetime import time as time_type

from diytracker.models import Event, ScrapedEvent, Venue, db, utcnow
from diytracker.services.acts import apply_lineup_choices
from diytracker.services.audit import record
from diytracker.services.events import EventData, create_event, normalise_event_status
from diytracker.services.genre_catalog import resolve_genres, split_off_tags
from diytracker.services.ingest import parse_date, parse_time
from diytracker.services.ingest_dedup import (
    find_duplicate_matches,
    find_same_date_events,
    is_strong_match,
)
from diytracker.services.tags import resolve_tags
from diytracker.services.venue import (
    PLACEHOLDER_VENUE_NAME,
    VenueOutsideSwitzerlandError,
    get_or_create_venue,
    normalize_city,
    normalize_name,
    resolve_existing_venue,
)
from diytracker.utils import MAX_EVENT_DAYS, is_safe_link

DEFAULT_DOORS = time_type(19, 0)


class QueueActionRefusedError(Exception):
    """The action no longer applies. *reason* is "not_pending" (the row was
    resolved meanwhile, e.g. from another tab) or "venue_gone" (the venue
    picked on the confirmation page has since been deleted).
    """

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _hhmm(value):
    return value.strftime("%H:%M") if value else None


@dataclass
class ApprovalValues:
    """The event as it will be published: the staged row, with whatever the
    admin overrode.
    """

    name: str
    venue_name: str
    city: str
    plz: str
    region: str
    street: str
    genre_text: str
    acts: str
    ticket_price: str
    ticket_link: str
    description: str
    source_url: str
    date: datetime | None
    end_date: date_type | None
    doors: time_type

    @classmethod
    def from_staged(cls, rec, overrides=None, genres=None):
        """*overrides*: {field: text} as typed into the queue's edit row, keys
        as in ``as_overrides()``; blank means "keep the staged value".
        *genres*: the genre picker's values, if it sent any.
        """
        overrides = overrides or {}

        def pick(key, fallback):
            # Both sides are stripped: a stored venue name with a trailing
            # space ("Sedel ") is a different venue to an exact lookup, and
            # that is how the second "Sedel" got created.
            value = (overrides.get(key) or "").strip()
            return value or (fallback or "").strip()

        name = pick("name", rec.title or rec.performers or "Concert")
        # The confirmation page sends the genres back as one joined value.
        picked = [g.strip() for g in genres or [] if g and g.strip()]
        genre_text = ", ".join(picked) or pick("genre", rec.styles)

        # An href, so the scheme check SafeLink does on EventForm happens
        # here too: the override is free text typed into the queue.
        ticket_link = pick("ticket_url", rec.ticket_url)
        if not is_safe_link(ticket_link):
            ticket_link = ""

        event_date = (
            datetime.combine(rec.start_date, datetime.min.time())
            if rec.start_date
            else None
        )
        if overrides.get("date", "").strip():
            # A datetime, not ingest.parse_date's date: Event.date is a
            # DateTime column.
            with contextlib.suppress(ValueError):
                event_date = datetime.strptime(overrides["date"].strip(), "%Y-%m-%d")

        # Festival span. Only kept when it really ends after the start, so a
        # source echoing start_date into end_date can't mark a one-night show
        # as a festival.
        end_date = parse_date(
            pick("end_date", rec.end_date.isoformat() if rec.end_date else None)
        )
        # The same goes for an end date too far off to be real.
        if (
            end_date
            and event_date
            and not 0 < (end_date - event_date.date()).days <= MAX_EVENT_DAYS
        ):
            end_date = None

        typed_doors = (overrides.get("doors") or "").strip()
        if typed_doors:
            doors = parse_time(typed_doors) or DEFAULT_DOORS
        else:
            # start_time before the 19:00 default, the order queue_review
            # displays them in: petzi publishes "Doors open at" and "Event
            # starts at" separately, and a page with only the latter used to
            # be published at an invented 19:00.
            doors = (
                parse_time(_hhmm(rec.doors_open))
                or parse_time(_hhmm(rec.start_time))
                or DEFAULT_DOORS
            )

        return cls(
            name=name,
            venue_name=pick("venue_name", rec.venue_name or PLACEHOLDER_VENUE_NAME),
            city=pick("city", rec.city),
            plz=pick("postal_code", rec.postal_code),
            region=pick("region", rec.region),
            street=pick("street_address", rec.street_address),
            genre_text=genre_text,
            acts=pick("acts", rec.performers or rec.title),
            ticket_price=pick("ticket_price", rec.ticket_price),
            ticket_link=ticket_link,
            description=pick("description", rec.description),
            source_url=pick("source_url", rec.url),
            date=event_date,
            end_date=end_date,
            doors=doors,
        )

    def as_overrides(self):
        """These values as override fields: the confirmation page re-posts
        them, so the admin's answer comes back with the same event.
        """
        return {
            "name": self.name,
            "venue_name": self.venue_name,
            "city": self.city,
            "postal_code": self.plz,
            "region": self.region,
            "street_address": self.street,
            "genre": self.genre_text,
            "acts": self.acts,
            "ticket_price": self.ticket_price,
            "ticket_url": self.ticket_link,
            "description": self.description,
            "source_url": self.source_url,
            "date": self.date.strftime("%Y-%m-%d") if self.date else "",
            "end_date": self.end_date.strftime("%Y-%m-%d") if self.end_date else "",
            "doors": self.doors.strftime("%H:%M"),
        }


@dataclass
class Approved:
    event: object


@dataclass
class NeedsConfirmation:
    """Stop and ask. Nothing has been staged."""

    venue_candidates: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    same_date_events: list = field(default_factory=list)
    # The venue answer already given: "new" or an id as text.
    forced_venue: str | None = None
    # A new venue was needed and it has no Swiss canton (or LI).
    canton_missing: bool = False


def find_venue(name, city, plz="", street=""):
    """resolve_existing_venue(), with past answers to the same question.

    Returns (venue, candidates). Sources keep sending the same spelling, so
    when every earlier approval of this venue name and city went to one of the
    candidates, that is the venue and nobody is asked again.
    """
    venue, candidates = resolve_existing_venue(name, city, plz, street)
    if venue is not None or not candidates:
        return venue, candidates
    wanted = (normalize_name(name), normalize_city(city or ""))
    if wanted[0] == normalize_name(PLACEHOLDER_VENUE_NAME):
        return None, candidates
    answers = {
        venue_id
        for staged_name, staged_city, venue_id in db.session.query(
            ScrapedEvent.venue_name, ScrapedEvent.city, Event.venue_id
        )
        .join(Event, Event.id == ScrapedEvent.approved_event_id)
        .distinct()
        if (normalize_name(staged_name), normalize_city(staged_city or "")) == wanted
    }
    if len(answers) == 1:
        settled = next((v for v in candidates if v.id in answers), None)
        if settled is not None:
            return settled, []
    return None, candidates


def approve(
    rec,
    values,
    actor,
    *,
    venue_choice="",
    duplicate_confirmed=False,
    same_date_confirmed=False,
    band_choices=None,
):
    """Publish *rec* as an event, unless something needs the admin's answer
    first.

    Two gates before anything is staged: the venue, then duplicates.
    *venue_choice* is the answer to the first ("new", or an existing venue's
    id); the two flags answer the second. *band_choices* says which line-up
    names are new bands and which are other spellings of known ones (see
    acts.apply_lineup_choices). Raises QueueActionRefusedError.
    """
    if rec.status != ScrapedEvent.STATUS_PENDING:
        raise QueueActionRefusedError("not_pending")

    # Approving used to look the venue up by the exact (name, city, plz)
    # tuple and trust an exact-values hash to catch a repeat, which let a
    # burst of approvals mint a venue apiece and publish shows that were
    # already on the calendar under another title.
    forced_venue = None
    venue, candidates = None, []
    venue_choice = (venue_choice or "").strip()
    if venue_choice == "new":
        forced_venue = "new"
    elif venue_choice.isdigit():
        venue = db.session.get(Venue, int(venue_choice))
        if venue is None:
            raise QueueActionRefusedError("venue_gone")
        forced_venue = str(venue.id)
    else:
        venue, candidates = find_venue(
            values.venue_name, values.city, values.plz, values.street
        )
    if venue is None and candidates:
        return NeedsConfirmation(venue_candidates=candidates)

    # Re-run the matcher against the final values rather than trusting the
    # review_reason written at ingest, which is a snapshot and says nothing
    # about what has been published since.
    day = values.date.date() if values.date else None
    strong = [
        m
        for m in find_duplicate_matches(
            day,
            values.city,
            venue.name if venue else values.venue_name,
            values.name,
            exclude_scraped_id=rec.id,
        )
        if is_strong_match(m)
    ]
    # And then the whole night, which the matcher can't do: a re-listed show
    # with title, venue and city all rewritten shares no signal with its own
    # copy. Calendar entries already shown as duplicates are skipped.
    same_date = find_same_date_events(
        day,
        exclude_event_ids=[m["id"] for m in strong if m["kind"] == "calendar"],
    )
    if (strong and not duplicate_confirmed) or (same_date and not same_date_confirmed):
        return NeedsConfirmation(
            duplicates=strong,
            same_date_events=same_date,
            forced_venue=forced_venue,
        )

    if venue is None:
        try:
            venue, _created = get_or_create_venue(
                name=values.venue_name,
                address=values.street,
                city=values.city,
                canton=values.region,
                plz=values.plz,
                coords="",
            )
        except VenueOutsideSwitzerlandError:
            # Raised before the venue is added: nothing is staged. Ask for the
            # canton; rejecting stays the way out for a show really abroad.
            return NeedsConfirmation(forced_venue="new", canton_missing=True)

    _note_auto_verdict([rec])
    # Matched before the event exists: once it is flushed, a cold directory
    # would count this line-up's own names as known bands.
    bands = apply_lineup_choices(values.acts, values.name, band_choices or {})
    genre_names, tag_names = split_off_tags(values.genre_text)
    event = create_event(
        EventData(
            name=values.name,
            date=values.date,
            # Dropping the span turned every scraped festival into a
            # one-night event, which then defeated upcoming_filter(), the
            # calendar grouping, the past-event banner and the ICS export.
            end_date=values.end_date,
            is_festival=values.end_date is not None,
            doors=values.doors,
            genres=resolve_genres(genre_names, actor),
            # Descriptive words in the scraped styles are tags, not genres.
            tags=resolve_tags(tag_names, actor) if tag_names else None,
            acts=values.acts,
            ticket_price=values.ticket_price,
            ticket_link=values.ticket_link,
            description=values.description or None,
            source_url=values.source_url or None,
            flyer=rec.flyer,
            # A source that already said "cancelled" must not be published as
            # if the show were still on; /admin/edit_event can correct it.
            status=normalise_event_status(rec.event_status),
        ),
        venue=venue,
        # Auto-approval acts under a plain name, not an account.
        submitter=None if isinstance(actor, str) else actor,
    )
    db.session.flush()
    rec.status = ScrapedEvent.STATUS_PUBLISHED
    rec.approved_at = utcnow()
    rec.approved_event_id = event.id
    # The event carries the approving admin as its submitter; the staged
    # row's own attribution survives only in this entry.
    record(
        "queue.approve",
        "scraped_event",
        rec.id,
        actor=actor,
        detail=(
            f"event_id={event.id} name={values.name!r} venue_id={venue.id} "
            f"source={rec.source!r} url={rec.url!r} "
            f"organizer={rec.organizer!r} submitter={rec.submitter!r}"
            + (f" forced_venue={forced_venue}" if forced_venue else "")
            + (
                f" override_duplicate={[m['kind'] + '#' + str(m['id']) for m in strong]}"
                if strong
                else ""
            )
            + (f" same_date_checked={len(same_date)}" if same_date else "")
            + (f" bands={bands}" if bands else "")
        ),
    )
    return Approved(event)


def _note_auto_verdict(rows):
    # Imported here: auto_approval publishes through this module.
    from diytracker.services import auto_approval

    if auto_approval.mode() == auto_approval.OFF:
        return
    screener = auto_approval.Screener()
    for rec in rows:
        auto_approval.note_decision(rec, screener)


def _reject(rec, actor, reason):
    rec.status = ScrapedEvent.STATUS_REJECTED
    rec.approved_at = utcnow()
    rec.reject_reason = reason or None
    record(
        "queue.reject",
        "scraped_event",
        rec.id,
        actor=actor,
        detail=(
            f"title={rec.title!r} source={rec.source!r} "
            f"url={rec.url!r} reason={reason!r}"
        ),
    )


def reject(rec, actor, reason=""):
    """Stage rejecting one pending row. Raises QueueActionRefusedError if it has
    been resolved meanwhile: a stale tab or a double submit must not flip a
    published row to rejected while its event stays live.
    """
    if rec.status != ScrapedEvent.STATUS_PENDING:
        raise QueueActionRefusedError("not_pending")
    _note_auto_verdict([rec])
    _reject(rec, actor, reason)


def reject_many(scraped_ids, actor, reason=""):
    """Stage rejecting every still-pending row among *scraped_ids*; others
    are skipped. Returns how many were rejected.
    """
    rows = ScrapedEvent.query.filter(
        ScrapedEvent.id.in_([int(i) for i in scraped_ids]),
        ScrapedEvent.status == ScrapedEvent.STATUS_PENDING,
    ).all()
    _note_auto_verdict(rows)
    for rec in rows:
        _reject(rec, actor, reason)
    return len(rows)
