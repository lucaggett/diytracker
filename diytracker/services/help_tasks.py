"""The /contribute/ page: small jobs anyone can do without code or a GitHub
account, and the answers people send in.

Some tasks carry a list built from the data (venues without door details,
bands nobody could place, cantons with no venue), so the page shrinks on its
own as the answers go into the database. The others are fixed texts in the
template. An answer is stored as a HelpAnswer and mailed to the contact
address; an admin marks it done on /admin/help.
"""

from flask_babel import lazy_gettext as _l
from sqlalchemy import func

from diytracker.models import Event, HelpAnswer, Venue, VenueProfile, db, utcnow
from diytracker.services.acts import act_directory, meets_show_threshold
from diytracker.services.contact import CONTACT_RECIPIENT
from diytracker.services.mail import send_mail
from diytracker.services.venue import PLACEHOLDER_VENUE_NAME
from diytracker.services.venue_profiles import GONE
from diytracker.utils import CANTONS

# In page order. The texts for each key are in templates/contribute.html.
TASKS = (
    "venue_details",
    "act_origins",
    "regions",
    "crews",
    "accessibility",
    "calendar_test",
    "phone_test",
    "proofread",
)
# Short names, for the admin list and the mail subject's reader.
TASK_TITLES = {
    "venue_details": _l("Age limit, payment, capacity"),
    "act_origins": _l("Where is this band from?"),
    "regions": _l("Shows in quiet regions"),
    "crews": _l("Missing crews and labels"),
    "accessibility": _l("Accessibility info"),
    "calendar_test": _l("Calendar subscription test"),
    "phone_test": _l("Phone test"),
    "proofread": _l("Proofreading"),
}
# Door details a venue page can show that the page asks visitors for.
DOOR_FIELDS = ("age_limit", "payment", "capacity")
# Most entries a list shows; the rest are counted.
LIST_LIMIT = 40


def _one_line(text, limit):
    """*text* on one line and at most *limit* characters, or None if blank."""
    text = " ".join((text or "").split())[:limit]
    return text or None


def venues_missing_details():
    """[{name, city, missing}] for venues with shows that lack at least one
    of DOOR_FIELDS, the busiest first. missing holds the field keys.
    Venues that closed or moved are left out: nobody can check them.
    """
    shows = func.count(Event.id).label("shows")
    rows = (
        db.session.query(Venue, VenueProfile, shows)
        .join(Event, Event.venue_id == Venue.id)
        .outerjoin(VenueProfile, VenueProfile.venue_id == Venue.id)
        .filter(Venue.name != PLACEHOLDER_VENUE_NAME)
        .group_by(Venue.id)
        .order_by(shows.desc(), Venue.name)
    )
    result = []
    for venue, profile, _count in rows:
        if profile is not None and profile.status in GONE:
            continue
        missing = [f for f in DOOR_FIELDS if not getattr(profile, f, None)]
        if missing:
            result.append(
                {"name": venue.name.strip(), "city": venue.city, "missing": missing}
            )
    return result


def unknown_acts():
    """[{name, venues}] for acts with enough shows for a page whose origin
    nobody has decided, the most-booked first. venues names where they
    played, at most three.
    """
    entries = [
        e
        for e in act_directory().values()
        if e["origin"] == "unknown" and meets_show_threshold(e)
    ]
    entries.sort(key=lambda e: (-len(e["event_ids"]), e["name"].lower()))
    venue_ids = {vid for e in entries for vid in e["venue_ids"]}
    names = (
        dict(db.session.query(Venue.id, Venue.name).filter(Venue.id.in_(venue_ids)))
        if venue_ids
        else {}
    )
    return [
        {
            "name": e["name"],
            "venues": sorted({names[v].strip() for v in e["venue_ids"] if v in names})[
                :3
            ],
        }
        for e in entries
    ]


def quiet_cantons():
    """Canton codes with no venue that ever had a show, in CANTONS order."""
    busy = {
        canton
        for (canton,) in db.session.query(Venue.canton)
        .join(Event, Event.venue_id == Venue.id)
        .filter(Venue.canton.isnot(None))
        .distinct()
    }
    return [code for code in CANTONS if code not in busy]


def task_lists():
    """{task: entries} for the tasks whose list comes from the data."""
    return {
        "venue_details": venues_missing_details(),
        "act_origins": unknown_acts(),
        "regions": quiet_cantons(),
    }


def record_answer(task, answer, *, item=None, link=None, name=None, email=None, locale):
    """Stage a HelpAnswer and return it. Raises ValueError for an unknown task."""
    if task not in TASKS:
        raise ValueError(f"unknown task {task!r}")
    row = HelpAnswer(
        task=task,
        item=_one_line(item, 200),
        answer=answer.strip(),
        link=_one_line(link, 300),
        name=_one_line(name, 100),
        email=_one_line(email, 200),
        locale=locale,
    )
    db.session.add(row)
    return row


def set_done(row, done=True):
    """Stage marking *row* done (or open again)."""
    row.done_at = utcnow() if done else None


def open_count():
    return (
        db.session.query(func.count(HelpAnswer.id))
        .filter(HelpAnswer.done_at.is_(None))
        .scalar()
    )


def send_answer_email(row, admin_url=None):
    """Mail *row* to the contact address. Raises on misconfig or SMTP failure.

    The subject starts with "Mithelfen:" for the inbox filters, like the
    contact form's "Kontaktformular:". Reply-To is the sender when they left
    an address, so answering the mail answers them.
    """
    subject = f"Mithelfen: {row.task}"
    if row.item:
        subject += f" – {row.item}"
    lines = [
        f"Aufgabe:  {row.task}",
        f"Was:      {row.item or '-'}",
        f"Link:     {row.link or '-'}",
        f"Name:     {row.name or '-'}",
        f"E-Mail:   {row.email or '-'}",
        f"Sprache:  {row.locale}",
        "",
        "Antwort:",
        row.answer,
    ]
    if admin_url:
        lines += ["", f"Als erledigt markieren: {admin_url}"]
    send_mail(CONTACT_RECIPIENT, subject, "\n".join(lines) + "\n", reply_to=row.email)
