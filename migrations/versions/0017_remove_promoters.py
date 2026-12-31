"""Promoter accounts and labels are gone.

Promoters could always submit events, whatever can_submit said, so they get
the flag before is_promoter goes: nobody loses the right to submit. Events
stay on the calendar; only their label is dropped.

Revision ID: 0017_remove_promoters
Revises: 0016_auto_approval
Create Date: 2026-12-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_remove_promoters"
down_revision = "0016_auto_approval"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE submitter SET can_submit = 1 WHERE is_promoter = 1")
    with op.batch_alter_table("submitter") as batch:
        batch.drop_column("is_promoter")
        batch.drop_column("notify_label_events")
    with op.batch_alter_table("event") as batch:
        batch.drop_index("ix_event_label_id")
        batch.drop_column("label_id")
    op.drop_table("label")


def downgrade():
    # The schema only, so the previous release runs again. Which accounts were
    # promoters and which labels existed is in the pre-deploy backup.
    op.create_table(
        "label",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("logo", sa.String(length=200), nullable=True),
        sa.Column("promoter_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("website", sa.String(length=300), nullable=True),
        sa.Column("link_social_1", sa.String(length=300), nullable=True),
        sa.Column("link_social_2", sa.String(length=300), nullable=True),
        sa.Column("contact_email", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(["promoter_id"], ["submitter.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_label_slug", "label", ["slug"], unique=True)
    with op.batch_alter_table("event") as batch:
        batch.add_column(sa.Column("label_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_event_label_id", "label", ["label_id"], ["id"])
        batch.create_index("ix_event_label_id", ["label_id"])
    with op.batch_alter_table("submitter") as batch:
        batch.add_column(
            sa.Column(
                "is_promoter", sa.Boolean(), server_default=sa.text("0"), nullable=False
            )
        )
        batch.add_column(
            sa.Column(
                "notify_label_events",
                sa.Boolean(),
                server_default=sa.text("1"),
                nullable=False,
            )
        )
