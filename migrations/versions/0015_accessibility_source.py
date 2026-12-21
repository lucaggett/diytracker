"""Where researched accessibility info comes from.

Revision ID: 0015_accessibility_source
Revises: 0014_help_answers
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_accessibility_source"
down_revision = "0014_help_answers"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("venue_accessibility") as batch:
        batch.add_column(sa.Column("source_url", sa.String(length=300), nullable=True))
        batch.add_column(sa.Column("source_checked", sa.Date(), nullable=True))


def downgrade():
    with op.batch_alter_table("venue_accessibility") as batch:
        batch.drop_column("source_checked")
        batch.drop_column("source_url")
