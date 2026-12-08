import threading
import time as time_module
from datetime import datetime

from diytracker.models import Event, ScrapedEvent, SkippedUrl, db
from diytracker.paths import INSTANCE_DIR
from diytracker.services.ingest import ingest_event

LAST_SCRAPE_FILE = INSTANCE_DIR / "last_scrape.txt"
# Event listings change a few times a day at most; scraping more often
# than this just re-downloads unchanged sitemaps and pages.
SCRAPE_INTERVAL_HOURS = 6

# Rows per commit during the import. SQLite holds the write lock for the whole
# of a write transaction, so staging a full run in one go could park it for
# longer than the 15s busy_timeout in models._sqlite_pragmas — and a visitor
# submitting an event in that window got "database is locked" and lost the
# submission. Chunking also makes progress durable: a failure partway through
# keeps what came before instead of discarding the run.
IMPORT_CHUNK_SIZE = 50

_scrape_lock = threading.Lock()
_scrape_running = False
_scrape_progress = {"total": 0, "processed": 0, "started_at": None, "phase": ""}


def get_last_scrape_time():
    try:
        with LAST_SCRAPE_FILE.open() as f:
            return datetime.fromisoformat(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def set_last_scrape_time(dt):
    LAST_SCRAPE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LAST_SCRAPE_FILE.open("w") as f:
        f.write(dt.isoformat())


def is_running():
    return _scrape_running


def get_progress():
    return dict(_scrape_progress)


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


def _record_skipped(url, source, reason):
    """Remember a rejected URL so later runs don't re-fetch it."""
    if not url:
        return
    db.session.add(
        SkippedUrl(url=url[:300], source=source, reason=(reason or "")[:200] or None)
    )


def _scrape_and_import(app):
    """Run one scrape+import. Returns the ingest counts, or None if the run
    failed (the exception is logged, never raised — the scheduler thread must
    survive a bad run).
    """
    global _scrape_running, _scrape_progress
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

        _scrape_progress = {
            "total": 0,
            "processed": 0,
            "started_at": datetime.now().isoformat(),
            "phase": "Fetching sitemaps",
        }

        mg_urls = get_sitemap_event_urls(
            "https://metalgigs.ch/sitemap.xml",
            "/konzerte/",
            sub_sitemap_hints=["concert"],
        )
        petzi_urls = get_sitemap_event_urls(
            "https://www.petzi.ch/en/sitemap.xml", "/en/events/"
        )
        if not petzi_urls:
            petzi_urls = get_petzi_event_urls()

        with app.app_context():
            known_urls = _get_known_urls()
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
        for source in get_sources():
            if source.is_listing:
                continue
            try:
                discovered = source.discover() or []
            except Exception:
                app.logger.exception(f"Scrape: discovery failed for {source.key}")
                continue
            all_urls += [
                (source.key, url, source.parser)
                for url in discovered
                if url not in known_urls
            ]

        app.logger.info(
            f"Scrape: {len(mg_urls) + len(petzi_urls)} total URLs, {len(all_urls)} new after dedup"
        )
        _scrape_progress["total"] = len(all_urls)
        _scrape_progress["phase"] = "Scraping events"

        events = []
        for source_key, url, parser in all_urls:
            # Per-URL, like the listing sources below: an unguarded parser
            # unwound to the outer handler and took the entire run with it —
            # including every listing source that had not run yet — because
            # one event page had markup its parser didn't expect.
            try:
                parsed = parser(url)
            except Exception:
                app.logger.exception(f"Scrape: {source_key} failed to parse {url}")
                parsed = None
            if parsed:
                events.append(parsed)
            _scrape_progress["processed"] += 1

        # Listing sources: one request each returns the whole programme, so
        # they run outside the URL loop. A venue that throws or returns
        # nothing is logged by name and does not stop the others — with
        # nineteen sources, a single broken site must not cost the whole run.
        _scrape_progress["phase"] = "Scraping venue listings"
        for source in get_sources():
            if not source.is_listing:
                continue
            try:
                rows = source.fetcher() or []
            except Exception:
                app.logger.exception(f"Scrape: {source.key} failed")
                continue
            if not rows:
                app.logger.warning(f"Scrape: {source.key} returned no events")
            else:
                app.logger.info(f"Scrape: {source.key} returned {len(rows)} events")
            events += rows

        # Venue identity comes from the registry, not from whatever the site
        # prints, so ingest matches the venue row that already exists instead
        # of creating a near-duplicate next to it.
        venue_fields = {s.key: s.venue.as_fields() for s in get_sources()}
        for row in events:
            fields = venue_fields.get(row.get("source"))
            if fields:
                row.update(fields)

        _scrape_progress["phase"] = "Importing to database"
        with app.app_context():
            counts = {"created": 0, "duplicate": 0, "invalid": 0, "skipped": 0}
            staged = 0
            for row in events:
                raw_styles = row.get("styles") or ""
                # petzi sitemap mixes concerts with theatre/workshop/club-night
                # rows; the raw 'concert' token is the only signal, so filter
                # on it before ingest's genre cleanup strips the token.
                if row.get("source") == "petzi" and "concert" not in raw_styles.lower():
                    _record_skipped(row.get("url"), "petzi", "not a concert")
                    counts["skipped"] += 1
                    continue
                # commit=False: batch commit below; in-batch url dupes are
                # still caught because ingest's dedup queries autoflush.
                # Guarded per row for the same reason the parsers above are:
                # one unexpected payload must not cost every row staged
                # before it, which is what an escape to the outer handler
                # (skipping the commit) used to do.
                try:
                    result = ingest_event(row, commit=False)
                except Exception:
                    app.logger.exception(
                        f"Scrape: ingest failed for {row.get('source')} "
                        f"{row.get('url') or row.get('title')!r}"
                    )
                    counts["invalid"] += 1
                    continue
                counts[result.status] += 1
                if result.status == "invalid":
                    _record_skipped(
                        row.get("url"), row.get("source"), f"invalid: {result.reason}"
                    )
                    app.logger.warning(
                        f"Scrape: dropped invalid row {row.get('url')}: {result.reason}"
                    )
                staged += 1
                if staged % IMPORT_CHUNK_SIZE == 0:
                    db.session.commit()
            db.session.commit()
            app.logger.info(
                f"Scrape complete: {counts['created']} new, "
                f"{counts['duplicate']} duplicate, {counts['invalid']} invalid, "
                f"{counts['skipped']} skipped (non-concert)"
            )
        set_last_scrape_time(datetime.now())
    except Exception:
        app.logger.exception("Scrape failed")
        counts = None
    finally:
        with _scrape_lock:
            _scrape_running = False
    return counts


def run_scrape_now(app):
    """Run one scrape synchronously, on demand (the admin tool's trigger).

    Returns (started, counts): started is False when this process is already
    scraping, counts is None when the run itself failed.

    The lock is a module global, so it only knows about *this* process. The
    admin tool runs in its own interpreter and therefore cannot see a scrape
    already running inside a gunicorn worker; the two can overlap. That costs
    duplicate fetching, not duplicate data — ingest dedups on URL and the
    known-URL set is read at the start of each run.
    """
    global _scrape_running
    with _scrape_lock:
        if _scrape_running:
            return False, None
        _scrape_running = True
    try:
        return True, _scrape_and_import(app)
    finally:
        # _scrape_and_import clears the flag itself on every path it controls;
        # this covers the one it doesn't — blowing up before its own try —
        # which would otherwise leave the process permanently "busy" and the
        # trigger dead until restart.
        with _scrape_lock:
            _scrape_running = False


# How long the scheduler backs off when a manual run is already in progress,
# or after an unexpected error in its own loop.
SCHEDULER_RETRY_SECONDS = 300


def _scheduler_tick(app):
    """One scheduler step. Returns how many seconds to sleep before the next.

    Never sleeps itself, and never while holding _scrape_lock: a sleep inside
    the lock used to block run_scrape_now and the end-of-run flag reset in
    _scrape_and_import for the whole back-off.
    """
    global _scrape_running
    last = get_last_scrape_time()
    if last is not None:
        elapsed = (datetime.now() - last).total_seconds()
        wait = SCRAPE_INTERVAL_HOURS * 3600 - elapsed
        if wait > 0:
            return wait
    with _scrape_lock:
        if _scrape_running:
            return SCHEDULER_RETRY_SECONDS
        _scrape_running = True
    _scrape_and_import(app)
    return SCRAPE_INTERVAL_HOURS * 3600


def _auto_scheduler(app):
    while True:
        # The daemon thread is the only thing that ever schedules a scrape;
        # an exception escaping here would end it silently until the next
        # restart, so every failure is logged and retried.
        try:
            wait = _scheduler_tick(app)
        except Exception:
            app.logger.exception("Scrape scheduler tick failed")
            wait = SCHEDULER_RETRY_SECONDS
        time_module.sleep(wait)


def start_auto_scheduler(app):
    thread = threading.Thread(
        target=_auto_scheduler, args=(app,), daemon=True, name="scrape-scheduler"
    )
    thread.start()
    return thread
