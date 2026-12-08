"""One-shot: move the genre taxonomy from code into the database.

Run once on the server with the app stopped, **before** starting the release
that adds ParentGenre / Genre.parent_id (the app reads genre.parent_id at
startup and fails without the column). Delete this script afterwards.

What it does:

1. ``ALTER TABLE genre ADD COLUMN parent_id`` (skipped if already there).
2. Boots the app, whose startup creates the parent_genre and
   genre_slug_redirect tables and seeds them: the eleven parent genres keep
   the names and slugs that are live today, every curated genre gets its
   parent, and the specific subgenres the old hardcoded map knew about
   (Black Metal, Grunge, Soul, …) become catalog rows.
3. Rewrites Event.genre and pending ScrapedEvent.styles onto the catalog
   spellings (normalize_scraped_genres), keeping each event's updated_at.
4. Recomputes every Event.parent_genres.
5. Prints what changed and the genres still without a parent, which are
   assigned afterwards on /admin/genres/unassigned.

    uv run python scripts/migrate_genre_taxonomy.py --dry-run   # on a copy
    uv run python scripts/migrate_genre_taxonomy.py

--dry-run migrates a temporary copy of the database and reports, leaving the
real one untouched. Take a backup before the real run.
"""

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from sqlalchemy import update

from diytracker.app import create_app
from diytracker.config import Config
from diytracker.models import Event, Genre, ScrapedEvent, db
from diytracker.paths import INSTANCE_DIR, ROOT
from diytracker.services.genre_catalog import recompute_event_parents
from diytracker.services.ingest_genres import normalize_scraped_genres


def _db_file(uri):
    """The SQLite file behind *uri*; relative paths live under instance/,
    the same way Flask-SQLAlchemy resolves them.
    """
    if not uri.startswith("sqlite:///"):
        sys.exit(f"Only SQLite is supported, got {uri}")
    path = Path(uri.removeprefix("sqlite:///"))
    return path if path.is_absolute() else INSTANCE_DIR / path


def _add_parent_column(db_file):
    con = sqlite3.connect(db_file)
    try:
        columns = {row[1] for row in con.execute("PRAGMA table_info(genre)")}
        if not columns:
            print("No genre table yet: nothing to alter.")
        elif "parent_id" in columns:
            print("genre.parent_id already exists.")
        else:
            con.execute(
                "ALTER TABLE genre ADD COLUMN parent_id INTEGER "
                "REFERENCES parent_genre(id) ON DELETE SET NULL"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS ix_genre_parent_id ON genre (parent_id)"
            )
            con.commit()
            print("Added genre.parent_id.")
    finally:
        con.close()


def _normalize_genre_strings():
    """Snap Event.genre / pending ScrapedEvent.styles onto catalog spellings.
    Bulk UPDATEs, so updated_at stays and the ORM hook doesn't run (the
    recompute afterwards handles parent_genres). Returns changed event rows.
    """
    changes = []
    for event_id, genre in db.session.query(Event.id, Event.genre).filter(
        Event.genre.isnot(None)
    ):
        new = normalize_scraped_genres(genre) or None
        if new != genre and (new is None or len(new) <= 100):
            changes.append((event_id, genre, new))
            db.session.execute(
                update(Event)
                .where(Event.id == event_id)
                .values(genre=new, updated_at=Event.updated_at)
                .execution_options(synchronize_session=False)
            )
    staged = 0
    for row in ScrapedEvent.query.filter_by(status="pending").filter(
        ScrapedEvent.styles.isnot(None)
    ):
        new = normalize_scraped_genres(row.styles)[:200] or None
        if new != row.styles:
            row.styles = new
            staged += 1
    db.session.commit()
    return changes, staged


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="migrate a copy, report")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    config = Config.from_env()
    db_file = _db_file(config.SQLALCHEMY_DATABASE_URI)
    if not db_file.exists():
        sys.exit(f"No database at {db_file}")

    if args.dry_run:
        tmp = Path(tempfile.mkdtemp(prefix="genre-migration-"))
        copy = tmp / db_file.name
        # The backup API folds in a pending WAL, which a file copy would miss.
        src, dst = sqlite3.connect(db_file), sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.close()
        print(f"Dry run on a copy: {copy}")
        db_file = copy
    config.SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"

    # Snapshot before anything changes, for the report.
    con = sqlite3.connect(db_file)
    before = {
        event_id: (name, parents)
        for event_id, name, parents in con.execute(
            "SELECT id, name, parent_genres FROM event"
        )
    }
    con.close()

    _add_parent_column(db_file)
    app = create_app(config)  # create_all() + seed_taxonomy()
    with app.app_context():
        changes, staged = _normalize_genre_strings()
        recompute_event_parents()

        print(f"\nGenre strings rewritten on {len(changes)} events:")
        for event_id, old, new in changes[:40]:
            print(f"  #{event_id}: {old!r} -> {new!r}")
        if len(changes) > 40:
            print(f"  … and {len(changes) - 40} more")
        print(f"Pending queue entries rewritten: {staged}")

        moved = []
        for event_id, parents in db.session.query(Event.id, Event.parent_genres):
            name, old = before.get(event_id, (None, None))
            if old != parents:
                moved.append((event_id, name, old, parents))
        print(f"\nEvents whose parent genres changed: {len(moved)}")
        for event_id, name, old, new in moved[:60]:
            print(f"  #{event_id} {name}: {old} -> {new}")
        if len(moved) > 60:
            print(f"  … and {len(moved) - 60} more")

        orphans = sorted(
            (g.name for g in Genre.query.filter(Genre.parent_id.is_(None))),
            key=str.lower,
        )
        print(f"\nCatalog genres without a parent ({len(orphans)}):")
        for name in orphans:
            print(f"  {name}")
        print("\nAssign them on /admin/genres/unassigned.")

    if args.dry_run:
        shutil.rmtree(db_file.parent, ignore_errors=True)


if __name__ == "__main__":
    main()
