"""Label helpers: slug generation, form choices, the admin's label
management (/admin/labels) and the promoter dashboard stats query.
"""

from datetime import date, timedelta

from flask_babel import lazy_gettext as _
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from diytracker.models import (
    Event,
    EventDailyViews,
    Label,
    ScrapedEvent,
    Submitter,
    db,
    utcnow,
)
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.ingest_dedup import name_similarity
from diytracker.services.search import like_patterns, normalise_query
from diytracker.services.seo import parse_acts, slugify
from diytracker.services.transaction import after_commit


def unique_slug(name, exclude_id=None):
    """Slug for *name* that is unique among labels, suffixing -2/-3/... on
    collision. `exclude_id` skips the label being renamed.
    """
    base = slugify(name) or "label"
    slug = base
    counter = 2
    while True:
        query = Label.query.filter_by(slug=slug)
        if exclude_id is not None:
            query = query.filter(Label.id != exclude_id)
        if query.first() is None:
            return slug
        slug = f"{base}-{counter}"
        counter += 1


# --- Admin label management ----------------------------------------------
# Moved here from the diytracker-admin TUI so admins without server access
# can manage labels. Functions stage changes; the route commits.

LABEL_NAME_MAX = 100


class LabelError(ValueError):
    """A rejected label edit; the message is shown to the admin."""


def list_labels(search=None):
    """[(label, n_events)] by name; *search* ANDs its terms across the
    label name, its slug and the owner's email.
    """
    counts = dict(
        db.session.query(Event.label_id, func.count(Event.id))
        .filter(Event.label_id.isnot(None))
        .group_by(Event.label_id)
    )
    query = Label.query.join(Submitter, Label.promoter_id == Submitter.id).options(
        joinedload(Label.promoter)
    )
    for pattern in like_patterns(normalise_query(search)):
        query = query.filter(
            Label.name.ilike(pattern, escape="\\")
            | Label.slug.ilike(pattern, escape="\\")
            | Submitter.email.ilike(pattern, escape="\\")
        )
    return [
        (label, counts.get(label.id, 0)) for label in query.order_by(Label.name).all()
    ]


def _promoter(email):
    email = (email or "").strip()
    user = Submitter.query.filter(func.lower(Submitter.email) == email.lower()).first()
    if user is None:
        raise LabelError(_("There is no account for %(email)s.", email=email))
    if not user.is_promoter:
        raise LabelError(
            _(
                "%(email)s is not a promoter. Change the account type on the "
                "Accounts page first.",
                email=user.email,
            )
        )
    return user


def _check_name(name, exclude_id=None):
    name = (name or "").strip()
    if not name:
        raise LabelError(_("The label name must not be empty."))
    if len(name) > LABEL_NAME_MAX:
        raise LabelError(_("The label name is too long (100 characters at most)."))
    query = Label.query.filter(func.lower(Label.name) == name.lower())
    if exclude_id is not None:
        query = query.filter(Label.id != exclude_id)
    if query.first():
        raise LabelError(_("A label named %(name)s already exists.", name=name))
    return name


def create_label(name, promoter_email, actor):
    name = _check_name(name)
    user = _promoter(promoter_email)
    label = Label(name=name, slug=unique_slug(name), promoter_id=user.id)
    db.session.add(label)
    db.session.flush()
    record(
        "label.create",
        "label",
        label.id,
        actor=actor,
        detail=f"name={name!r} promoter={user.email}",
    )
    after_commit(bust_cache)
    return label


def edit_label(label, name, description, promoter_email, actor):
    """Apply whatever changed among name, description and owner. Renaming
    regenerates the slug, so the old /label/<slug>/ URL stops working.
    Returns the list of changes (empty when nothing changed).
    """
    changes = []
    name = _check_name(name, exclude_id=label.id)
    if name != label.name:
        changes.append(f"renamed {label.name!r} to {name!r}")
        label.name = name
        label.slug = unique_slug(name, exclude_id=label.id)
    description = (description or "").strip() or None
    if description != label.description:
        changes.append("description changed")
        label.description = description
    owner = _promoter(promoter_email)
    if owner.id != label.promoter_id:
        changes.append(f"reassigned from {label.promoter.email} to {owner.email}")
        label.promoter_id = owner.id
    if changes:
        record("label.edit", "label", label.id, actor=actor, detail="; ".join(changes))
        after_commit(bust_cache)
    return changes


def delete_label(label, actor):
    """Delete the label, detaching its events (they stay on the calendar).
    Returns the number of events detached.

    Events are detached first because FK enforcement would otherwise reject
    the delete. The bulk UPDATE bypasses the ORM onupdate, so updated_at is
    bumped by hand: the label vanishes from these event pages, and the
    sitemap <lastmod> has to say so.
    """
    n_events = Event.query.filter_by(label_id=label.id).update(
        {"label_id": None, "updated_at": utcnow()}, synchronize_session=False
    )
    record(
        "label.delete",
        "label",
        label.id,
        actor=actor,
        detail=f"name={label.name!r} detached_events={n_events}",
    )
    db.session.delete(label)
    after_commit(bust_cache)
    return n_events


