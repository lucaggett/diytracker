"""scripts/import_band_events.py: past shows added straight to the calendar."""

import io
from datetime import datetime, time

import pytest
from PIL import Image

from diytracker.models import Event, Venue, db
from scripts.import_band_events import import_event

ENTRY = {
    "name": "Noise Night",
    "date": "2025-10-31",
    "doors": "20:00",
    "ticket_price": "unknown",
    "acts": "Vague Visions, Sxokondo",
    "flyer_url": "https://example.org/flyer.jpg",
    "venue": {
        "name": "Gaswerk",
        "address": "Untere Schöntalstrasse 19",
        "plz": "8406",
        "city": "Winterthur",
        "canton": "ZH",
    },
}


def _jpeg(_url):
    out = io.BytesIO()
    Image.new("RGB", (60, 80)).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def ctx(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", str(tmp_path))
    with app.app_context():
        yield


def _existing(**fields):
    venue = Venue(name="Gaswerk", city="Winterthur", canton="ZH", plz="8406")
    db.session.add(venue)
    db.session.flush()
    event = Event(
        name="NOISE NIGHT",
        date=datetime(2025, 10, 31),
        venue_id=venue.id,
        doors=time(20),
        ticket_price="10",
        **fields,
    )
    db.session.add(event)
    db.session.commit()
    return event.id


def test_dry_run_writes_nothing(ctx):
    assert "would be added at a new venue" in import_event(ENTRY, fetch=_jpeg)
    assert Event.query.count() == Venue.query.count() == 0


def test_adds_once(ctx):
    assert "added as" in import_event(ENTRY, dry_run=False, fetch=_jpeg)
    event = Event.query.one()
    assert event.flyer
    assert event.venue.name == "Gaswerk"
    assert "nothing to fill in" in import_event(ENTRY, dry_run=False, fetch=_jpeg)
    assert Event.query.count() == 1


def test_fills_in_lineup_that_repeats_the_title(ctx):
    event_id = _existing(acts="NOISE NIGHT")
    import_event(ENTRY, dry_run=False, fetch=_jpeg)
    event = db.session.get(Event, event_id)
    assert event.acts == ENTRY["acts"]
    assert event.flyer
    assert event.ticket_price == "10"


def test_keeps_what_is_already_there(ctx):
    event_id = _existing(acts="Someone Else", flyer="static/uploads/x.jpg")
    import_event(ENTRY, dry_run=False, fetch=_jpeg)
    event = db.session.get(Event, event_id)
    assert (event.acts, event.flyer) == ("Someone Else", "static/uploads/x.jpg")


def test_show_is_added_when_the_flyer_cannot_be_loaded(ctx):
    line = import_event(ENTRY, dry_run=False, fetch=lambda _url: None)
    assert "flyer not loaded" in line
    assert Event.query.one().flyer is None


def test_unclear_venue_is_skipped(ctx):
    db.session.add(
        Venue(name="Gaswerk Eventbar", city="Winterthur", canton="ZH", plz="8400")
    )
    db.session.commit()
    assert "unclear" in import_event(ENTRY, dry_run=False, fetch=_jpeg)
    assert Event.query.count() == 0


def test_second_run_is_a_no_op_when_the_title_is_the_lineup(ctx):
    entry = {**ENTRY, "name": "Vague Visions & Sxokondo"}
    import_event(entry, dry_run=False, fetch=_jpeg)
    assert "nothing to fill in" in import_event(entry, dry_run=False, fetch=_jpeg)
