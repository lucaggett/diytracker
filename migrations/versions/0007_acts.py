"""Acts: the stored origin of each band from the line-ups.

Only local acts (Switzerland, Liechtenstein, border region) get a
/bands/<slug>/ page; this table records which ones are. It starts empty:
`flask acts import data/act_origins.csv` loads the researched list and
`flask acts classify` adds what the line-up tags decide.

Revision ID: 0007_acts
Revises: 0006_url_redirects
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_acts"
down_revision = "0006_url_redirects"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "act",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("origin", sa.String(length=10), nullable=False),
        sa.Column("place", sa.String(length=100), nullable=True),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("evidence", sa.String(length=300), nullable=True),
        sa.Column("alias_of", sa.String(length=120), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_act")),
    )
    op.create_index("ux_act_slug", "act", ["slug"], unique=True)


def downgrade():
    op.drop_index("ux_act_slug", table_name="act")
    op.drop_table("act")
