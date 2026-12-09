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

from pathlib import Path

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


@click.group("acts")
def acts_group():
    """Band origins: which acts are local and get a /bands/ page."""


@acts_group.command("classify")
def acts_classify_command():
    """Store origins the line-up tags decide ("(CH)", "(DE)") for acts that
    have none yet. Never touches researched or admin decisions.
    """
    from diytracker.services.acts import classify_unrowed_from_tags
    from diytracker.services.cache import bust_cache
    from diytracker.services.transaction import unit_of_work

    with unit_of_work():
        counts = classify_unrowed_from_tags()
    bust_cache()
    click.echo(f"Classified from tags: {counts or 'nothing new'}.")


@acts_group.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def acts_import_command(path):
    """Load researched origins from a CSV (slug,name,origin,place,evidence,
    alias_of). A row with alias_of is another spelling of that band. Admin
    decisions are kept; research and tag rows are overwritten.
    """
    import csv

    from diytracker.services.acts import ORIGINS, set_alias, set_origin
    from diytracker.services.cache import bust_cache
    from diytracker.services.transaction import unit_of_work

    written = kept = 0
    with path.open(newline="", encoding="utf-8") as f, unit_of_work():
        for row in csv.DictReader(f):
            alias_of = (row.get("alias_of") or "").strip()
            if alias_of:
                if alias_of == row["slug"]:
                    raise click.ClickException(f"{row['slug']}: alias of itself")
                stored = set_alias(
                    row["slug"],
                    alias_of,
                    "research",
                    name=row["name"],
                    evidence=row.get("evidence", "")[:300],
                )
            elif row["origin"] not in ORIGINS:
                raise click.ClickException(
                    f"{row['slug']}: unknown origin {row['origin']!r}"
                )
            else:
                stored = set_origin(
                    row["slug"],
                    row["origin"],
                    "research",
                    name=row["name"],
                    place=row.get("place", ""),
                    evidence=row.get("evidence", "")[:300],
                )
            if stored:
                written += 1
            else:
                kept += 1
    bust_cache()
    click.echo(f"Imported {written} origins; kept {kept} admin decisions.")


@acts_group.command("export")
@click.argument("path", type=click.Path(dir_okay=False, path_type=Path))
def acts_export_command(path):
    """Write every stored origin to a CSV, for review or backup."""
    import csv

    from diytracker.models import Act

    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["slug", "name", "origin", "place", "source", "evidence", "alias_of"]
        )
        for act in Act.query.order_by(Act.slug):
            writer.writerow(
                [
                    act.slug,
                    act.name,
                    act.origin,
                    act.place or "",
                    act.source,
                    act.evidence or "",
                    act.alias_of or "",
                ]
            )
    click.echo(f"Wrote {path}.")


@click.group("bands")
def bands_group():
    """Band pages (/bands/<slug>/) and their profiles."""


@bands_group.command("seed")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--overwrite",
    is_flag=True,
    help="Replace the bio, links and logo of pages seeded before. Pages a "
    "band member can edit are still never touched.",
)
def bands_seed_command(path, overwrite):
    """Pre-fill band pages from a JSON file of researched public links
    (data/band_linktrees.json): bio, links and players, and the avatar as
    logo. Bands that already have a profile are skipped, so it is safe to
    run again; --overwrite re-applies the file to pre-filled pages. The pages
    keep inviting the band to take them over.
    """
    import json

    from diytracker.services import bands
    from diytracker.services.acts import band_pages
    from diytracker.services.audit import record
    from diytracker.services.cache import bust_cache
    from diytracker.services.transaction import unit_of_work
    from diytracker.services.uploads import UPLOAD_FOLDER

    entries = json.loads(path.read_text(encoding="utf-8"))["bands"]
    folder = current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
    pages = band_pages()
    created = 0
    for entry in entries:
        slug = entry["slug"]
        act = bands.act_for(slug)
        if act is None or slug not in pages:
            click.echo(f"{slug}: skipped, no band page")
            continue
        existed = bands.profile_for(act) is not None
        with unit_of_work():
            ok, problems = bands.seed_profile(act, entry, folder, overwrite=overwrite)
            if ok:
                record(
                    "band.seed",
                    "act",
                    act.id,
                    actor="cli",
                    detail=(
                        f"slug={slug} source={entry.get('source', '')}"
                        + (" overwrite=1" if existed else "")
                    )[:300],
                )
        if ok:
            created += 1
        note = ("overwritten" if existed else "seeded") if ok else "skipped"
        click.echo(
            f"{slug}: {note}" + (f" ({'; '.join(problems)})" if problems else "")
        )
    bust_cache()
    click.echo(f"Seeded {created} of {len(entries)} band pages.")


def register_commands(app):
    for command in (
        scrape_command,
        stats_command,
        suspect_report_command,
        init_db_command,
        add_redirect_command,
        acts_group,
        bands_group,
    ):
        app.cli.add_command(command)
