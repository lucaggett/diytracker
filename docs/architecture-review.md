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
- **Foreign keys to `submitter` have no `ondelete`** (`action_log.actor_id`,
  `tag.added_by_id`, `genre.added_by_id`, `event.submitter_id`,
  `label.promoter_id`): with `foreign_keys=ON`, deleting an account that ever
  moderated or added something fails. Decide SET NULL per column.
- **Tag names are unique only by exact case** (`ux_tag_name`); "All ages" and
  "all ages" can both be stored by two concurrent requests. Add a unique index
  on `lower(name)`.
- **No retention** on `event_daily_views`, `action_log`, `skipped_url`.
- **`0004_event_genres` has no `downgrade()`**: `flask db downgrade` past it
  fails with an AttributeError instead of the "restore the backup" message.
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
- **Scraped styles are cut at 200 characters mid-word** (`ingest.py`); the
  fragment becomes a junk unlisted genre on approval.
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
- **Event name is labelled optional but required** (`event_form.html` vs
  `forms.py` `DataRequired`); the flyer reader returns no name for band-only
  flyers, so those submissions fail.
- **Festival end dates aren't validated on the server** (`/submit`, admin
  edit): `is_festival` with no or an earlier `end_date` is accepted.
- **`add_genre` accepts separators and loose duplicates**: "Noise/Grind" can
  never be picked (it splits), "Hip-Hop" next to "Hip Hop" stays at 0 events.
- **JSON-LD performers** (`seo.py`) split inside brackets ("DE)") and use
  `slugify` instead of `canonical_slug`, so aliases get no `url`.
- **`calendar_view` sends `Cache-Control: public`** on nonce-bearing HTML.
- **Queue approve can double-publish** on two concurrent POSTs (no row lock
  around the status check).
- **Bandcamp embed paths allow `..`** (`bands.py` `_BANDCAMP_PATH`).
- **`/api/lineup_match`** (600/h, fuzzy match against the whole directory)
  and `/api/band_names` (no limit) can be CPU-heavy for a logged-in user.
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
- **No lock against concurrent deploys** (`deploy.sh` from CI and
  `deploy_remote.sh` at once); add `flock`. A deploy also migrates while a
  scrape may be running on the old code.
- **Stats panels disagree on day boundaries** (`event_views.py`/`page_views.py`
  local time, `human_traffic.py` Swiss time, `suspect_report.py` UTC).
- **pytest ignores every `DeprecationWarning`**, so APIs going away in 3.15
  won't show up in CI.
- **`bands seed` follows redirects** when fetching avatars (`bands.py`
  `_fetch_seed_image`); the host allowlist only covers the first URL. CLI
  only.
- **goaccess report served from the app origin, CSP-exempt**
  (`admin.analytics_view`): a goaccess escaping bug would be stored XSS in an
  admin session. Serve it sandboxed or from another origin.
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
