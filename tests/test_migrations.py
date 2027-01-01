"""The Alembic revisions in migrations/.

The test suite builds its schema with create_all() from the models (fast);
these tests make sure the migrations build the same schema, so a model change
without a migration fails here instead of on the server.
"""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect

from diytracker import config as app_config
from diytracker.app import create_app
from diytracker.models import db


@pytest.fixture
def migration_app(tmp_path):
    app = create_app(app_config.TestConfig(f"sqlite:///{tmp_path / 'migrated.db'}"))
    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


def _sql(statement, **params):
    with db.engine.begin() as conn:
        return conn.exec_driver_sql(statement, tuple(params.values()) or ())


def test_migrations_build_the_models_schema(migration_app):
    upgrade()
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
    assert diff == [], (
        "The models and the migrations disagree; add a revision with "
        f"`flask db migrate`: {diff}"
    )


def test_switzerland_only_removes_foreign_venues(migration_app):
    upgrade(revision="0002_reconcile_schema")
    now = "2026-01-01 00:00:00"
    venues = [
        (1, "Kiff", "Aarau", "AG"),
        (2, "Gasometer", "Wien", "W"),  # Austrian state code
        (3, "KTS", "Freiburg im Breisgau", ""),  # German, no canton
        (4, "Camäleon", "Vaduz", "LI"),  # Liechtenstein stays
        (5, "Les Caves", "Martigny", "WS"),  # typo for VS
        (6, "Treppenhaus", "Rorschach", "sg"),  # wrong case
    ]
    for vid, name, city, canton in venues:
        _sql(
            "INSERT INTO venue (id, name, city, canton, plz, updated_at) "
            "VALUES (?, ?, ?, ?, '1000', ?)",
            a=vid,
            b=name,
            c=city,
            d=canton,
            e=now,
        )
    for eid, vid in [(10, 1), (20, 2), (30, 3), (40, 4)]:
        _sql(
            "INSERT INTO event (id, name, date, venue_id, ticket_price, doors, "
            "updated_at, created_at) VALUES (?, 'Show', ?, ?, '20', '20:00:00', ?, ?)",
            a=eid,
            b=now,
            c=vid,
            d=now,
            e=now,
        )
    _sql(
        "INSERT INTO event_daily_views (event_id, date, hits, visitors) "
        "VALUES (20, '2026-01-01', 5, 3)"
    )
    # A published row for the Austrian event, and two pending rows.
    for sid, region, status, event_id in [
        (1, "W", "published", 20),
        (2, "ST", "pending", None),
        (3, "ZH", "pending", None),
    ]:
        _sql(
            "INSERT INTO scraped_event (id, source, url, region, status, "
            "approved_event_id, needs_review, created_at) "
            "VALUES (?, 'metalgigs', ?, ?, ?, ?, 0, ?)",
            a=sid,
            b=f"https://example.org/{sid}",
            c=region,
            d=status,
            e=event_id,
            f=now,
        )

    upgrade()

    remaining = dict(_sql("SELECT id, canton FROM venue ORDER BY id").fetchall())
    assert remaining == {1: "AG", 4: "LI", 5: "VS", 6: "SG"}
    assert [r[0] for r in _sql("SELECT id FROM event ORDER BY id")] == [10, 40]
    assert _sql("SELECT count(*) FROM event_daily_views").scalar() == 0
    rows = {
        sid: (status, event_id, reason)
        for sid, status, event_id, reason in _sql(
            "SELECT id, status, approved_event_id, reject_reason FROM scraped_event"
        )
    }
    assert rows[1] == ("rejected", None, "outside Switzerland")
    assert rows[2] == ("rejected", None, "outside Switzerland")
    assert rows[3] == ("pending", None, None)

    with pytest.raises(Exception, match="CHECK constraint failed"):
        _sql(
            "INSERT INTO venue (name, city, canton, plz, updated_at) "
            "VALUES ('Arena', 'Graz', 'ST', '8020', ?)",
            a=now,
        )


