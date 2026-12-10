"""Alembic environment for Flask-Migrate (`flask db ...`).

Two SQLite-specific steps around the template's online run:

- Foreign keys are switched off for the run. Batch mode changes a table by
  creating a copy, moving the rows and dropping the original; with foreign
  keys on (models._sqlite_pragmas turns them on for every connection), that
  drop fails or cascades into the referencing tables.
- `PRAGMA foreign_key_check` runs afterwards and fails the run if anything
  points at a row that no longer exists, so the switch-off can't hide damage.
"""

import logging
from logging.config import fileConfig

from alembic import context
from flask import current_app

config = context.config
fileConfig(config.config_file_name)
logger = logging.getLogger("alembic.env")

target_db = current_app.extensions["migrate"].db
config.set_main_option(
    "sqlalchemy.url",
    target_db.engine.url.render_as_string(hide_password=False).replace("%", "%%"),
)


def run_migrations_offline():
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_db.metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _skip_empty_autogenerate(_context, _revision, directives):
    # `flask db migrate` with no model changes writes no empty revision.
    if (
        getattr(config.cmd_opts, "autogenerate", False)
        and directives[0].upgrade_ops.is_empty()
    ):
        directives[:] = []
        logger.info("No changes in schema detected.")


def run_migrations_online():
    conf_args = current_app.extensions["migrate"].configure_args
    conf_args.setdefault("process_revision_directives", _skip_empty_autogenerate)

    with target_db.engine.connect() as connection:
        sqlite = connection.dialect.name == "sqlite"
        if sqlite:
            # Outside any transaction: SQLite ignores this pragma inside one.
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
        try:
            if sqlite:
                # All-or-nothing on SQLite. Alembic treats SQLite DDL as
                # non-transactional, and pysqlite only opens a transaction
                # before DML, so CREATE/ALTER/DROP each committed on their
                # own: a failing migration (or the foreign key check below,
                # which used to run after the commit) left the database half
                # migrated, and the old code still serving it 500'd. An
                # explicit BEGIN puts the DDL in the transaction too, and
                # SQLite does roll DDL back.
                conf_args.setdefault("transactional_ddl", True)
            context.configure(
                connection=connection,
                target_metadata=target_db.metadata,
                **conf_args,
            )
            with context.begin_transaction():
                if sqlite:
                    connection.exec_driver_sql("BEGIN")
                context.run_migrations()
                if sqlite:
                    # Inside the transaction: raising here rolls back every
                    # revision of this run, including alembic_version.
                    broken = connection.exec_driver_sql(
                        "PRAGMA foreign_key_check"
                    ).fetchall()
                    if broken:
                        raise RuntimeError(
                            f"Foreign key check failed after migrating: {broken[:20]}"
                        )
        finally:
            if sqlite:
                # The connection goes back to the pool; the app expects it on.
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
