"""One scrape-and-import run, and the state other processes can see.

Runs are started outside the web server: `flask scrape` (diytracker/cli.py),
which a systemd timer runs on a schedule (deploy/diytracker-job@.service), and
the admin tool's run_scrape_now(). The web workers only *read* the state
below, so everything shared lives in files under instance/, never in module
globals that only one process would see:

- scrape.lock: flock held for the whole run, so two runs never overlap.
- scrape_progress.json: written as the run advances and removed when it ends;
  the admin dashboard polls it through is_running()/get_progress().
- last_scrape.txt: when the last successful run finished.
"""

import contextlib
import fcntl
import json
import os
import subprocess
from datetime import datetime

from diytracker.models import Event, ScrapedEvent, Scraper, SkippedUrl, db, utcnow
from diytracker.paths import INSTANCE_DIR
from diytracker.services.auto_approval import publish_approved
from diytracker.services.built_scrapers.extract import ConfigError, is_blocked
from diytracker.services.built_scrapers.fetch import WAIT_SECONDS, FetchError
from diytracker.services.built_scrapers.run import collect
from diytracker.services.ingest import ingest_event

LAST_SCRAPE_FILE = INSTANCE_DIR / "last_scrape.txt"
PROGRESS_FILE = INSTANCE_DIR / "scrape_progress.json"
LOCK_FILE = INSTANCE_DIR / "scrape.lock"
# Event listings change a few times a day at most; scraping more often
# than this just re-downloads unchanged sitemaps and pages. The schedule
# itself is the systemd timer's (deploy/diytracker-job@scrape.timer); this is
# only the admin dashboard's fallback for "next scrape" when it can't ask
# systemd.
SCRAPE_INTERVAL_HOURS = 6

# Rows per commit during the import. SQLite holds the write lock for the whole
# of a write transaction, so staging a full run in one go could park it for
# longer than the 15s busy_timeout in models._sqlite_pragmas — and a visitor
# submitting an event in that window got "database is locked" and lost the
# submission. Chunking also makes progress durable: a failure partway through
# keeps what came before instead of discarding the run.
IMPORT_CHUNK_SIZE = 50

# SkippedUrl.reason of events a blocklist dropped; forgotten when it changes.
BLOCKED = "blocklist"

# For one built scraper in a scheduled run: its listing and events' own pages.
BUILT_SECONDS = 600

# This process's view of the run in progress; mirrored to PROGRESS_FILE.
_progress = {}


def get_last_scrape_time():
    try:
        with LAST_SCRAPE_FILE.open() as f:
            return datetime.fromisoformat(f.read().strip())
    except FileNotFoundError, ValueError:
        return None


def set_last_scrape_time(dt):
    LAST_SCRAPE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LAST_SCRAPE_FILE.open("w") as f:
        f.write(dt.isoformat())


SCRAPE_TIMER_UNIT = "diytracker-job@scrape.timer"


def next_scheduled_scrape():
    """When the systemd timer fires next, as local naive datetime, or None
    when that can't be found out (dev machine, tests, timer not installed).
    """
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [  # noqa: S607 - systemctl from PATH, as on any systemd host
                "systemctl",
                "show",
                SCRAPE_TIMER_UNIT,
                "--property=NextElapseUSecRealtime",
                "--value",
                "--timestamp=unix",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        ).stdout.strip()
        return datetime.fromtimestamp(int(out.removeprefix("@")))
    except OSError, subprocess.SubprocessError, ValueError:
        return None


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    return True


def _read_progress():
    try:
        return json.loads(PROGRESS_FILE.read_text())
    except OSError, ValueError:
        return None


def is_running():
    """True while a scrape is running in any process on this machine.

    A run that crashed hard (SIGKILL, OOM) never removes its progress file,
    so the file alone is not enough: the pid recorded in it must be alive.
    """
    progress = _read_progress()
    return bool(progress) and _pid_alive(progress.get("pid", -1))


def get_progress():
    return _read_progress() or {}


