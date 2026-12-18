"""Accessibility info researched from public sources.

Normally the venue fills this in itself, through its private link
(/accessibility/<token>). `flask venues seed` can add what a venue's website
or an accessibility organisation states outright, for venues that have no
info yet. Such a row carries source_url and source_checked, which the public
page shows; both are cleared once the venue saves the form.
"""

from datetime import date

from diytracker.models import VenueAccessibility, db, utcnow
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.transaction import after_commit
from diytracker.utils import is_safe_link

# Longest allowed text, as in forms.AccessibilityForm.
MAX_LENGTHS = {
    "step_free_entrance_notes": 500,
    "accessible_toilet_notes": 500,
    "public_transport_notes": 500,
    "additional_notes": 2000,
}


def _options():
    """{field: allowed keys}, read from the form so the two can't differ."""
    from diytracker.forms import AccessibilityForm

    options = {}
    for column in VenueAccessibility.__table__.columns:
        field = column.name
        unbound = getattr(AccessibilityForm, field, None)
        choices = unbound.kwargs.get("choices") if unbound else None
        if choices:
            options[field] = {key for key, _label in choices if key}
    return options


def accessibility_problems(values):
    """Why *values* (a dict from a seed file) can't be stored, in English.
    Empty when it is fine. Unlike a venue's own answers, these need a source.
    """
    options = _options()
    facts = {k: v for k, v in values.items() if not k.startswith("source_")}
    problems = []
    for field, value in facts.items():
        if field in options:
            if value not in options[field]:
                problems.append(f"{field}: {value!r} is not an option")
        elif field in MAX_LENGTHS:
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{field}: not a text")
            elif len(value) > MAX_LENGTHS[field]:
                problems.append(f"{field}: longer than {MAX_LENGTHS[field]} characters")
        elif field == "wheelchair_spaces_count":
            if not isinstance(value, int) or value < 1:
                problems.append(f"{field}: {value!r} is not a number of spaces")
        else:
            problems.append(f"unknown field {field!r}")
    if not facts:
        problems.append("no accessibility facts")
    url = values.get("source_url") or ""
    if not is_safe_link(url) or len(url) > 300:
        problems.append("source_url: not an http(s) link")
    try:
        date.fromisoformat(values.get("source_checked") or "")
    except ValueError:
        problems.append("source_checked: not a date")
    return problems


def add_researched(venue, values, actor):
    """Stage *values* (already validated) as *venue*'s accessibility info.
    Returns False, and changes nothing, if the venue has any already.
    """
    if venue.accessibility:
        return False
    values = values | {"source_checked": date.fromisoformat(values["source_checked"])}
    db.session.add(VenueAccessibility(venue=venue, updated_at=utcnow(), **values))
    db.session.flush()
    record(
        "venue.accessibility",
        "venue",
        venue.id,
        actor=actor,
        detail="; ".join(f"{field}: {value}" for field, value in values.items()),
    )
    after_commit(bust_cache)
    return True
