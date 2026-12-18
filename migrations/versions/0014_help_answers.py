"""Answers sent through the /contribute/ page.

Revision ID: 0014_help_answers
Revises: 0013_venue_profiles
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_help_answers"
down_revision = "0013_venue_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "help_answer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("task", sa.String(length=40), nullable=False),
        sa.Column("item", sa.String(length=200), nullable=True),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("link", sa.String(length=300), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("locale", sa.String(length=5), nullable=False),
        sa.Column("done_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_help_answer")),
    )
    op.create_index("ix_help_answer_done_at", "help_answer", ["done_at"], unique=False)


def downgrade():
    op.drop_index("ix_help_answer_done_at", table_name="help_answer")
    op.drop_table("help_answer")
