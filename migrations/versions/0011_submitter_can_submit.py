"""submitter.can_submit: separate band-only accounts from event submitters.

Until now every logged-in account could publish events, add genres and tags,
and propose local bands. Accounts made only so a band can edit its page now
start without that right; every account that exists today keeps it.

Revision ID: 0011_submitter_can_submit
Revises: 0010_concept_genres_to_tags
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_submitter_can_submit"
down_revision = "0010_concept_genres_to_tags"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("submitter") as batch:
        batch.add_column(
            sa.Column(
                "can_submit", sa.Boolean(), server_default=sa.text("0"), nullable=False
            )
        )
    op.execute("UPDATE submitter SET can_submit = 1")


def downgrade():
    with op.batch_alter_table("submitter") as batch:
        batch.drop_column("can_submit")
