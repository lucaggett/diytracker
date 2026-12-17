"""Sample data for a development database (`flask seed-dev`).

Everything here is invented: no real venue, band or person. Dates count from
the day the command runs, so there is always something coming up. Only meant
for a database fresh from `flask init-db`; refusal_reason() keeps it away
from any other.
"""

from datetime import datetime, time, timedelta

from flask import current_app

from diytracker.models import Event, Submitter, db
from diytracker.services.acts import set_origin
from diytracker.services.events import EventData, create_event
from diytracker.services.genre_catalog import resolve_genres
from diytracker.services.ingest import ingest_event
from diytracker.services.labels import create_label
from diytracker.services.seo import slugify
from diytracker.services.tags import resolve_tags
from diytracker.services.venue import get_or_create_venue
from diytracker.services.venue_profiles import save_profile

# Public on purpose: these accounts only ever exist on a developer's machine.
DEV_PASSWORD = "diytracker-dev"  # noqa: S105
ACCOUNTS = [
    ("admin@example.com", {"is_admin": True}),
    ("promoter@example.com", {"is_promoter": True, "can_submit": True}),
    ("submitter@example.com", {"can_submit": True}),
]

# key: (name, address, city, canton, postcode, "lat,lon")
VENUES = {
    "keller": ("Keller Nord", "Teststrasse 1", "Zürich", "ZH", "8005", "47.388,8.520"),
    "halle": ("Alte Testhalle", "Beispielweg 12", "Bern", "BE", "3007", "46.943,7.436"),
    "cave": ("La Cave Fictive", "Rue Exemple 3", "Lausanne", "VD", "1003", "46.521,6.629"),
    "cantina": ("Cantina Finta", "Via Esempio 7", "Lugano", "TI", "6900", "46.005,8.952"),
    "hafen": ("Hafenbaracke", "Musterplatz 9", "Basel", "BS", "4057", "47.573,7.591"),
}  # fmt: skip

VENUE_PROFILES = {
    "keller": {
        "website": "https://example.com/",
        "description": "An invented cellar, so there is a full profile to look at.",
        "venue_type": "squat",
        "capacity": 120,
        "status": "active",
        "payment": "cash_only",
        "age_limit": "16",
        "awareness_team": "sometimes",
        "food": "yes",
        "getting_home": "Night bus from the corner at weekends.",
    },
    "hafen": {"status": "closed", "status_note": "Closed in spring; invented."},
}

# Local bands get a page under /bands/; the others are there for contrast.
LOCAL_BANDS = {
    "Rostige Nägel": "Zürich (ZH)",
    "Kellerkinder": "Bern (BE)",
    "Les Faux Amis": "Lausanne (VD)",
    "Nebelgrenze": "Basel (BS)",
}
FOREIGN_BANDS = {"The Placeholder Kids": "Leeds (UK)", "Lorem Doom": "Leipzig (DE)"}

# (days from today, title, venue, genres, tags, acts, price, extra fields)
EVENTS = [
    (0, "Tonight in the Cellar", "keller", "Punk, Hardcore", "all ages",
     "Rostige Nägel, Kellerkinder", "15", {"on_label": True}),
    (3, "Doom Night", "halle", "Doom Metal, Sludge", "",
     "Lorem Doom, Nebelgrenze", "20", {}),
    (7, "Soirée punk", "cave", "Punk Rock", "benefit",
     "Les Faux Amis, Rostige Nägel", "10-20", {}),
    (12, "Benefit for the Rehearsal Room", "hafen", "Post-punk, Darkwave",
     "benefit, free entry", "Nebelgrenze", "free", {"on_label": True}),
    (20, "Testfest", "halle", "Metal, Hardcore, Punk", "all ages",
     "Kellerkinder, Les Faux Amis, Lorem Doom, The Placeholder Kids", "45",
     {"is_festival": True, "nights": 2}),
    (25, "Serata noise", "cantina", "Noise, Experimental", "",
     "Nebelgrenze", "12", {}),
    (30, "Cancelled Show", "keller", "Hardcore", "",
     "The Placeholder Kids", "18", {"status": "cancelled"}),
    (45, "A Show with a Rather Long Name to See How the Cards Wrap", "hafen",
     "Indie, Shoegaze", "free entry", "Les Faux Amis", "free", {}),
    (-10, "Last Week's Show", "cave", "Punk", "",
     "Les Faux Amis, Kellerkinder", "10", {"on_label": True}),
    (-40, "Last Month's Show", "keller", "Black Metal", "",
     "Nebelgrenze, Lorem Doom", "20", {}),
]  # fmt: skip

# Staged for /queue. The last one repeats Doom Night, so the duplicate check
# sends it to /queue/duplicates.
QUEUE = [
    (15, "Queue Me In", "Punk", "Rostige Nägel", "keller"),
    (18, "Unreviewed Matinee", "Ska", "Les Faux Amis", "cave"),
    (3, "Doom Night", "Doom Metal", "Lorem Doom, Nebelgrenze", "halle"),
]


def refusal_reason():
    """Why this database must not be seeded, or None."""
    if current_app.config.get("CANONICAL_HOST"):
        return "CANONICAL_HOST is set, so this looks like a production server."
    if Submitter.query.first() or Event.query.first():
        return "The database already has accounts or events."
    return None


def _account(email, rights):
    user = Submitter(email=email)
    for attr, value in rights.items():
        setattr(user, attr, value)
    user.set_password(DEV_PASSWORD)
    db.session.add(user)
    db.session.flush()
    return user


def seed():
    """Stage the sample data; the caller commits."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    admin, promoter, submitter = (_account(*account) for account in ACCOUNTS)
    label = create_label("Crew Beispiel", promoter.email, admin)
    label.description = "An invented crew, so there is a label page to look at."

    venues = {key: get_or_create_venue(*row)[0] for key, row in VENUES.items()}
    for key, values in VENUE_PROFILES.items():
        save_profile(venues[key], values, admin)

    for origin, bands in (("local", LOCAL_BANDS), ("foreign", FOREIGN_BANDS)):
        for name, place in bands.items():
            set_origin(slugify(name), origin, "admin", name=name, place=place)

    for days, name, venue, genres, tags, acts, price, extra in EVENTS:
        date = today + timedelta(days=days)
        nights = extra.get("nights", 0)
        on_label = extra.get("on_label", False)
        data = EventData(
            name=name,
            date=date,
            doors=time(19, 30),
            end_date=(date + timedelta(days=nights)).date() if nights else None,
            is_festival=extra.get("is_festival", False),
            genres=resolve_genres(genres, admin),
            tags=resolve_tags(tags, admin),
            acts=acts,
            ticket_price=price,
            status=extra.get("status", "scheduled"),
            label_id=label.id if on_label else None,
        )
        create_event(
            data,
            venue=venues[venue],
            submitter=promoter if on_label else submitter,
        )
    db.session.flush()

    for number, (days, title, styles, acts, venue) in enumerate(QUEUE, start=1):
        name, address, city, canton, plz, _coords = VENUES[venue]
        result = ingest_event(
            {
                "source": "dev-seed",
                "source_id": str(number),
                "title": title,
                "performers": acts,
                "styles": styles,
                "start_date": (today + timedelta(days=days)).date(),
                "doors_open": "20:00",
                "venue_name": name,
                "street_address": address,
                "city": city,
                "region": canton,
                "postal_code": plz,
                "ticket_price": "15",
            }
        )
        if result.status != "created":
            raise RuntimeError(f"sample queue row {title!r}: {result.reason}")