def _write_progress():
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROGRESS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_progress))
    # Atomic: a reader sees the old file or the new one, never half of one.
    tmp.replace(PROGRESS_FILE)


def _update_progress(**fields):
    _progress.update(fields)
    _write_progress()


def _start_progress(phase):
    _progress.clear()
    _update_progress(
        pid=os.getpid(),
        total=0,
        processed=0,
        started_at=datetime.now().isoformat(),
        phase=phase,
    )


def _clear_progress():
    _progress.clear()
    PROGRESS_FILE.unlink(missing_ok=True)


@contextlib.contextmanager
def _run_lock():
    """Yield True if this process got the scrape lock, False if a run elsewhere
    holds it. The kernel releases a flock when its holder exits, however it
    exits, so a crashed run never leaves the lock stuck.
    """
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def _get_known_urls():
    scraped_urls = {
        r.url for r in ScrapedEvent.query.with_entities(ScrapedEvent.url).all() if r.url
    }
    event_urls = {
        r.source_url
        for r in Event.query.with_entities(Event.source_url)
        .filter(Event.source_url.isnot(None))
        .all()
    }
    skipped_urls = {r.url for r in SkippedUrl.query.with_entities(SkippedUrl.url).all()}
    return scraped_urls | event_urls | skipped_urls


# SkippedUrl.url is a unique String(300).
_SKIPPED_URL_MAX = 300


def _record_skipped(url, source, reason, seen):
    """Remember a rejected URL so later runs don't re-fetch it.

    *seen* holds every URL already in skipped_url plus those added this run.
    Listing sources are not filtered by known URLs (a venue may print one
    programme URL for every row), so the same invalid row comes back on every
    run; adding it a second time broke the unique constraint at the next
    autoflush and failed the whole import, run after run. A URL too long for
    the column is not recorded at all: stored truncated it would never match
    again anyway.
    """
    if not url or url in seen or len(url) > _SKIPPED_URL_MAX:
        return
    seen.add(url)
    db.session.add(
        SkippedUrl(url=url, source=source, reason=(reason or "")[:200] or None)
    )


def _record_outcomes(outcomes):
    """Stage how each source's run went: {key: (events found, error or None)}."""
    rows = {row.key: row for row in Scraper.query}
    for key, (count, error) in outcomes.items():
        row = rows.get(key)
        if row is None:
            if key.startswith(Scraper.BUILT_PREFIX):
                continue  # deleted during the run
            row = Scraper(key=key, kind="code", enabled=True)
            db.session.add(row)
        row.last_run_at = utcnow()
        row.last_error = error[:300] if error else None
        if not error:
            row.last_count = count
            row.last_good_count = count or row.last_good_count


def _read_built(app, scraper, known_urls, seconds):
    """(rows, outcome) of one scraper built in the browser. Never raises: one
    odd page must not stop the other sources.
    """
    key = scraper.key
    try:
        rows, count = collect(scraper, known_urls, seconds)
    except (FetchError, ConfigError) as exc:
        return [], (0, str(exc))
    except Exception as exc:
        app.logger.exception(f"Scrape: {key} failed")
        return [], (0, _failure(exc))
    return rows, (count, None)


def _failure(exc):
    return f"{type(exc).__name__}: {exc}"


