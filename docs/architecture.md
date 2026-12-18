# Architecture

The app is built by a factory: `create_app()` in `diytracker/app.py` wires
config, extensions and blueprints and has no import-time side effects (no
`.env` loading, no DB access, no threads). Entrypoints own those decisions:
the root-level `app.py` (gunicorn target `app:app` and the dev server),
the `flask` job commands in `diytracker/cli.py`, and `tests/conftest.py`
(builds a test app from `TestConfig`). To embed the app
elsewhere, pass your own `Config` instance to `create_app()`.

## Layout

```
app.py                   Entry-point shim so gunicorn/systemd keep using
                         `app:app`; the real app lives in diytracker/app.py.

diytracker/              The application package.
  app.py                 Flask app factory: config, extensions, blueprints,
                         and the `flask` job commands.
  cli.py                 Background jobs as one-shot `flask` commands
                         (scrape, stats, suspect-report), run by systemd timers.
  paths.py               Single source of truth for repo-anchored paths
                         (instance/, logs/, static/, templates/, translations/)
                         so nothing depends on the process CWD.
  models.py              SQLAlchemy models: Event, Venue, VenueAccessibility,
                         Submitter, ScrapedEvent, ... Events link to catalog
                         genres through event_genre (EventGenre) and to
                         tags through event_tag (EventTag).
  forms.py               Flask-WTF form definitions.
  utils.py               Shared helpers (canton resolution,
                         ticket URL cleanup, etc.).

  blueprints/
    public.py            Public-facing pages: calendar, venues, accessibility,
                         contact form, sitemap.
    submissions.py       The "submit an event" flow for non-admins, plus the
                         scraped-event approval queue.
    auth.py              Login, logout, invite-token password setup.
    admin.py             Admin dashboard: event/venue editing, Excel export,
                         analytics, weekly calendar image.
    api.py               JSON endpoints: genre/tag/venue lookups,
                         POST /api/ingest.

  services/              Business logic. Services only stage changes in the
                         session; routes, CLI commands and jobs commit, through
                         transaction.unit_of_work(). A service schedules what
                         its change invalidates (caches) with after_commit().
    transaction.py       unit_of_work() and after_commit(): the commit rule.
    events.py            EventData, event_data_from_form(), create/update/
                         delete_event(), upcoming_filter().
    queue_approval.py    Approving (venue and duplicate gates) and rejecting
                         staged events; backs /queue.
    genre_catalog.py     The genre taxonomy: resolve_genres(), seeding, cached
                         lookups, and the admin edits behind /genres.
    tags.py              Event tags: resolve_tags() (typed names -> Tag rows,
                         creating new ones), set_event_tags(), and the
                         add/rename/merge/delete behind /genres#tags.
    scraper.py           Scrape-and-import run + its shared state (scrapers.md).
    i18n.py              Locale selection and URL-locale helpers.
    cache.py             Flask-Caching wrapper (data and non-HTML only).
    contact.py           SMTP for the contact form.
    venue.py             Venue matching, creation, edits, deletion, merging.
    venue_pages.py       Local bands and nearby venues for the venue pages.
    calendars.py         The hand-picked list on /calendars/, and what belongs on it.
    help_tasks.py        The /contribute/ page: tasks, their lists from the data,
                         and storing and mailing the answers.
    cities.py            Which cities get a landing page, and their venues.
    ingest_dedup.py      Fuzzy same-day duplicate matching for everything
                         entering the queue (ingest.md).
    queue_review.py      Triage for staged events the ingest dedup flagged;
                         backs /queue/duplicates.
    uploads.py           Flyer upload handling.
    analytics.py         goaccess-style log report glue.
    human_traffic.py     Admin Traffic panel: human visitors and page views
                         counted from the nginx logs, bots removed.
    calendar_image.py    OG-image generation for calendar pages.
    scrape_events.py     Source-specific scraping (scrapers.md).
    dev_seed.py          Sample data for development (`flask seed-dev`).

scripts/                 Operational tools: eventbot forwarder/importer, i18n
                         extraction, email config checks, etc.
                         Run with `uv run python scripts/<name>.py`.

templates/               Jinja templates. `base_public.html` and
                         `base_backstage.html` are the two layouts; `_partials/`
                         holds shared fragments.

static/                  Tailwind output, fonts, favicon, user-uploaded
                         flyers (under `static/uploads/`, gitignored).

translations/            Babel `.po` files for de / fr / it (English is the
                         source text). `.mo` files are compiled, not
                         committed. `babel.cfg` configures extraction.

instance/                SQLite DB, scrape state (`last_scrape.txt`),
                         cache dir, CSV output. Gitignored.
```

## Request lifecycle

A request hits Flask, `select_locale()` in `diytracker/services/i18n.py`
picks its language, and the matching blueprint handles it.

- **Public pages** take the language from the URL alone: `/fr/...`, `/it/...`,
  `/en/...`, and the bare URL is German. One URL is one page, whatever the
  browser or session prefers. The footer switcher links straight to the other
  versions.
- **Backstage pages** (admin, queue, submit, promoter) have no language in the
  URL. They use the language of the last public page a logged-in user viewed
  (kept in the session), then the browser's `Accept-Language`.

Pages are rendered per request; nothing caches whole HTML pages, so the CSP
nonce in a page always matches its header. Data that's expensive to build
(footer cantons and genres, the archive directory) is memoized, and so are
the sitemap, `.ics` feeds and JSON endpoints; `bust_cache()` clears those on
every write. The calendar also sends `Cache-Control: public, max-age=300` to
anonymous visitors.

## Two clocks

Dates are stored in one of two ways, depending on the column:

- **When a show happens** (`Event.date`, `Event.doors`, `Event.end_date`):
  Swiss wall-clock time without a timezone, exactly as entered. Compare these
  with `datetime.now()`, never with UTC. `Event.date` is midnight of the day;
  the hour is in `Event.doors`. To ask whether a show is over, use
  `upcoming_filter()` or `Event.is_past`, which compare whole days.
- **When something was recorded** (`created_at`, `updated_at`, token
  expiries): UTC without a timezone. Use `utcnow()` from
  `diytracker/models.py`.

Mixing the two puts shows an hour or two off, depending on the season. Feeds
that publish UTC are converted with `to_swiss_local()`, next to the scrapers.

## Background work

Background jobs are separate processes, never threads in the web server.
Each is a `flask` command in `diytracker/cli.py` that does one run and
exits non-zero on failure:

| Command | Timer (in `deploy/`) | What it does |
|---|---|---|
| `scrape` | `diytracker-job@scrape.timer`, every 6 h | `services.scraper.run_scrape_now` |
| `stats` | `diytracker-job@stats.timer`, every 15 min | `services.analytics.generate_stats` |
| `suspect-report` | `diytracker-job@suspect-report.timer`, hourly | mails the report when due |

All three run through the one template unit `deploy/diytracker-job@.service`.
systemd owns the schedule and never overlaps a job with itself; logs go to
`journalctl -u diytracker-job@<name>`. The web workers only read what the
jobs leave in `instance/`: the scrape holds `scrape.lock` while it runs
(so a manual run can't overlap a timed one), writes its progress to
`scrape_progress.json` for the admin dashboard, and records the finish time
in `last_scrape.txt`.
