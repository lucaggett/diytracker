"""Add researched past shows, with flyers, straight to the calendar.

For shows the approval queue can't take: it rejects everything that is already
over. `flask bands seed` skips a band without enough shows, so run this first.

    uv run python scripts/import_band_events.py data/band_events.json          # dry run
    uv run python scripts/import_band_events.py data/band_events.json --apply
    uv run python scripts/import_band_events.py data/band_events.json --db-path /tmp/copy.db

A show already in the calendar (services.ingest_dedup: same day, and same venue
or title) is not added again. Only what it lacks is filled in: the flyer, and a
line-up that is blank or just repeats the title. Anything else someone entered
stays. Idempotent: a second run changes nothing. The file format is described
in data/band_events.json.
"""

import argparse
import io
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from flask import current_app
from werkzeug.datastructures import FileStorage

from diytracker.app import create_app
from diytracker.config import Config
from diytracker.models import Event, Genre, db
from diytracker.paths import ROOT
from diytracker.services.audit import record
from diytracker.services.cache import bust_cache
from diytracker.services.genre_catalog import set_event_genres
from diytracker.services.ingest_dedup import find_calendar_duplicates
from diytracker.services.seo import slugify
from diytracker.services.transaction import unit_of_work
from diytracker.services.uploads import (
    UPLOAD_FOLDER,
    save_flyer_file,
    write_flyer_variants,
)
from diytracker.services.venue import get_or_create_venue, resolve_existing_venue

MAX_FLYER_BYTES = 5 * 1024 * 1024


def fetch_image(url):
    """The bytes at the https *url*, or None when it can't be loaded."""
    if not url.startswith("https://"):
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "diytracker"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_FLYER_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= MAX_FLYER_BYTES else None


def _store_flyer(entry, fetch):
    """The stored path of the entry's flyer, or None when it can't be had."""
    path = entry.get("flyer")
    if path and (ROOT / path).is_file():
        write_flyer_variants(path)
        return path
    data = fetch(entry["flyer_url"]) if entry.get("flyer_url") else None
    if not data:
        return None
    ext = "png" if data.startswith(b"\x89PNG") else "jpg"
    folder = current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
    return save_flyer_file(
        FileStorage(stream=io.BytesIO(data), filename=f"flyer.{ext}"), folder
    )


def _lacks_lineup(event):
    return not (event.acts or "").strip() or slugify(event.acts) == slugify(event.name)


def import_event(entry, dry_run=True, fetch=fetch_image):
    """Add or complete one show. Returns a line for the report."""
    date = datetime.strptime(entry["date"], "%Y-%m-%d")
    venue = entry["venue"]
    label = f"{entry['date']} {entry['name']}"
    matches = find_calendar_duplicates(
        date.date(), entry["name"], venue["name"], venue["city"]
    )
    if len(matches) > 1:
        ids = ", ".join(f"#{m['id']}" for m in matches)
        return f"{label}: skipped, matches several events ({ids})"

    has_flyer = bool(entry.get("flyer") or entry.get("flyer_url"))
    if matches:
        event = db.session.get(Event, matches[0]["id"])
        todo = []
        acts = entry.get("acts")
        if acts and event.acts != acts and _lacks_lineup(event):
            todo.append("line-up")
        if not event.flyer and has_flyer:
            todo.append("flyer")
        if not todo:
            return f"{label}: already there as #{event.id}, nothing to fill in"
        if dry_run:
            return f"{label}: would fill in {' and '.join(todo)} on #{event.id}"
        with unit_of_work():
            if "line-up" in todo:
                event.acts = entry["acts"]
            if "flyer" in todo:
                event.flyer = _store_flyer(entry, fetch)
                if not event.flyer:
                    todo[todo.index("flyer")] = "no flyer (not loaded)"
            record(
                "event.edit",
                "event",
                event.id,
                actor="cli",
                detail=f"import_band_events: {', '.join(todo)}",
            )
        return f"{label}: filled in on #{event.id}: {', '.join(todo)}"

    known, close = resolve_existing_venue(
        venue["name"], venue["city"], venue["plz"], venue["address"]
    )
    if known is None and close:
        names = ", ".join(f"#{v.id} {v.name}" for v in close)
        return f"{label}: skipped, unclear if the venue is one of: {names}"
    if dry_run:
        where = f"at #{known.id} {known.name}" if known else "at a new venue"
        return f"{label}: would be added {where}" + ("" if has_flyer else " (no flyer)")
    with unit_of_work():
        genres, unknown = [], []
        for name in entry.get("genres", []):
            genre = Genre.query.filter(
                db.func.lower(Genre.name) == name.lower()
            ).first()
            (genres if genre else unknown).append(genre or name)
        flyer = _store_flyer(entry, fetch) if has_flyer else None
        event = Event(
            name=entry["name"],
            date=date,
            venue_id=(known or get_or_create_venue(**venue)[0]).id,
            doors=datetime.strptime(entry["doors"], "%H:%M").time(),
            ticket_price=entry["ticket_price"],
            acts=entry["acts"],
            source_url=entry.get("source_url"),
            flyer=flyer,
        )
        db.session.add(event)
        db.session.flush()
        set_event_genres(event, genres)
        record(
            "event.create",
            "event",
            event.id,
            actor="cli",
            detail=f"import_band_events: {entry.get('source_url', '')}"[:300],
        )
        event_id = event.id
    notes = [f"unknown genre {name!r} left out" for name in unknown]
    if not flyer:
        notes.append("flyer not loaded" if has_flyer else "no flyer")
    return f"{label}: added as #{event_id}" + (
        f" ({'; '.join(notes)})" if notes else ""
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", type=Path, help="JSON file, e.g. data/band_events.json")
    ap.add_argument(
        "--apply", action="store_true", help="actually write (default: dry run)"
    )
    ap.add_argument(
        "--db-path", default=None, help="run against a copy instead of instance/"
    )
    args = ap.parse_args()
    entries = json.loads(args.path.read_text(encoding="utf-8"))["events"]

    load_dotenv(ROOT / ".env")
    config = Config.from_env()
    if args.db_path:
        config.SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.abspath(args.db_path)}"
    app = create_app(config)
    with app.app_context():
        for entry in entries:
            print(import_event(entry, dry_run=not args.apply))
        if args.apply:
            bust_cache()
    if not args.apply:
        print("\nDry run, nothing written. Add --apply to write.")


if __name__ == "__main__":
    main()
