"""Auto-approval: judged names, and its verdict next to each decision.

Revision ID: 0016_auto_approval
Revises: 0015_accessibility_source
Create Date: 2026-12-18
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0016_auto_approval"
down_revision = "0015_accessibility_source"
branch_labels = None
depends_on = None

# A starting point for the "large" list; edited on /admin/auto-approval. Houses
# with a known capacity of 600 or more count as large without being listed.
LARGE = [
    ("venue", "hallenstadion", "Hallenstadion"),
    ("venue", "volkshaus", "Volkshaus"),
    ("venue", "thehall", "The Hall"),
    ("venue", "xtra", "X-TRA"),
    ("venue", "komplex457", "Komplex 457"),
    ("venue", "z7", "Z7"),
    ("venue", "docks", "Docks"),
    ("venue", "kofmehl", "Kofmehl"),
    ("venue", "alhambra", "Alhambra"),
    ("venue", "schueuer", "Schüür"),
    ("venue", "caseachocs", "Case à Chocs"),
    ("organizer", "livenation", "Live Nation"),
    ("organizer", "goodnews", "Good News"),
    ("organizer", "gadgetabc", "Gadget abc"),
    ("organizer", "actentertainment", "Act Entertainment"),
]


def upgrade():
    table = op.create_table(
        "screened_name",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("verdict", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_screened_name")),
    )
    op.create_index(
        "ux_screened_name_kind_key", "screened_name", ["kind", "key"], unique=True
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    op.bulk_insert(
        table,
        [
            {
                "kind": kind,
                "key": key,
                "name": name,
                "verdict": "large",
                "created_at": now,
            }
            for kind, key, name in LARGE
        ],
    )
    with op.batch_alter_table("scraped_event") as batch:
        batch.add_column(sa.Column("auto_verdict", sa.String(length=10), nullable=True))


def downgrade():
    with op.batch_alter_table("scraped_event") as batch:
        batch.drop_column("auto_verdict")
    op.drop_index("ux_screened_name_kind_key", table_name="screened_name")
    op.drop_table("screened_name")