def all_label_choices():
    """(value, name) pairs for EventForm.label_id; "" means no label.

    Every label, so admin-only surfaces (admin edit_event) — that form is
    how misattributed labels get fixed. User-facing forms must use
    owned_label_choices() instead.
    """
    labels = Label.query.order_by(Label.name.asc()).all()
    return [("", "—")] + [(str(label.id), label.name) for label in labels]


def owned_labels(user):
    """The labels *user* may attach to events. Admins get no special
    treatment — attaching someone else's label is exactly the accident
    this prevents.
    """
    return Label.query.filter_by(promoter_id=user.id).order_by(Label.name.asc()).all()


def owned_label_choices(user):
    """(value, name) pairs for EventForm.label_id restricted to the user's
    own labels; "" means no label.
    """
    return [("", "—")] + [(str(label.id), label.name) for label in owned_labels(user)]


def _first_matching_label(labels, name, acts_raw):
    """The first label in *labels* whose name fuzzily matches the event name
    or one of its acts, else None.

    Splits the line-up with seo.parse_acts, the same way the event page, the
    JSON-LD and the ICS export do. Splitting on commas alone silently missed
    every newline- or pipe-separated line-up: the whole block compared as one
    long string, so a label whose name matched one act in it never scored.
    """
    acts = parse_acts(acts_raw)
    for label in labels:
        if name_similarity(label.name, name) or any(
            name_similarity(label.name, act) for act in acts
        ):
            return label
    return None


def suggest_label_events(labels, base_query):
    """[(event, label)] for the claim page's "likely yours" panel.

    The match itself only needs each event's name and line-up, so the scan
    runs over those two columns rather than hydrating every upcoming
    unlabelled event (with its venue) just to discard almost all of them;
    only the handful that actually match are then loaded in full. *base_query*
    is the unfiltered upcoming-unlabelled query — unfiltered on purpose, so a
    suggestion can't be hidden by the page's own search or pagination.
    """
    if not labels:
        return []
    rows = base_query.with_entities(Event.id, Event.name, Event.acts).all()
    hits = {}
    for event_id, name, acts in rows:
        label = _first_matching_label(labels, name, acts)
        if label is not None:
            hits[event_id] = label
    if not hits:
        return []
    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.id.in_(hits))
        .order_by(Event.date.asc())
        .all()
    )
    return [(event, hits[event.id]) for event in events]


TREND_DAYS = 30


def likely_queue_matches(labels):
    """Pending, upcoming queue rows whose title/line-up/organizer fuzzily
    matches one of *labels* — the read-only "in review, likely yours"
    dashboard panel. Returns [(ScrapedEvent, Label)].
    """
    if not labels:
        return []
    rows = (
        ScrapedEvent.query.filter(
            ScrapedEvent.status == ScrapedEvent.STATUS_PENDING,
            ScrapedEvent.start_date >= date.today(),
        )
        .order_by(ScrapedEvent.start_date.asc())
        .all()
    )
    matches = []
    for row in rows:
        fields = [row.title, row.performers, row.organizer]
        for label in labels:
            if any(name_similarity(label.name, value) for value in fields if value):
                matches.append((row, label))
                break
    return matches


def label_stats(user):
    """Dashboard rows for a promoter: every event carrying one of their
    labels, newest event first, with accumulated page-view counts.

    Returns [{"event", "label", "hits", "visitors"}]. Counts mirror
    event_views.event_popularity(): sums over EventDailyViews, where
    event_id is deliberately not a foreign key — hence the dict lookup
    instead of a join.
    """
    labels = Label.query.filter_by(promoter_id=user.id).order_by(Label.name.asc()).all()
    if not labels:
        return []

    events = (
        Event.query.options(joinedload(Event.venue))
        .filter(Event.label_id.in_([label.id for label in labels]))
        .order_by(Event.date.desc())
        .all()
    )
    if not events:
        return []

    event_ids = [event.id for event in events]
    counts = {
        row.event_id: (row.hits, row.visitors)
        for row in db.session.query(
            EventDailyViews.event_id,
            func.sum(EventDailyViews.hits).label("hits"),
            func.sum(EventDailyViews.visitors).label("visitors"),
        )
        .filter(EventDailyViews.event_id.in_(event_ids))
        .group_by(EventDailyViews.event_id)
    }

    # Per-event daily series for the dashboard sparkline: one query for the
    # whole window, keyed (event_id, date) — same aggregation shape as the
    # TUI Traffic screen's events view.
    trend_start = date.today() - timedelta(days=TREND_DAYS - 1)
    daily = {
        (row.event_id, row.date): row.hits
        for row in db.session.query(
            EventDailyViews.event_id, EventDailyViews.date, EventDailyViews.hits
        ).filter(
            EventDailyViews.event_id.in_(event_ids),
            EventDailyViews.date >= trend_start,
        )
    }
    days = [trend_start + timedelta(days=i) for i in range(TREND_DAYS)]

    labels_by_id = {label.id: label for label in labels}
    return [
        {
            "event": event,
            "label": labels_by_id[event.label_id],
            "hits": counts.get(event.id, (0, 0))[0],
            "visitors": counts.get(event.id, (0, 0))[1],
            "trend": [daily.get((event.id, day), 0) for day in days],
        }
        for event in events
    ]
