"""Band profiles: the page a band edits itself on /bands/<slug>/.

band_member grants an account edit rights on one band; band_profile holds
the band's bio, images, theme and section toggles; band_block its ordered
links, headings, dividers and player embeds. All three start empty.

Revision ID: 0009_band_profiles
Revises: 0008_act_alias_of
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_band_profiles"
down_revision = "0008_act_alias_of"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "band_member",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("act_id", sa.Integer(), nullable=False),
        sa.Column("submitter_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["act_id"],
            ["act.id"],
            name=op.f("fk_band_member_act_id_act"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["submitter_id"],
            ["submitter.id"],
            name=op.f("fk_band_member_submitter_id_submitter"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_band_member")),
    )
    op.create_index(
        "ux_band_member_act_submitter",
        "band_member",
        ["act_id", "submitter_id"],
        unique=True,
    )

    op.create_table(
        "band_profile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("act_id", sa.Integer(), nullable=False),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("logo", sa.String(length=200), nullable=True),
        sa.Column("header_image", sa.String(length=200), nullable=True),
        sa.Column("theme", sa.Text(), nullable=True),
        sa.Column(
            "show_flyer_wall", sa.Boolean(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "show_calendar_feed",
            sa.Boolean(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["act_id"],
            ["act.id"],
            name=op.f("fk_band_profile_act_id_act"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_band_profile")),
    )
    op.create_index("ux_band_profile_act_id", "band_profile", ["act_id"], unique=True)

    op.create_table(
        "band_block",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["band_profile.id"],
            name=op.f("fk_band_block_profile_id_band_profile"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_band_block")),
    )
    op.create_index(
        "ix_band_block_profile_position",
        "band_block",
        ["profile_id", "position"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_band_block_profile_position", table_name="band_block")
    op.drop_table("band_block")
    op.drop_index("ux_band_profile_act_id", table_name="band_profile")
    op.drop_table("band_profile")
    op.drop_index("ux_band_member_act_submitter", table_name="band_member")
    op.drop_table("band_member")
