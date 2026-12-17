"""Venue profiles: links, description, picture, status and practical facts.

One optional row per venue, kept apart from the venue row that ingest
matches against. Starts empty.

Revision ID: 0013_venue_profiles
Revises: 0012_merge_aliases
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_venue_profiles"
down_revision = "0012_merge_aliases"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "venue_profile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("venue_id", sa.Integer(), nullable=False),
        sa.Column("website", sa.String(length=300), nullable=True),
        sa.Column("link_social_1", sa.String(length=300), nullable=True),
        sa.Column("link_social_2", sa.String(length=300), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image", sa.String(length=200), nullable=True),
        sa.Column("venue_type", sa.String(length=20), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("status_note", sa.String(length=200), nullable=True),
        sa.Column("payment", sa.String(length=20), nullable=True),
        sa.Column("age_limit", sa.String(length=20), nullable=True),
        sa.Column("awareness_team", sa.String(length=20), nullable=True),
        sa.Column("food", sa.String(length=20), nullable=True),
        sa.Column("getting_home", sa.String(length=300), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["venue_id"],
            ["venue.id"],
            name=op.f("fk_venue_profile_venue_id_venue"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_venue_profile")),
    )
    op.create_index(
        "ux_venue_profile_venue_id", "venue_profile", ["venue_id"], unique=True
    )


def downgrade():
    op.drop_index("ux_venue_profile_venue_id", table_name="venue_profile")
    op.drop_table("venue_profile")
