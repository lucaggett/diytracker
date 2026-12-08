"""Event genres as a join table instead of text.

Event.genre was free text ("Punk, Hardcore") and Event.parent_genres a cached
",Punk,Hardcore," string derived from it. This revision:

1. Adds genre.listed (NOT NULL, default true). Unlisted genres are linked to
   events but not offered in the event form's picker.
2. Creates event_genre (event_id, genre_id, position).
3. Links every event to catalog genres, from its genre text:
   - split on , · / | ; and drop empty tokens and noise words (concert, ...);
   - apply the spelling aliases (dnb -> Drum & Bass, ...);
   - match the catalog spelling- and punctuation-insensitively;
   - anything still unknown becomes a new genre: no parent ("Other"),
     unlisted, so an admin can file or merge it under /genres;
   - links keep the token order, and a genre is linked once per event.
4. Drops event.parent_genres (with its index) and event.genre.

The splitting and matching rules are copied here rather than imported, so
later code changes can never alter what this revision did.

Revision ID: 0004_event_genres
Revises: 0003_switzerland_only
Create Date: 2026-12-08
"""

import logging
import re

import sqlalchemy as sa
from alembic import op

revision = "0004_event_genres"
down_revision = "0003_switzerland_only"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

SEPARATORS = re.compile(r"[,·/|;]")
NOISE = {
    "concert", "konzert", "live", "club", "festival", "party", "workshop",
    "performance", "theatre", "theater", "movie", "outdoor", "free", "covers",
    "unbekannt", "unknown",
}  # fmt: skip
ALIASES = {
    "crust": "Crustpunk",
    "rockandroll": "Rock'n'Roll",
    "dnb": "Drum & Bass",
    "dandb": "Drum & Bass",
    "songwriter": "Singer-Songwriter",
    "songwriting": "Singer-Songwriter",
}
MAX_NAME = 100


def loose_key(name):
    low = (name or "").lower().replace("&", "and")
    return re.sub(r"[^0-9a-zà-ÿ]+", "", low)


def tokens(raw):
    out = []
    for part in SEPARATORS.split(raw or ""):
        token = " ".join(part.split())
        if token and token.lower() not in NOISE and loose_key(token):
            out.append(token[:MAX_NAME])
    return out


def upgrade():
    with op.batch_alter_table("genre") as batch_op:
        batch_op.add_column(
            sa.Column("listed", sa.Boolean(), nullable=False, server_default="1")
        )

    op.create_table(
        "event_genre",
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("genre_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["event.id"],
            name=op.f("fk_event_genre_event_id_event"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["genre_id"],
            ["genre.id"],
            name=op.f("fk_event_genre_genre_id_genre"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("event_id", "genre_id", name=op.f("pk_event_genre")),
    )
    op.create_index(
        op.f("ix_event_genre_genre_id"), "event_genre", ["genre_id"], unique=False
    )

    bind = op.get_bind()
    catalog = {}
    for genre_id, name in bind.exec_driver_sql(
        "SELECT id, name FROM genre ORDER BY id"
    ):
        catalog.setdefault(loose_key(name), genre_id)

    created = linked = events_linked = 0
    rows = bind.exec_driver_sql(
        "SELECT id, genre FROM event WHERE genre IS NOT NULL ORDER BY id"
    ).fetchall()
    for event_id, raw in rows:
        seen = []
        for token in tokens(raw):
            name = ALIASES.get(loose_key(token), token)
            key = loose_key(name)
            genre_id = catalog.get(key)
            if genre_id is None:
                # First spelling seen wins; later variants share its loose key.
                genre_id = bind.execute(
                    sa.text(
                        "INSERT INTO genre (name, created_at, listed) "
                        "VALUES (:name, CURRENT_TIMESTAMP, 0)"
                    ),
                    {"name": name},
                ).lastrowid
                catalog[key] = genre_id
                created += 1
            if genre_id not in seen:
                seen.append(genre_id)
        for position, genre_id in enumerate(seen):
            bind.execute(
                sa.text(
                    "INSERT INTO event_genre (event_id, genre_id, position) "
                    "VALUES (:event_id, :genre_id, :position)"
                ),
                {"event_id": event_id, "genre_id": genre_id, "position": position},
            )
        linked += len(seen)
        events_linked += bool(seen)
    log.info(
        "0004: %s events linked to %s genres in all; %s new unlisted genres",
        events_linked,
        linked,
        created,
    )

    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_index("ix_event_parent_genres")
        batch_op.drop_column("parent_genres")
        batch_op.drop_column("genre")
