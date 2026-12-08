"""Event tags: a tag catalog and an event_tag join table.

Tags sit next to genres ("all ages", "benefit", ...). Nothing existing is
converted: both tables start empty.

Revision ID: 0005_event_tags
Revises: 0004_event_genres
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_event_tags"
down_revision = "0004_event_genres"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tag",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("added_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["added_by_id"],
            ["submitter.id"],
            name=op.f("fk_tag_added_by_id_submitter"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag")),
    )
    op.create_index("ux_tag_name", "tag", ["name"], unique=True)
    op.create_table(
        "event_tag",
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("tag_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["event.id"],
            name=op.f("fk_event_tag_event_id_event"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["tag.id"],
            name=op.f("fk_event_tag_tag_id_tag"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id", "tag_id", name=op.f("pk_event_tag")),
    )
    op.create_index(op.f("ix_event_tag_tag_id"), "event_tag", ["tag_id"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_event_tag_tag_id"), table_name="event_tag")
    op.drop_table("event_tag")
    op.drop_index("ux_tag_name", table_name="tag")
    op.drop_table("tag")
