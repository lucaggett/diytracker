"""Background jobs as one-shot `flask` commands.

Nothing runs in the background inside the web server. Each job is a command
that does one run and exits, started on a schedule by a systemd timer (see
deploy/diytracker-job@.service and the timers next to it):

    flask --app diytracker.app:create_app scrape
    flask --app diytracker.app:create_app stats
    flask --app diytracker.app:create_app suspect-report

Plus `flask init-db` to set up a new database (schema from the migrations in
migrations/, then the genre seed), and `flask seed-dev` to fill one with
sample data for development.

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


@click.command("seed-dev")
def seed_dev_command():
    """Fill a fresh development database with invented sample data.

    Run it once, after `flask init-db`. It refuses a database that already
    has accounts or events, and any server with CANONICAL_HOST set.
    """
    from diytracker.services import dev_seed
    from diytracker.services.transaction import unit_of_work

    reason = dev_seed.refusal_reason()
    if reason:
        raise click.ClickException(f"{reason} Nothing was changed.")
    with unit_of_work():
        dev_seed.seed()
    click.echo("Sample data added. Log in at /login with any of these:")
    for email, _rights in dev_seed.ACCOUNTS:
        click.echo(f"  {email}  (password: {dev_seed.DEV_PASSWORD})")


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
@click.option(
    "--fill-logos",
    is_flag=True,
    help="Also give pages seeded before the file's avatar as logo if they "
    "have no logo yet. Nothing else on them changes.",
)
def bands_seed_command(path, overwrite, fill_logos):
    """Pre-fill band pages from a JSON file of researched public links
    (data/band_linktrees.json, band_bandcamps.json, band_pictures.json): bio,
    links and players, and the avatar as logo. Bands that already have a profile are skipped, so it is safe to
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

    if overwrite and fill_logos:
        raise click.UsageError("--overwrite already replaces logos; pick one.")
    entries = json.loads(path.read_text(encoding="utf-8"))["bands"]
    folder = current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
    pages = band_pages()
    created = filled = 0
    for entry in entries:
        slug = entry["slug"]
        act = bands.act_for(slug)
        if act is None or slug not in pages:
            click.echo(f"{slug}: skipped, no band page")
            continue
        existed = bands.profile_for(act) is not None
        if existed and fill_logos:
            with unit_of_work():
                ok, problems = bands.fill_logo(act, entry, folder)
                if ok:
                    record(
                        "band.seed",
                        "act",
                        act.id,
                        actor="cli",
                        detail=f"slug={slug} logo={entry['avatar']}"[:300],
                    )
            filled += ok
            click.echo(
                f"{slug}: logo added"
                if ok
                else f"{slug}: skipped ({'; '.join(problems)})"
            )
            continue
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
    if fill_logos:
        click.echo(f"Added {filled} logos.")


# Approximate USD per million tokens (input, output) for the cost line of
# eval-flyers. Cache writes are counted at 1.25x input, reads at 0.1x.
_FLYER_PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
_MODEL_ALIASES = {
    "opus": "claude-opus-5-5",
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
}


def _usage_cost(model, usage):
    price_in, price_out = _FLYER_PRICES.get(model, (0.0, 0.0))
    if usage is None:
        return 0.0
    tokens_in = (
        (usage.input_tokens or 0)
        + 1.25 * (usage.cache_creation_input_tokens or 0)
        + 0.1 * (usage.cache_read_input_tokens or 0)
    )
    return (tokens_in * price_in + (usage.output_tokens or 0) * price_out) / 1e6


