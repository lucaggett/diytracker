"""Scrapers: on/off switch, last run, and those built in the browser.

Revision ID: 0019_scrapers
Revises: 0018_drop_unused_tables
Create Date: 2027-01-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0019_scrapers"
down_revision = "0018_drop_unused_tables"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scraper",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=20), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_count", sa.Integer(), nullable=True),
        sa.Column("last_good_count", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("venue_id", sa.Integer(), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("feed_url", sa.String(length=500), nullable=True),
        sa.Column("config", sa.JSON(), server_default="{}", nullable=False),
        sa.ForeignKeyConstraint(
            ["venue_id"],
            ["venue.id"],
            name=op.f("fk_scraper_venue_id_venue"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scraper")),
    )
    op.create_index("ux_scraper_key", "scraper", ["key"], unique=True)


def downgrade():
    op.drop_index("ux_scraper_key", table_name="scraper")
    op.drop_table("scraper")
