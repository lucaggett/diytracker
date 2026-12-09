"""act.alias_of: a slug that is another spelling of a band.

This column was first added by editing 0007_acts after that revision had
already run on the server, so the server's act table never got it and
`flask db upgrade` had nothing left to do. 0007_acts is back to what the
server ran; this revision adds the column. A database that ran the edited
0007_acts already has it, so the add is skipped there.

Revision ID: 0008_act_alias_of
Revises: 0007_acts
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_act_alias_of"
down_revision = "0007_acts"
branch_labels = None
depends_on = None


def _has_alias_of():
    columns = sa.inspect(op.get_bind()).get_columns("act")
    return any(column["name"] == "alias_of" for column in columns)


def upgrade():
    if not _has_alias_of():
        op.add_column(
            "act", sa.Column("alias_of", sa.String(length=120), nullable=True)
        )


def downgrade():
    with op.batch_alter_table("act") as batch_op:
        batch_op.drop_column("alias_of")