def _score_flyer(event, fields):
    """{field: (ok, expected, got)} for one event, or ok=None when the
    event has nothing to compare against. acts' ok is (precision, recall).
    """
    import re
    from difflib import SequenceMatcher

    from diytracker.services.acts import split_lineup
    from diytracker.services.seo import slugify

    def digits(text):
        return sorted(set(re.findall(r"\d+", text or "")))

    def domain(url):
        url = (url or "").lower().split("://", 1)[-1]
        return url.split("/", 1)[0].removeprefix("www.")

    scores = {}
    expected = event.date.date().isoformat()
    scores["date"] = (fields.get("date") == expected, expected, fields.get("date"))
    expected = event.end_date.isoformat() if event.end_date else None
    scores["end_date"] = (
        fields.get("end_date") == expected,
        expected,
        fields.get("end_date"),
    )
    expected = event.doors.strftime("%H:%M") if event.doors else None
    scores["doors"] = (fields.get("doors") == expected, expected, fields.get("doors"))
    got = fields.get("venue_id") or (fields.get("venue_new") or {}).get("name")
    scores["venue"] = (
        fields.get("venue_id") == event.venue_id,
        f"{event.venue.name} (#{event.venue_id})",
        got,
    )

    want = {slugify(n) for n, _t in split_lineup(event.acts or "")}
    have = {slugify(n) for n, _t in split_lineup(fields.get("acts") or "")}
    if want:
        hits = len(want & have)
        scores["acts"] = (
            (hits / len(have) if have else 0.0, hits / len(want)),
            event.acts,
            fields.get("acts"),
        )
    else:
        scores["acts"] = (None, event.acts, fields.get("acts"))

    want_price = digits(event.ticket_price)
    scores["ticket_price"] = (
        (digits(fields.get("ticket_price")) == want_price) if want_price else None,
        event.ticket_price,
        fields.get("ticket_price"),
    )
    scores["ticket_link"] = (
        domain(fields.get("ticket_link")) == domain(event.ticket_link),
        event.ticket_link,
        fields.get("ticket_link"),
    )
    name, got_name = (event.name or "").casefold(), (fields.get("name") or "")
    scores["name"] = (
        SequenceMatcher(None, name, got_name.casefold()).ratio() >= 0.8
        if got_name
        else None,
        event.name,
        got_name,
    )
    return scores


@click.group("venues")
def venues_group():
    """Venue pages (/venues/<id>/) and their profiles."""


@venues_group.command("seed")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, help="Show what would change; write nothing.")
def venues_seed_command(path, dry_run):
    """Fill in venue pages from a JSON file of researched facts
    (data/venue_profiles.json). Venues are matched by name, city and postcode,
    never by ID. Only blanks are filled: what is stored stays, and is listed
    as "kept" where the file says something else. Accessibility info is only
    added to venues that have none. Safe to run again.
    """
    import json

    from diytracker.models import db
    from diytracker.services.transaction import unit_of_work
    from diytracker.services.venue import fill_venue, resolve_existing_venue
    from diytracker.services.venue_accessibility import (
        accessibility_problems,
        add_researched,
    )
    from diytracker.services.venue_profiles import fill_profile, profile_problems

    entries = json.loads(path.read_text(encoding="utf-8"))["venues"]
    written = 0
    for entry in entries:
        where = f"{entry['name']}, {entry['city']}"
        profile = entry.get("profile", {})
        row = entry.get("venue", {})
        access = entry.get("accessibility")
        problems = profile_problems(profile)
        problems += [
            f"unknown venue field {key!r}"
            for key in row
            if key not in ("address", "plz")
        ]
        if access is not None:
            problems += accessibility_problems(access)
        if problems:
            click.echo(f"{where}: skipped ({'; '.join(problems)})")
            continue
        venue, candidates = resolve_existing_venue(
            entry["name"], entry["city"], entry.get("plz", "")
        )
        if venue is None:
            near = ", ".join(f"#{v.id} {v.name}" for v in candidates[:3])
            click.echo(
                f"{where}: skipped, "
                + (f"unclear: {near}" if near else "no such venue")
            )
            continue
        venue_id = venue.id
        with unit_of_work():
            changes, kept = fill_profile(venue, profile, "cli")
            done = [*fill_venue(venue, row, "cli"), *changes]
            if access is not None and add_researched(venue, access, "cli"):
                done.append("accessibility")
            if dry_run:
                db.session.rollback()
        for field, (stored, offered) in kept.items():
            click.echo(f"{where}: kept {field} {stored!r} (file: {offered!r})")
        if done:
            written += 1
            click.echo(f"{where}: #{venue_id} {', '.join(done)}")
    click.echo(f"{written} venues {'to fill in' if dry_run else 'filled in'}.")


