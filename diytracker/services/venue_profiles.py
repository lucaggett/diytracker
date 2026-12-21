"""Venue profiles: what a venue page says beyond its address and its shows.

The venue row itself (name, address, coordinates) stays with
services/venue.py, which ingest matches against; a profile is optional and
nothing scraped ever writes to it. Every writer goes through save_profile():
the admin form and `flask venues seed`.

The options are stored as short keys and shown through their translated
labels; the free text (description, notes) is shown as written in every
language.
"""

from flask_babel import lazy_gettext as _l

from diytracker.models import VenueProfile, db
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import after_commit
from diytracker.utils import is_safe_link

VENUE_TYPES = {
    "squat": _l("Squat / autonomous space"),
    "cultural_centre": _l("Cultural centre"),
    "youth_centre": _l("Youth centre"),
    "concert_hall": _l("Concert hall"),
    "club": _l("Club"),
    "bar": _l("Bar"),
    "outdoor": _l("Open air"),
    "other": _l("Something else"),
}
STATUSES = {
    "active": _l("Active"),
    "occasional": _l("Occasional shows"),
    "moved": _l("Moved"),
    "closed": _l("Closed"),
}
# A venue with one of these is no longer at its address: off the map, out of
# the suggestions, and last in the directory. Its page stays.
GONE = ("moved", "closed")
PAYMENTS = {
    "cash_only": _l("Cash only"),
    "cash_twint": _l("Cash and TWINT"),
    "cash_cards": _l("Cash and cards"),
    "cashless": _l("No cash"),
}
AGE_LIMITS = {
    "all_ages": _l("All ages"),
    "16": _l("From 16"),
    "18": _l("From 18"),
    "varies": _l("Depends on the show"),
}
YES_SOMETIMES_NO = {
    "yes": _l("Yes"),
    "sometimes": _l("Sometimes"),
    "no": _l("No"),
}

OPTIONS = {
    "venue_type": VENUE_TYPES,
    "status": STATUSES,
    "payment": PAYMENTS,
    "age_limit": AGE_LIMITS,
    "awareness_team": YES_SOMETIMES_NO,
    "food": YES_SOMETIMES_NO,
}
LINKS = ("website", "link_social_1", "link_social_2")
# Longest allowed text, shared by the form and the seed file.
MAX_LENGTHS = {
    **dict.fromkeys(LINKS, 300),
    "description": 1500,
    "status_note": 200,
    "getting_home": 300,
}
MAX_CAPACITY = 50_000
# Everything but the image, which is a file and handled on its own.
FIELDS = (*OPTIONS, *MAX_LENGTHS, "capacity")


def is_gone(venue):
    return bool(venue.profile and venue.profile.status in GONE)


def profile_values(profile):
    """{field: value} for prefilling the form. Nothing stored is "" (the blank
    option of a dropdown), except for the number field, which needs None.
    """
    values = {field: getattr(profile, field, None) or "" for field in FIELDS}
    return values | {"capacity": values["capacity"] or None}


def stored_fields(profile):
    """{field: value} of what *profile* says, blanks left out."""
    return {
        field: value
        for field in (*FIELDS, "image")
        if (value := getattr(profile, field)) is not None
    }


def profile_problems(values):
    """Why *values* (a dict from a seed file) can't be stored, in English.
    Empty when it is fine. The web form checks the same with validators.
    """
    problems = [f"unknown field {key!r}" for key in values if key not in FIELDS]
    for field, options in OPTIONS.items():
        if values.get(field) and values[field] not in options:
            problems.append(f"{field}: {values[field]!r} is not an option")
    problems += [
        f"{field}: not an http(s) link"
        for field in LINKS
        if values.get(field) and not is_safe_link(values[field])
    ]
    problems += [
        f"{field}: longer than {limit} characters"
        for field, limit in MAX_LENGTHS.items()
        if len(values.get(field) or "") > limit
    ]
    capacity = values.get("capacity")
    if capacity is not None and not (
        isinstance(capacity, int) and 0 < capacity <= MAX_CAPACITY
    ):
        problems.append(f"capacity: {capacity!r} is not a number of people")
    return problems


def _clean(value):
    return (value.strip() or None) if isinstance(value, str) else (value or None)


def save_profile(venue, values, actor, *, image=None, remove_image=False):
    """Stage *values* ({field: value}, already validated) as *venue*'s
    profile. Fields not in *values* keep what they have; blank ones are
    cleared. *image* is the path of a saved upload. Returns the changes as
    {field: (old, new)}; without any, nothing is written.
    """
    profile = venue.profile
    new = {field: _clean(values[field]) for field in FIELDS if field in values}
    if image:
        new["image"] = image
    elif remove_image:
        # Clears the reference only; the file stays on disk, as for flyers.
        new["image"] = None
    changes = {
        field: (getattr(profile, field, None), value)
        for field, value in new.items()
        if getattr(profile, field, None) != value
    }
    if not changes:
        return {}
    if profile is None:
        profile = VenueProfile(venue=venue)
        db.session.add(profile)
    for field, (_old, value) in changes.items():
        setattr(profile, field, value)
    db.session.flush()
    record(
        "venue.profile",
        "venue",
        venue.id,
        actor=actor,
        detail="; ".join(
            f"{field}: {old!r} -> {value!r}" for field, (old, value) in changes.items()
        ),
    )
    after_commit(bust_cache)
    return changes


def fill_profile(venue, values, actor):
    """Stage those of *values* (already validated) whose field is still blank
    in *venue*'s profile. The status and its note travel together. Returns
    (changes as save_profile does, {field: (stored, offered)} that differ and
    were kept).
    """
    stored = {
        field: value
        for field in FIELDS
        if (value := getattr(venue.profile, field, None)) is not None
    }
    blank = {
        field: value
        for field, value in values.items()
        if field not in stored and not (field == "status_note" and stored.get("status"))
    }
    kept = {
        field: (stored[field], value)
        for field, value in values.items()
        if field in stored and stored[field] != _clean(value)
    }
    return save_profile(venue, blank, actor), kept


def merge_profiles(survivor, losers):
    """Stage moving what *losers*' profiles say to *survivor*, as part of a
    venue merge: its blanks are filled, its own answers stay. The status and
    its note travel together. Returns the fields filled, as
    [(field, value, loser id)].
    """
    filled = []
    for loser in losers:
        source = loser.profile
        if source is None:
            continue
        target = survivor.profile
        if target is None:
            target = VenueProfile(venue=survivor)
            db.session.add(target)
        keep_status = target.status is not None
        for field in (*FIELDS, "image"):
            if field in ("status", "status_note") and keep_status:
                continue
            value = getattr(source, field)
            if value is not None and getattr(target, field) is None:
                setattr(target, field, value)
                filled.append((field, value, loser.id))
        db.session.delete(source)
    db.session.flush()
    return filled
