"""genre_alias / tag_alias: remember merged-away names.

Merging genre or tag A into B deleted A and kept no record of it, so the next
scrape or submission spelling it A re-created it. A merge now leaves an alias
row that resolution consults after the catalog.

Revision ID: 0012_merge_aliases
Revises: 0011_submitter_can_submit
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_merge_aliases"
down_revision = "0011_submitter_can_submit"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "genre_alias",
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("genre_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["genre_id"],
            ["genre.id"],
            name=op.f("fk_genre_alias_genre_id_genre"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_genre_alias")),
    )
    op.create_table(
        "tag_alias",
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("tag_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["tag.id"],
            name=op.f("fk_tag_alias_tag_id_tag"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_tag_alias")),
    )


def downgrade():
    op.drop_table("tag_alias")
    op.drop_table("genre_alias")