@venues_group.command("geocode")
@click.option("--dry-run", is_flag=True, help="Show what would change; write nothing.")
def venues_geocode_command(dry_run):
    """Look up coordinates for venues that have an address but none yet, in
    the federal address register. Only exact matches are stored; the others
    are listed, to be placed by hand on /admin/venues.
    """
    import time

    import requests

    from diytracker.models import Venue
    from diytracker.services.transaction import unit_of_work
    from diytracker.services.venue import fill_venue
    from diytracker.services.venue_geocode import locate

    venues = [
        venue
        for venue in Venue.query.order_by(Venue.id)
        if (venue.address or "").strip() and not (venue.coords or "").strip()
    ]
    written = 0
    for venue in venues:
        where = f"#{venue.id} {venue.name}, {venue.city} ({venue.address})"
        try:
            found, problem = locate(venue)
        except requests.RequestException as error:
            found, problem = None, f"lookup failed: {type(error).__name__}"
        time.sleep(0.2)  # a free public service; no need to rush it
        if found is None:
            click.echo(f"{where}: {problem}")
            continue
        if not dry_run:
            with unit_of_work():
                fill_venue(venue, found, "cli")
        written += 1
        click.echo(f"{where}: {found['coords']}")
    click.echo(
        f"{written} of {len(venues)} venues {'can be placed' if dry_run else 'placed'}."
    )


