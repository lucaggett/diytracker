"""Switzerland (and Liechtenstein) only: remove venues elsewhere, and forbid them.

The calendar covers Switzerland, but metalgigs lists Austrian shows with
Austrian state codes as the region (W, ST, S, T, V, ...), and two German venues
came in through the submit form with no canton at all. This revision:

1. Normalizes venue.canton so the new constraint can hold: '' becomes NULL,
   case is fixed ('Lu' -> 'LU'), and two typos are corrected (WS -> VS for
   Martigny/Monthey, ZU -> ZG for Zug).
2. Deletes the venues outside Switzerland and Liechtenstein, with their events
   and those events' view counts. A venue is outside when its canton is still
   not an allowed code after step 1, or it is one of the German venues that
   were stored without a canton.
3. Rejects every scraped row that published one of those events, and every
   unresolved scraped row whose region is set but not an allowed code. Rejected
   rows keep their URL, so the scrapers never fetch them again.
4. Adds CHECK (canton IS NULL OR canton IN (...)) to venue.

The allowed codes are written out here rather than imported, so later code
changes can never alter what this revision did.

Revision ID: 0003_switzerland_only
Revises: 0002_reconcile_schema
Create Date: 2026-12-08
"""

import logging

from alembic import op

revision = "0003_switzerland_only"
down_revision = "0002_reconcile_schema"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

ALLOWED = (
    "AG", "AI", "AR", "BE", "BL", "BS", "FR", "GE", "GL", "GR", "JU", "LU", "NE",
    "NW", "OW", "SG", "SH", "SO", "SZ", "TG", "TI", "UR", "VD", "VS", "ZG", "ZH",
    "LI",
)  # fmt: skip
ALLOWED_SQL = ", ".join(f"'{code}'" for code in ALLOWED)

# Venues stored without a canton that are known to be outside Switzerland.
FOREIGN_CITIES_SQL = "'Freiburg im Breisgau', 'Schopfheim'"

REJECT_REASON = "outside Switzerland"


def _run(sql, what):
    result = op.get_bind().exec_driver_sql(sql)
    log.info("0003: %s: %s rows", what, result.rowcount)


def upgrade():
    # 1. Normalize what the constraint will check.
    _run(
        "UPDATE venue SET canton = NULL WHERE trim(canton) = ''", "blank canton -> NULL"
    )
    _run(
        "UPDATE venue SET canton = upper(trim(canton)) "
        "WHERE canton IS NOT NULL AND canton != upper(trim(canton)) "
        f"AND upper(trim(canton)) IN ({ALLOWED_SQL})",
        "canton case/whitespace fixed",
    )
    _run("UPDATE venue SET canton = 'VS' WHERE canton = 'WS'", "canton WS -> VS")
    _run("UPDATE venue SET canton = 'ZG' WHERE canton = 'ZU'", "canton ZU -> ZG")

    # 2 and 3. The venues to remove, and everything that points at them.
    op.execute(
        "CREATE TEMP TABLE foreign_venue AS SELECT id FROM venue "
        f"WHERE (canton IS NOT NULL AND canton NOT IN ({ALLOWED_SQL})) "
        f"OR (canton IS NULL AND city IN ({FOREIGN_CITIES_SQL}))"
    )
    op.execute(
        "CREATE TEMP TABLE foreign_event AS SELECT id FROM event "
        "WHERE venue_id IN (SELECT id FROM foreign_venue)"
    )
    _run(
        "UPDATE scraped_event SET status = 'rejected', approved_event_id = NULL, "
        f"reject_reason = '{REJECT_REASON}' "
        "WHERE approved_event_id IN (SELECT id FROM foreign_event)",
        "scraped rows that published a removed event, rejected",
    )
    _run(
        "UPDATE scraped_event SET status = 'rejected', "
        f"reject_reason = '{REJECT_REASON}' "
        "WHERE status != 'rejected' AND trim(coalesce(region, '')) != '' "
        f"AND upper(trim(region)) NOT IN ({ALLOWED_SQL})",
        "unresolved scraped rows with a foreign region, rejected",
    )
    _run(
        "DELETE FROM event_daily_views WHERE event_id IN (SELECT id FROM foreign_event)",
        "view counts of removed events",
    )
    _run(
        "DELETE FROM event WHERE id IN (SELECT id FROM foreign_event)",
        "events at foreign venues",
    )
    _run(
        "DELETE FROM venue_accessibility WHERE venue_id IN (SELECT id FROM foreign_venue)",
        "accessibility entries of foreign venues",
    )
    _run(
        "DELETE FROM venue WHERE id IN (SELECT id FROM foreign_venue)",
        "foreign venues",
    )
    op.execute("DROP TABLE foreign_event")
    op.execute("DROP TABLE foreign_venue")

    # 4. Keep them out.
    with op.batch_alter_table("venue") as batch_op:
        batch_op.create_check_constraint(
            op.f("ck_venue_canton"), f"canton IS NULL OR canton IN ({ALLOWED_SQL})"
        )


def downgrade():
    raise NotImplementedError(
        "The removed venues and events are gone; restore the database backup."
    )
