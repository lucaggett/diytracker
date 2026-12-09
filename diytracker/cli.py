"""Background jobs as one-shot `flask` commands.

Nothing runs in the background inside the web server. Each job is a command
that does one run and exits, started on a schedule by a systemd timer (see
deploy/diytracker-job@.service and the timers next to it):

    flask --app diytracker.app:create_app scrape
    flask --app diytracker.app:create_app stats
    flask --app diytracker.app:create_app suspect-report

Plus `flask init-db` to set up a new database (schema from the migrations in
migrations/, then the genre seed).

systemd never starts a unit that is still running, so a timer can't overlap
its own previous run; the scrape additionally holds a file lock, so a manual
run can't overlap a scheduled one either. A failed run exits non-zero, which
systemd records (`systemctl --failed`, `journalctl -u diytracker-job@scrape`).
"""

import click
from flask import current_app


@click.command("scrape")
def scrape_command():
    """Scrape every source once and stage new events in the queue."""
    from diytracker.services.scraper import run_scrape_now

    started, counts = run_scrape_now(current_app._get_current_object())  # noqa: SLF001
    if not started:
        click.echo("A scrape is already running; nothing to do.")
        return
    if counts is None:
        raise click.ClickException("Scrape failed; see the log for the traceback.")
    click.echo(
        f"Scrape complete: {counts['created']} new, {counts['duplicate']} duplicate, "
        f"{counts['invalid']} invalid, {counts['skipped']} skipped."
    )


@click.command("stats")
def stats_command():
    """Regenerate the cached traffic numbers for the admin dashboard."""
    from diytracker.services.analytics import generate_stats

    if not generate_stats(current_app._get_current_object()):  # noqa: SLF001
        raise click.ClickException("Some stats failed to generate; see the log.")


@click.command("suspect-report")
def suspect_report_command():
    """Mail the suspicious-traffic report, if one is due."""
    from diytracker.services.suspect_report import maybe_send_report, report_due

    app = current_app._get_current_object()  # noqa: SLF001
    if not report_due(app):
        click.echo("No report due.")
        return
    if not maybe_send_report(app):
        raise click.ClickException("Sending the report failed; see the log.")
    click.echo("Report handled.")


@click.command("init-db")
def init_db_command():
    """Create the schema in a new database and seed the genre taxonomy.

    The schema comes from the migrations, so this is `flask db upgrade` plus
    the seed. On an existing database it only applies pending migrations;
    the seed writes nothing once parent genres exist.
    """
    from flask_migrate import upgrade
    from sqlalchemy.exc import IntegrityError

    from diytracker.services.genre_catalog import seed_taxonomy
    from diytracker.services.transaction import unit_of_work

    upgrade()
    try:
        with unit_of_work():
            seed_taxonomy()
    except IntegrityError:
        # Seeded concurrently by another process; theirs won.
        pass
    click.echo("Database is at the latest revision and seeded.")


@click.command("add-redirect")
@click.argument("kind", type=click.Choice(["venue", "event"]))
@click.argument("old_id", type=int)
@click.argument("new_id", type=int)
def add_redirect_command(kind, old_id, new_id):
    """301 /<kind>s/OLD_ID/ to NEW_ID, for pages removed before redirects
    were recorded (e.g. venues merged earlier; see GSC's 404 list).
    """
    from diytracker.models import Event, Venue, db
    from diytracker.services.redirects import record_redirect
    from diytracker.services.transaction import unit_of_work

    model = Venue if kind == "venue" else Event
    if db.session.get(model, old_id) is not None:
        raise click.ClickException(f"{kind} {old_id} still exists; nothing to do.")
    if db.session.get(model, new_id) is None:
        raise click.ClickException(f"{kind} {new_id} doesn't exist.")
    with unit_of_work():
        record_redirect(kind, old_id, new_id)
    click.echo(f"/{kind}s/{old_id}/ now redirects to /{kind}s/{new_id}/.")


def register_commands(app):
    for command in (
        scrape_command,
        stats_command,
        suspect_report_command,
        init_db_command,
        add_redirect_command,
    ):
        app.cli.add_command(command)