@click.command("eval-flyers")
@click.option(
    "--flyers-dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default="diytracker-flyers/uploads",
    show_default=True,
    help="Where the flyer files are (matched by file name).",
)
@click.option("--limit", default=50, show_default=True, help="Events to sample.")
@click.option(
    "--models",
    default="opus,haiku",
    show_default=True,
    help="Comma-separated: opus, sonnet, haiku or full model ids.",
)
@click.option("--seed", default=1, show_default=True, help="Sample seed.")
@click.option("--workers", default=4, show_default=True, help="Parallel requests.")
def eval_flyers_command(flyers_dir, limit, models, seed, workers):
    """Measure flyer reading against published events.

    Reads each sampled event's flyer with every model (the same sample for
    all) and compares the result with what the event says. Costs money:
    roughly 1 cent a flyer on Opus. Writes the mismatches and the raw
    answers to instance/flyer_eval/.
    """
    import csv
    import json
    import random
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime

    from diytracker.models import Event
    from diytracker.services.flyer_extract import (
        prepare_image,
        read_flyer,
        system_prompt,
        to_form_fields,
    )

    api_key = current_app.config.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise click.ClickException(
            "ANTHROPIC_API_KEY is not set (see deploy/.env.example)."
        )
    model_ids = [_MODEL_ALIASES.get(m.strip(), m.strip()) for m in models.split(",")]

    files = {p.name: p for p in flyers_dir.iterdir() if p.is_file()}
    events = [
        e
        for e in Event.query.filter(Event.flyer.isnot(None), Event.flyer != "")
        .order_by(Event.id)
        .all()
        if Path(e.flyer).name in files
    ]
    if not events:
        raise click.ClickException(f"No event's flyer is in {flyers_dir}.")
    rng = random.Random(seed)  # noqa: S311 - a sample, not a secret
    sample = rng.sample(events, min(limit, len(events)))
    click.echo(
        f"{len(sample)} of {len(events)} events with a flyer; models: "
        + ", ".join(model_ids)
    )

    images = {}
    for event in sample:
        try:
            images[event.id] = prepare_image(files[Path(event.flyer).name].read_bytes())
        except ValueError:
            click.echo(f"  event {event.id}: flyer isn't a readable image, skipped")
    sample = [e for e in sample if e.id in images]
    system = system_prompt()

    out_dir = Path(current_app.instance_path) / "flyer_eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    mismatch_path = out_dir / f"{stamp}-mismatches.csv"
    raw_path = out_dir / f"{stamp}-answers.jsonl"
    field_names = [
        "date",
        "end_date",
        "doors",
        "venue",
        "acts",
        "ticket_price",
        "ticket_link",
        "name",
    ]

    with (
        mismatch_path.open("w", newline="", encoding="utf-8") as mf,
        raw_path.open("w", encoding="utf-8") as rf,
    ):
        mismatches = csv.writer(mf)
        mismatches.writerow(["model", "event_id", "flyer", "field", "expected", "got"])
        for model in model_ids:

            def run(event, model=model):
                image, media_type = images[event.id]
                today = (event.created_at or event.date).date()
                return read_flyer(
                    image,
                    media_type,
                    model=model,
                    api_key=api_key,
                    today=today,
                    system=system,
                )

            with ThreadPoolExecutor(max_workers=workers) as pool:
                answers = list(pool.map(run, sample))

            totals = {f: [0, 0] for f in field_names}
            precision = recall = 0.0
            scored_acts = failed = 0
            cost = 0.0
            for event, (flyer, usage) in zip(sample, answers, strict=True):
                cost += _usage_cost(model, usage)
                rf.write(
                    json.dumps(
                        {
                            "model": model,
                            "event_id": event.id,
                            "answer": flyer.model_dump() if flyer else None,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                if flyer is None:
                    failed += 1
                fields = to_form_fields(flyer) if flyer else {}
                for field, (score, want, got) in _score_flyer(event, fields).items():
                    if score is None:
                        continue
                    ok = score
                    if field == "acts":
                        precision += score[0]
                        recall += score[1]
                        scored_acts += 1
                        ok = score == (1.0, 1.0)
                    totals[field][1] += 1
                    if ok:
                        totals[field][0] += 1
                    else:
                        mismatches.writerow(
                            [model, event.id, event.flyer, field, want, got]
                        )

            click.echo(f"\n{model}  (~${cost:.2f}, {failed} not read)")
            for field in field_names:
                right, total = totals[field]
                if total:
                    click.echo(
                        f"  {field:<13} {right:>3}/{total:<3} {right / total:6.0%}"
                    )
            if scored_acts:
                click.echo(
                    f"  acts precision {precision / scored_acts:.0%}, "
                    f"recall {recall / scored_acts:.0%}"
                )
    click.echo(f"\nMismatches: {mismatch_path}\nAnswers:    {raw_path}")


@click.group("cleanup")
def cleanup_group():
    """One-off data clean-ups."""


@cleanup_group.command("data")
@click.option("--dry-run", is_flag=True, help="Show what would change; write nothing.")
def cleanup_data_command(dry_run):
    """Apply the save-time normalisation to rows stored before it existed:
    venue whitespace and bilingual city names, event titles that repeat the
    venue and date, and tracking parameters on ticket/source links.
    """
    from diytracker.models import db
    from diytracker.services.cache import bust_cache
    from diytracker.services.data_cleanup import clean_existing_rows

    report = clean_existing_rows()
    for kind, row_id, attr, old, new in report.changes:
        click.echo(f"{kind} {row_id} {attr}: {old!r} -> {new!r}")
    for venue_id, key, owner in report.collisions:
        click.echo(
            f"SKIPPED venue {venue_id}: would become {key!r}, which venue "
            f"{owner} already is. Merge them in /admin/dedup/venues."
        )
    for venue_id, name in report.missing_plz:
        click.echo(f"NO POSTCODE: venue {venue_id} {name!r}")
    summary = (
        f"{len(report.changes)} change(s), {len(report.collisions)} collision(s), "
        f"{len(report.missing_plz)} venue(s) without a postcode."
    )
    if dry_run:
        db.session.rollback()
        click.echo(f"Dry run, nothing written: {summary}")
        return
    db.session.commit()
    bust_cache()
    click.echo(f"Written: {summary}")


@click.group("flyers")
def flyers_group():
    """Flyer image upkeep."""


@flyers_group.command("backfill")
def flyers_backfill_command():
    """Write the WebP copies (400/800 px) for uploads that predate them.
    Safe to rerun: existing copies are kept.
    """
    from diytracker.paths import ROOT
    from diytracker.services.cache import bust_cache
    from diytracker.services.uploads import (
        ALLOWED_EXTENSIONS,
        UPLOAD_FOLDER,
        write_flyer_variants,
    )

    folder = Path(current_app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER))
    if not folder.is_absolute():
        folder = ROOT / folder
    written = failed = 0
    for path in sorted(folder.iterdir()):
        if path.suffix.lstrip(".").lower() not in ALLOWED_EXTENSIONS:
            continue  # the copies themselves are .webp
        try:
            written += write_flyer_variants(path)
        except Exception as exc:  # noqa: BLE001 - report and go on
            failed += 1
            click.echo(f"FAILED {path.name}: {exc}")
    bust_cache()
    click.echo(f"{written} WebP cop(ies) written, {failed} file(s) failed.")


def register_commands(app):
    for command in (
        scrape_command,
        stats_command,
        suspect_report_command,
        init_db_command,
        seed_dev_command,
        add_redirect_command,
        acts_group,
        bands_group,
        venues_group,
        eval_flyers_command,
        cleanup_group,
        flyers_group,
    ):
        app.cli.add_command(command)