def test_event_genres_become_links(migration_app):
    upgrade(revision="0003_switzerland_only")
    now = "2026-01-01 00:00:00"
    _sql(
        "INSERT INTO venue (id, name, city, canton, plz, updated_at) "
        "VALUES (1, 'Kiff', 'Aarau', 'AG', '5000', ?)",
        a=now,
    )
    _sql("INSERT INTO parent_genre (id, name, slug, position, created_at) "
         "VALUES (1, 'Punk', 'punk', 0, ?)", a=now)  # fmt: skip
    for gid, name, parent in [
        (1, "Punk", 1),
        (2, "Hardcore", None),
        (3, "Drum & Bass", None),
    ]:
        _sql(
            "INSERT INTO genre (id, name, parent_id, created_at) VALUES (?, ?, ?, ?)",
            a=gid,
            b=name,
            c=parent,
            d=now,
        )
    events = {
        10: "punk / Hardcore Punk",  # a separator commas missed, an unknown
        11: "Hardcore, concert, PUNK, punk",  # noise, case, a repeat
        12: "hardcore punk | dnb",  # the unknown again, spelled differently; alias
        13: "Live",  # noise only
        14: None,
    }
    for eid, genre in events.items():
        _sql(
            "INSERT INTO event (id, name, date, venue_id, ticket_price, doors, genre, "
            "parent_genres, updated_at, created_at) "
            "VALUES (?, 'Show', ?, 1, '20', '20:00:00', ?, NULL, ?, ?)",
            a=eid,
            b=now,
            c=genre,
            d=now,
            e=now,
        )

    upgrade()

    links = {}
    for eid, name in _sql(
        "SELECT eg.event_id, g.name FROM event_genre eg JOIN genre g "
        "ON g.id = eg.genre_id ORDER BY eg.event_id, eg.position"
    ):
        links.setdefault(eid, []).append(name)
    assert links == {
        10: ["Punk", "Hardcore Punk"],
        11: ["Hardcore", "Punk"],
        12: ["Hardcore Punk", "Drum & Bass"],
    }
    new = _sql("SELECT name, listed, parent_id FROM genre WHERE id > 3").fetchall()
    assert new == [("Hardcore Punk", 0, None)]
    assert _sql("SELECT listed FROM genre WHERE id = 1").scalar() == 1
    columns = {row[1] for row in _sql("PRAGMA table_info(event)")}
    assert "genre" not in columns
    assert "parent_genres" not in columns


def test_url_redirects_seed_event_397(migration_app):
    upgrade(revision="0005_event_tags")
    now = "2026-01-01 00:00:00"
    _sql(
        "INSERT INTO venue (id, name, city, canton, plz, updated_at) "
        "VALUES (1, 'Kiff', 'Aarau', 'AG', '5000', ?)",
        a=now,
    )
    _sql(
        "INSERT INTO event (id, name, date, venue_id, ticket_price, doors, "
        "updated_at, created_at) VALUES (557, 'Show', ?, 1, '20', '20:00:00', ?, ?)",
        a=now,
        b=now,
        c=now,
    )

    upgrade()

    rows = _sql("SELECT kind, old_id, new_id FROM url_redirect").fetchall()
    assert rows == [("event", 397, 557)]


def test_url_redirects_no_seed_in_new_database(migration_app):
    upgrade()
    assert _sql("SELECT COUNT(*) FROM url_redirect").scalar() == 0


def _act_columns():
    return {row[1] for row in _sql("PRAGMA table_info(act)")}


def test_act_alias_of_added_after_0007(migration_app):
    # The server ran 0007_acts before alias_of existed.
    upgrade(revision="0007_acts")
    assert "alias_of" not in _act_columns()
    upgrade()
    assert "alias_of" in _act_columns()


