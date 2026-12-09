"""URL redirects: old venue/event IDs that 301 to their replacement.

Merged-away venues and deleted duplicate events used to 404, losing whatever
ranking and links their URLs had. Seeds the one redirect that was hard-coded
in the event route (397 → 557).

Revision ID: 0006_url_redirects
Revises: 0005_event_tags
Create Date: 2026-12-09
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0006_url_redirects"
down_revision = "0005_event_tags"
branch_labels = None
depends_on = None


def upgrade():
    url_redirect = op.create_table(
        "url_redirect",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("old_id", sa.Integer(), nullable=False),
        sa.Column("new_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_url_redirect")),
    )
    op.create_index(
        "ux_url_redirect_kind_old_id",
        "url_redirect",
        ["kind", "old_id"],
        unique=True,
    )
    # Event 397 was deleted by mistake and recreated as 557; its URL had
    # been shared widely. Only seeded where 557 exists (not in a new DB).
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM event WHERE id = 557")).first():
        op.bulk_insert(
            url_redirect,
            [
                {
                    "kind": "event",
                    "old_id": 397,
                    "new_id": 557,
                    "created_at": datetime.now(UTC).replace(tzinfo=None),
                }
            ],
        )


def downgrade():
    op.drop_index("ux_url_redirect_kind_old_id", table_name="url_redirect")
    op.drop_table("url_redirect")