def _import_rows(app, events):
    """Stage *events* in the queue, committing in chunks; returns the counts."""
    counts = {"created": 0, "duplicate": 0, "invalid": 0, "skipped": 0}
    staged = 0
    skipped_seen = {r.url for r in SkippedUrl.query.with_entities(SkippedUrl.url).all()}
    # Built scrapers apply theirs while reading (built_scrapers/run.py).
    blocklists = {s.key: s.config for s in Scraper.query.filter_by(kind="code")}
    for row in events:
        if is_blocked(row, blocklists.get(row.get("source"), {})):
            _record_skipped(row.get("url"), row["source"], BLOCKED, skipped_seen)
            counts["skipped"] += 1
            continue
        raw_styles = row.get("styles") or ""
        # petzi sitemap mixes concerts with theatre/workshop/club-night
        # rows; the raw 'concert' token is the only signal, so filter
        # on it before ingest's genre cleanup strips the token.
        if row.get("source") == "petzi" and "concert" not in raw_styles.lower():
            _record_skipped(row.get("url"), "petzi", "not a concert", skipped_seen)
            counts["skipped"] += 1
            continue
        # ingest_event only stages: this job is the entry point and
        # commits in chunks below. In-batch url dupes are still
        # caught because ingest's dedup queries autoflush.
        # Guarded per row for the same reason the parsers above are:
        # one unexpected payload must not cost every row staged
        # before it, which is what an escape to the outer handler
        # (skipping the commit) used to do.
        try:
            result = ingest_event(row)
        except Exception:
            app.logger.exception(
                f"Scrape: ingest failed for {row.get('source')} "
                f"{row.get('url') or row.get('title')!r}"
            )
            counts["invalid"] += 1
            # A failed flush leaves the session unusable: without a
            # rollback every later row raised PendingRollbackError
            # and the final commit failed the run. Rows staged since
            # the last chunk commit go with it; SQLite savepoints are
            # not reliable under pysqlite's default transaction mode.
            if not db.session.is_active:
                db.session.rollback()
                skipped_seen = {
                    r.url for r in SkippedUrl.query.with_entities(SkippedUrl.url)
                }
                app.logger.warning(
                    "Scrape: session rolled back after the failure "
                    "above; rows staged since the last commit are lost"
                )
            continue
        counts[result.status] += 1
        if result.status == "invalid":
            _record_skipped(
                row.get("url"),
                row.get("source"),
                f"invalid: {result.reason}",
                skipped_seen,
            )
            app.logger.warning(
                f"Scrape: dropped invalid row {row.get('url')}: {result.reason}"
            )
        staged += 1
        if staged % IMPORT_CHUNK_SIZE == 0:
            db.session.commit()
    db.session.commit()
    return counts


