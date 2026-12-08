"""Reconcile the production schema with the models.

What had drifted while schema changes were one-shot scripts:

- event: created_at/updated_at become NOT NULL (no NULLs in production), the
  label_id index the model declares is added, and event_hash is dropped (it
  was retired as a duplicate key; see services/ingest_dedup.py).
- genre.parent_id gets the ON DELETE SET NULL the model declares, so deleting
  a parent genre leaves its genres unassigned instead of failing.
- label.created_at and venue.updated_at become NOT NULL.
- scraped_event.approved is dropped: `status` replaced it, and the two
  contradicted each other on about 500 rows.
- submitter.invite_token gets the UNIQUE the model declares (as a unique
  index, like the table's email index).

Revision ID: 0002_reconcile_schema
Revises: 0001_baseline
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_reconcile_schema"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

# Production's foreign keys are unnamed; batch mode names the reflected ones
# with this so the old genre.parent_id key can be dropped by name.
_FK_NAMES = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}


def upgrade():
    with op.batch_alter_table("event") as batch_op:
        batch_op.alter_column("created_at", existing_type=sa.DateTime(), nullable=False)
        batch_op.alter_column("updated_at", existing_type=sa.DateTime(), nullable=False)
        batch_op.drop_column("event_hash")
        batch_op.create_index("ix_event_label_id", ["label_id"], unique=False)

    with op.batch_alter_table("genre", naming_convention=_FK_NAMES) as batch_op:
        batch_op.drop_constraint("fk_genre_parent_id_parent_genre", type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_genre_parent_id_parent_genre",
            "parent_genre",
            ["parent_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("label") as batch_op:
        batch_op.alter_column("created_at", existing_type=sa.DateTime(), nullable=False)

    with op.batch_alter_table("scraped_event") as batch_op:
        batch_op.drop_column("approved")

    op.create_index(
        "ux_submitter_invite_token", "submitter", ["invite_token"], unique=True
    )

    with op.batch_alter_table("venue") as batch_op:
        batch_op.alter_column("updated_at", existing_type=sa.DateTime(), nullable=False)


def downgrade():
    # The dropped columns' contents are gone; restore the pre-migration backup.
    raise NotImplementedError("Restore the database backup to go back past 0002.")
