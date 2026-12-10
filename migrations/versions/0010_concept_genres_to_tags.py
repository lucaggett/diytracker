"""Other/Concept genres become tags, and the Other/Concept parent goes.

"Other/Concept" collected what describes an event rather than its music
("Spoken Word", "Exhibition", "80s", "Horror", ...), which is what tags are
for (0005_event_tags). Four unlisted genres with no parent are the same kind
of thing ("live music", "Live music festival", "Name your price", "synth DJ
afterparty"). This revision:

1. Makes each of those genres a tag of the same name, keeping who added it and
   when. A tag that already exists under that name (any case) is reused.
2. Gives every event that carried one of them the matching tag, after the
   tags it already has, in the order its genres were in.
3. Removes those genres from events and from the catalog, closes the gaps in
   event_genre.position, and deletes the Other/Concept parent with its old
   slugs. Its /genre/ URLs are retired in services/genre_catalog.py and 301 to
   the calendar.

A database without an Other/Concept parent or any of the four (a new one)
is left unchanged. The names are written out here rather than imported, so
later code changes can never alter what this revision did.

Revision ID: 0010_concept_genres_to_tags
Revises: 0009_band_profiles
Create Date: 2026-12-10
"""

import logging

from alembic import op

revision = "0010_concept_genres_to_tags"
down_revision = "0009_band_profiles"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

PARENT = "Other/Concept"
UNLISTED_DESCRIPTORS = (
    "live music",
    "live music festival",
    "name your price",
    "synth dj afterparty",
)
TAG_NAME_MAX = 50  # tag.name is VARCHAR(50)


def upgrade():
    conn = op.get_bind()
    sql = conn.exec_driver_sql

    parent_ids = [
        row[0] for row in sql("SELECT id FROM parent_genre WHERE name = ?", (PARENT,))
    ]
    marks = ", ".join("?" for _ in UNLISTED_DESCRIPTORS)
    where = f"(parent_id IS NULL AND lower(name) IN ({marks}))"
    params = list(UNLISTED_DESCRIPTORS)
    if parent_ids:
        where = f"parent_id IN ({', '.join('?' for _ in parent_ids)}) OR " + where
        params = parent_ids + params
    genres = sql(
        f"SELECT id, name, added_by_id, created_at FROM genre WHERE {where} ORDER BY id",
        tuple(params),
    ).fetchall()

    # 1. A tag per genre. Tag names can't hold "," or ";" (they separate tags).
    tag_of = {}
    for genre_id, name, added_by_id, created_at in genres:
        tag_name = name.replace(",", " ").replace(";", " ").strip()[:TAG_NAME_MAX]
        row = sql(
            "SELECT id FROM tag WHERE lower(name) = lower(?)", (tag_name,)
        ).first()
        if row is None:
            sql(
                "INSERT INTO tag (name, added_by_id, created_at) VALUES (?, ?, ?)",
                (tag_name, added_by_id, created_at),
            )
            row = sql("SELECT id FROM tag WHERE name = ?", (tag_name,)).first()
        tag_of[genre_id] = row[0]
    log.info("0010: %s genres -> %s tags", len(genres), len(set(tag_of.values())))
    if not tag_of:
        _drop_parent(sql, parent_ids)
        return

    # 2. Tag the events, after their existing tags, in genre order.
    ids = ", ".join(str(genre_id) for genre_id in tag_of)
    links = sql(
        f"SELECT event_id, genre_id FROM event_genre WHERE genre_id IN ({ids}) "
        "ORDER BY event_id, position"
    ).fetchall()
    tagged = 0
    for event_id, genre_id in links:
        tag_id = tag_of[genre_id]
        if sql(
            "SELECT 1 FROM event_tag WHERE event_id = ? AND tag_id = ?",
            (event_id, tag_id),
        ).first():
            continue
        position = sql(
            "SELECT coalesce(max(position) + 1, 0) FROM event_tag WHERE event_id = ?",
            (event_id,),
        ).scalar()
        sql(
            "INSERT INTO event_tag (event_id, tag_id, position) VALUES (?, ?, ?)",
            (event_id, tag_id, position),
        )
        tagged += 1
    log.info("0010: %s event tags added", tagged)

    # 3. The genres go, and the remaining genres close ranks.
    events = {event_id for event_id, _genre_id in links}
    sql(f"DELETE FROM event_genre WHERE genre_id IN ({ids})")
    sql(f"DELETE FROM genre WHERE id IN ({ids})")
    for event_id in sorted(events):
        remaining = sql(
            "SELECT genre_id FROM event_genre WHERE event_id = ? ORDER BY position",
            (event_id,),
        ).fetchall()
        for position, (genre_id,) in enumerate(remaining):
            sql(
                "UPDATE event_genre SET position = ? WHERE event_id = ? AND genre_id = ?",
                (position, event_id, genre_id),
            )
    _drop_parent(sql, parent_ids)


def _drop_parent(sql, parent_ids):
    for parent_id in parent_ids:
        # Explicitly, not by cascade: SQLite enforces foreign keys only when
        # the connection turned them on.
        sql("DELETE FROM genre_slug_redirect WHERE parent_id = ?", (parent_id,))
        sql("UPDATE genre SET parent_id = NULL WHERE parent_id = ?", (parent_id,))
        sql("DELETE FROM parent_genre WHERE id = ?", (parent_id,))
    if parent_ids:
        log.info("0010: parent genre %r removed", PARENT)


def downgrade():
    raise NotImplementedError(
        "The Other/Concept genres are tags now; restore the database backup."
    )