def test_act_alias_of_kept_where_0007_already_added_it(migration_app):
    # A database that ran the edited 0007_acts already has the column.
    upgrade(revision="0007_acts")
    _sql("ALTER TABLE act ADD COLUMN alias_of VARCHAR(120)")
    upgrade()
    assert "alias_of" in _act_columns()


def test_concept_genres_become_tags(migration_app):
    upgrade(revision="0009_band_profiles")
    now = "2026-01-01 00:00:00"
    _sql(
        "INSERT INTO venue (id, name, city, canton, plz, updated_at) "
        "VALUES (1, 'Kiff', 'Aarau', 'AG', '5000', ?)",
        a=now,
    )
    for pid, name, slug in [
        (1, "Punk", "punk"),
        (12, "Other/Concept", "other-concept"),
    ]:
        _sql(
            "INSERT INTO parent_genre (id, name, slug, position, created_at) "
            "VALUES (?, ?, ?, 0, ?)",
            a=pid,
            b=name,
            c=slug,
            d=now,
        )
    _sql(
        "INSERT INTO genre_slug_redirect (slug, parent_id) VALUES ('other-stylized', 12)"
    )
    for gid, name, parent, listed in [
        (1, "Punk", 1, 1),
        (2, "Spoken Word", 12, 1),
        (3, "Experimental", 12, 1),
        (4, "live music", None, 0),
        (5, "rawpunk", None, 0),  # unlisted, but music: stays a genre
    ]:
        _sql(
            "INSERT INTO genre (id, name, parent_id, listed, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            a=gid,
            b=name,
            c=parent,
            d=listed,
            e=now,
        )
    # A tag that already exists, in another case, is reused.
    _sql("INSERT INTO tag (id, name, created_at) VALUES (1, 'experimental', ?)", a=now)
    for eid in (10, 11, 12):
        _sql(
            "INSERT INTO event (id, name, date, venue_id, ticket_price, doors, "
            "updated_at, created_at) VALUES (?, 'Show', ?, 1, '20', '20:00:00', ?, ?)",
            a=eid,
            b=now,
            c=now,
            d=now,
        )
    links = {10: [3, 1, 2], 11: [4], 12: [5, 1]}
    for eid, gids in links.items():
        for position, gid in enumerate(gids):
            _sql(
                "INSERT INTO event_genre (event_id, genre_id, position) VALUES (?, ?, ?)",
                a=eid,
                b=gid,
                c=position,
            )
    _sql(
        "INSERT INTO event_tag (event_id, tag_id, position) VALUES (10, 1, 0)"
    )  # already tagged: not doubled

    upgrade()

    genres = _sql(
        "SELECT eg.event_id, g.name, eg.position FROM event_genre eg "
        "JOIN genre g ON g.id = eg.genre_id ORDER BY eg.event_id, eg.position"
    ).fetchall()
    assert genres == [(10, "Punk", 0), (12, "rawpunk", 0), (12, "Punk", 1)]
    tags = _sql(
        "SELECT et.event_id, t.name FROM event_tag et JOIN tag t ON t.id = et.tag_id "
        "ORDER BY et.event_id, et.position"
    ).fetchall()
    assert tags == [(10, "experimental"), (10, "Spoken Word"), (11, "live music")]
    assert [r[0] for r in _sql("SELECT name FROM parent_genre")] == ["Punk"]
    assert _sql("SELECT COUNT(*) FROM genre_slug_redirect").scalar() == 0
    assert sorted(r[0] for r in _sql("SELECT name FROM genre")) == ["Punk", "rawpunk"]


def test_concept_genres_no_op_in_new_database(migration_app):
    upgrade()
    assert _sql("SELECT COUNT(*) FROM tag").scalar() == 0


