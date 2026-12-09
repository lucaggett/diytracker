# diytracker: open architecture debt

What's left from the architecture and "hacks" reviews of 2026-12-08. The
resolved items (Alembic, the event-genre join table, locale from the URL,
data-level caching with CSP enforced, the `.po`-as-source i18n pipeline,
background jobs as systemd timers, the services/commit rule, and the P0 bugs)
are gone from this list. The full original review is in git history
(`git log -- docs/architecture-review.md`), and what changed is in
`CHANGELOG.md`.

Each item is independent. Fix it with a regression test, and keep
`uv run pytest` and `uv run ruff check .` green.

## Data and schema
- **Scrape suspects are never pruned.** `scrape_suspect` was 45% of the
  database (43k rows, mostly two-request IPs over `FLAG_THRESHOLD`). Add a
  retention command on the job timer and a minimum request count before a row
  is stored.
- **Empty strings stand in for NULL** (`venue.coords`, `venue.canton`,
  `venue.plz`, `event.ticket_price`). Fix with a data migration.
- **Venue names with trailing spaces** (`Kaschemme `, `Sedel `, …). The
  scrapers' `VenueIdentity` entries copy them byte for byte
  (`services/venue_sources.py`). Strip them in a migration, normalize on
  write, and match identities on the normalized name.
- **Structured data stored as strings:**
  - `Venue.coords` is `"lat,lon"` text; it should be `lat`/`lon` floats.
  - `Event.ticket_price` is free text, parsed back into a number in `seo.py`
    and `db_stats.py`. Add `price_kind` + `price_chf` next to the display
    text.
  - `ScrapedEvent.review_reason` is a `"; "`-joined list capped at 300
    characters. Compute it when needed.
  - `ScrapeSuspect.signals`/`sample_paths` hold JSON in Text columns; use
    `db.JSON`.
  - Sentinels: `"Unknown venue"` placeholder rows (`venue.PLACEHOLDER_VENUE_NAME`).
- **Value sets as bare strings.** `Event.status`, the `VenueAccessibility`
  value sets, `ActionLog.action` and `PageText.kind` have no single source.
  Introduce `StrEnum`s, derive form choices, JSON-LD and ICS mappings from
  them, and add CHECK constraints. (`events.EVENT_STATUSES` exists but
  nothing reads it yet.)
- `ingest._MAX_LEN` duplicates the `ScrapedEvent` column lengths. Read them
  from `__table__`.

## Services and module boundaries
- **Still committing outside `unit_of_work`:** the label routes
  (`promoter.py`, to become `services/labels.py` mutations), auth, promoter
  claims, page texts, clearing scrape suspects, and the view/suspect
  counters. No `IntegrityError` handling exists yet for the check-then-insert
  races (label name/slug, genre name).
- **Still in routes:** the Excel export (`admin.py`), sitemap queries and ICS
  filter building (`public.py`).
- **Request middleware lives in `services/`** (`auth` decorators, `i18n`,
  `abuse`, `scrape_detection`, `limits`, `security`, `seo`). Move it to a
  `diytracker/web/` package.
- **Import cycles:** `analytics` ↔ `human_traffic`/`event_views`/`page_views`,
  and `venue_parsers` ↔ `venue_sources`.
- **`utils.py`** is mostly canton/geo data. Move it to a `geo` module with
  `services/cantons.py`, and move `clean_ticket_url` (which hard-codes
  metalgigs) into ingest.
- **Traffic analysis parses the nginx logs in several places,** each with
  its own bot filter (`event_views`, `human_traffic`, `scrape_detection`, and
  the 270-line awk in `deploy/traffic_audit.sh`). Write one `logparse` module
  with a single `is_bot()`.
- `queue_review.discard`/`unflag` still default to `actor="tui"`, and the
  `audit.py` docstring still mentions the old in-repo TUI.

## Scrapers
- metalgigs and petzi are hard-coded in `services/scraper.py`, outside the
  `VENUE_SOURCES` registry. Generalize into one `Source` protocol.
- Fetching and parsing are mixed, so tests monkeypatch the network. Have the
  runner fetch and the parsers take text.
- Rows are untyped dicts. Use a `ScrapedRow` dataclass.
- Date parsing is spread over many `strptime` sites, and `GERMAN_MONTHS` is
  defined more than once.
- There are no fixture tests for `ruempeltum`, `garedelion` or `safaribar`.
- `services/scrape_events.py` still carries a CLI `main()`. Move it to
  `scripts/`.

## Web, forms and templates
- `DeleteEventForm`, `DeleteScrapedEventForm`, `DeleteLabelForm` and similar
  empty forms repeat what global `CSRFProtect` already does. Use
  `csrf_token()` in templates.
- `admin.py` checks `back.startswith("/genres")` by hand. Reuse
  `safe_redirect_target`.
- `genre_orphans` (`admin.py`) was a one-off migration aid. Remove it once
  it's no longer needed.
- The card `data-tags="canton:..,genre:a;b"` text format
  (`_partials/event_cards.html`, parsed in `calendar.html`) breaks on values
  containing `,` `:` or `;`. Use JSON attributes.
- `static/js/event_form.js` hard-codes `fetch('/get_genres')`; use the
  injected config.
- Inline JS in `calendar.html`, `map.html` and `admin.html` should move to
  `static/js`. Also: one pagination macro and one bar-chart macro instead of
  copies.
- `Model.query.get_or_404` and the legacy `Query` API (about 10 call sites)
  should move to `db.get_or_404` / `select()`. Then stop filtering every
  `DeprecationWarning` in `pyproject.toml`.

## Tests
- Freeze the clock: many `datetime.now()`/`date.today()` uses (including
  `conftest.make_event`) can flake around midnight.
- Add a `make_scraped` factory; `ScrapedEvent` is built by hand in several
  files.
- Use a session-scoped app fixture with a rolled-back transaction per test,
  instead of rebuilding the schema for every test.
- Untested: the venue-listing → ingest end-to-end path, and parts of
  `api.py`.

## Ops
- Seven scripts add the repo to `sys.path` because `package = false`. Make
  the project a package, and turn `merge_duplicate_venues.py` and
  `import_eventbot.py` into `flask` commands with smoke tests.
- CI auto-commits formatting fixes to main. Gate on `ruff format --check`
  plus a pre-commit hook instead.
- `static/css/output.css` is committed; CI rebuilds and commits it on `main`
  (the `autofix` job). Building it at deploy time would remove the bot
  commit but needs Node on the server.
- Tailwind v4 still loads a v3 `tailwind.config.js` through `@config`. Move
  the theme to `@theme`.
- `deploy.sh` patches `PATH` to find `uv`, and the MOTD script reads
  `gunicorn_conf.py` with `sed`.
- `services/analytics.py` reads `os.environ` outside `config.py`.