def _scrape_and_import(app):
    """Run one scrape+import. Returns the ingest counts, or None if the run
    failed (the exception is logged, never raised: `flask scrape`
    turns None into a non-zero exit).
    """
    counts = None
    try:
        from diytracker.services.scrape_events import (
            configure_logging,
            get_petzi_event_urls,
            get_sitemap_event_urls,
            parse_metalgigs_event,
            parse_petzi_event,
        )
        from diytracker.services.venue_sources import get_sources

        # Handlers attach lazily so merely importing the parsers (as the web
        # workers do) never opens logs/scrape_events.log; an actual scrape
        # run should still be captured there.
        configure_logging()

        _start_progress("Fetching sitemaps")

        with app.app_context():
            known_urls = _get_known_urls()
            switched_off = {
                key
                for (key,) in Scraper.query.with_entities(Scraper.key).filter_by(
                    enabled=False
                )
            }
        sources = [s for s in get_sources() if s.key not in switched_off]
        outcomes = {}

        mg_urls = petzi_urls = []
        if "metalgigs" not in switched_off:
            mg_urls = get_sitemap_event_urls(
                "https://metalgigs.ch/sitemap.xml",
                "/konzerte/",
                sub_sitemap_hints=["concert"],
            )
            outcomes["metalgigs"] = (len(mg_urls), None)
        if "petzi" not in switched_off:
            petzi_urls = (
                get_sitemap_event_urls(
                    "https://www.petzi.ch/en/sitemap.xml", "/en/events/"
                )
                or get_petzi_event_urls()
            )
            outcomes["petzi"] = (len(petzi_urls), None)
        all_urls = [
            ("metalgigs", url, parse_metalgigs_event)
            for url in mg_urls
            if url not in known_urls
        ] + [
            ("petzi", url, parse_petzi_event)
            for url in petzi_urls
            if url not in known_urls
        ]

        # Venue sources that need one request per event join the same list, so
        # the URL dedup above applies to them too.
        for source in sources:
            if source.is_listing:
                continue
            try:
                discovered = source.discover() or []
            except Exception as exc:
                app.logger.exception(f"Scrape: discovery failed for {source.key}")
                outcomes[source.key] = (0, _failure(exc))
                continue
            outcomes[source.key] = (len(discovered), None)
            all_urls += [
                (source.key, url, source.parser)
                for url in discovered
                if url not in known_urls
            ]

        app.logger.info(
            f"Scrape: {len(mg_urls) + len(petzi_urls)} total URLs, {len(all_urls)} new after dedup"
        )
        _update_progress(total=len(all_urls), phase="Scraping events")

        events = []
        for source_key, url, parser in all_urls:
            # Per-URL, like the listing sources below: an unguarded parser
            # unwound to the outer handler and took the entire run with it —
            # including every listing source that had not run yet — because
            # one event page had markup its parser didn't expect.
            try:
                parsed = parser(url)
            except Exception as exc:
                app.logger.exception(f"Scrape: {source_key} failed to parse {url}")
                outcomes[source_key] = (0, f"{_failure(exc)} ({url})")
                parsed = None
            if parsed:
                events.append(parsed)
            _update_progress(processed=_progress["processed"] + 1)

        # Listing sources: one request each returns the whole programme, so
        # they run outside the URL loop. A venue that throws or returns
        # nothing is logged by name and does not stop the others — with
        # dozens of sources, a single broken site must not cost the whole run.
        _update_progress(phase="Scraping venue listings")
        for source in sources:
            if not source.is_listing:
                continue
            try:
                rows = source.fetcher() or []
            except Exception as exc:
                app.logger.exception(f"Scrape: {source.key} failed")
                outcomes[source.key] = (0, _failure(exc))
                continue
            outcomes[source.key] = (len(rows), None)
            if not rows:
                app.logger.warning(f"Scrape: {source.key} returned no events")
            else:
                app.logger.info(f"Scrape: {source.key} returned {len(rows)} events")
            events += rows

        # Venue identity comes from the registry, not from whatever the site
        # prints, so ingest matches the venue row that already exists instead
        # of creating a near-duplicate next to it.
        venue_fields = {s.key: s.venue.as_fields() for s in sources}
        for row in events:
            fields = venue_fields.get(row.get("source"))
            if fields:
                row.update(fields)

        with app.app_context():
            for scraper in Scraper.query.filter(
                Scraper.enabled, Scraper.kind != "code"
            ).all():
                rows, outcome = _read_built(app, scraper, known_urls, BUILT_SECONDS)
                outcomes[scraper.key] = outcome
                events += rows

        _update_progress(phase="Importing to database")
        with app.app_context():
            _record_outcomes(outcomes)
            db.session.commit()
            counts = _import_rows(app, events)
            app.logger.info(
                f"Scrape complete: {counts['created']} new, "
                f"{counts['duplicate']} duplicate, {counts['invalid']} invalid, "
                f"{counts['skipped']} skipped (non-concert or blocklist)"
            )
            published = publish_approved()
            if published:
                app.logger.info(f"Auto-approval: {published} shows published")
        set_last_scrape_time(datetime.now())
    except Exception:
        app.logger.exception("Scrape failed")
        counts = None
    finally:
        _clear_progress()
    return counts


def run_scrape_now(app):
    """Run one scrape synchronously: `flask scrape` and the admin tool's
    trigger.

    Returns (started, counts): started is False when another run (any
    process) already holds the scrape lock, counts is None when the run
    itself failed.
    """
    with _run_lock() as acquired:
        if not acquired:
            return False, None
        return True, _scrape_and_import(app)


def run_built_now(app, scraper):
    """Run one built scraper while someone waits. Returns (started, counts) as
    run_scrape_now() does; the reason for a failure is scraper.last_error.
    """
    with _run_lock() as acquired:
        if not acquired:
            return False, None
        rows, outcome = _read_built(app, scraper, _get_known_urls(), WAIT_SECONDS)
        _record_outcomes({scraper.key: outcome})
        db.session.commit()
        return True, None if outcome[1] else _import_rows(app, rows)