def test_promoters_become_submitters_and_events_survive(migration_app):
    upgrade(revision="0016_auto_approval")
    now = "2026-01-01 00:00:00"
    for uid, email, promoter, can_submit in (
        (1, "promoter@example.com", 1, 0),
        (2, "band@example.com", 0, 0),
        (3, "regular@example.com", 0, 1),
    ):
        _sql(
            "INSERT INTO submitter (id, email, is_admin, is_promoter, can_submit, "
            "notify_label_events) VALUES (?, ?, 0, ?, ?, 1)",
            a=uid,
            b=email,
            c=promoter,
            d=can_submit,
        )
    _sql(
        "INSERT INTO venue (id, name, city, canton, plz, updated_at) "
        "VALUES (1, 'Kiff', 'Aarau', 'AG', '5000', ?)",
        a=now,
    )
    _sql(
        "INSERT INTO label (id, name, slug, promoter_id, created_at, updated_at) "
        "VALUES (1, 'Crew', 'crew', 1, ?, ?)",
        a=now,
        b=now,
    )
    _sql(
        "INSERT INTO event (id, name, date, venue_id, ticket_price, doors, "
        "submitter_id, label_id, is_festival, status, created_at, updated_at) "
        "VALUES (1, 'Show', ?, 1, '10', '20:00:00', 1, 1, 0, 'scheduled', ?, ?)",
        a=now,
        b=now,
        c=now,
    )
    _sql("INSERT INTO tag (id, name, created_at) VALUES (1, 'benefit', ?)", a=now)
    # ON DELETE CASCADE: lost if the event table were rebuilt with FKs on.
    _sql("INSERT INTO event_tag (event_id, tag_id, position) VALUES (1, 1, 0)")

    upgrade()

    assert _sql("SELECT id, can_submit FROM submitter ORDER BY id").fetchall() == [
        (1, 1),
        (2, 0),
        (3, 1),
    ]
    assert _sql("SELECT name, submitter_id FROM event").fetchall() == [("Show", 1)]
    assert _sql("SELECT COUNT(*) FROM event_tag").scalar() == 1


def test_unused_tables_go_and_a_downgrade_brings_back_the_same_schema(migration_app):
    def schema():
        names = ("scrape_suspect", "help_answer", "page_text")
        with db.engine.connect() as conn:
            inspector = inspect(conn)
            return {
                name: (
                    [
                        (c["name"], str(c["type"]), c["nullable"])
                        for c in inspector.get_columns(name)
                    ],
                    [i["column_names"] for i in inspector.get_indexes(name)],
                    [u["column_names"] for u in inspector.get_unique_constraints(name)],
                )
                for name in names
                if inspector.has_table(name)
            }

    upgrade(revision="0017_remove_promoters")
    before = schema()
    assert len(before) == 3
    _sql(
        "INSERT INTO scrape_suspect (ip, first_seen, last_seen, score, request_count) "
        "VALUES ('192.0.2.1', '2026-01-01', '2026-01-01', 4, 2)"
    )
    upgrade()
    assert schema() == {}
    downgrade(revision="0017_remove_promoters")
    assert schema() == before


def test_failed_foreign_key_check_rolls_the_whole_upgrade_back(migration_app):
    """The foreign key check ran after the migration had committed, and
    SQLite DDL committed statement by statement anyway: a failure left the
    schema migrated (or half migrated) while deploy.sh stopped before
    restarting, so the old code served the new schema."""
    upgrade(revision="0010_concept_genres_to_tags")
    # A dangling reference the check will find once 0011 has run.
    _sql("PRAGMA foreign_keys=OFF")
    _sql(
        "INSERT INTO band_member (act_id, submitter_id, created_at) "
        "VALUES (999, 999, '2026-01-01 00:00:00')"
    )

    # flask_migrate logs the RuntimeError and exits 1 (what deploy.sh sees).
    with pytest.raises(SystemExit):
        upgrade()

    with db.engine.connect() as conn:
        version = conn.exec_driver_sql("SELECT version_num FROM alembic_version")
        assert version.scalar() == "0010_concept_genres_to_tags"
        columns = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(submitter)")}
        tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
    assert "can_submit" not in columns
    assert not any(t.startswith("_alembic_tmp") for t in tables)
