# diytracker

[![CI](https://github.com/lucaggett/diytracker/actions/workflows/ci.yml/badge.svg)](https://github.com/lucaggett/diytracker/actions/workflows/ci.yml)
[![Coverage](https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/badge.svg)](https://github.com/lucaggett/diytracker/tree/python-coverage-comment-action-data)
[![Ruff](https://img.shields.io/badge/style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Last commit](https://img.shields.io/github/last-commit/lucaggett/diytracker)](https://github.com/lucaggett/diytracker/commits/main)

A Flask web app that aggregates DIY / underground concert listings in
Switzerland. Events come in two ways:

1. User submissions: invited users (there is no public signup) fill
   out a form and the event goes live immediately.
2. Scrapers: a job run by a systemd timer pulls event pages from
   external sites (currently `metalgigs.ch` and `petzi.ch`), parses
   them, and stores them as `ScrapedEvent` rows so an admin can
   convert them into real `Event` rows.

Events carry genres (from a curated catalog) and free-form tags. The app
also tracks per-venue accessibility info and is translated into
DE / EN / FR / IT via Flask-Babel.

## Running it yourself

### Prerequisites

- [uv](https://docs.astral.sh/uv/) (manages Python + dependencies)
- Node.js, only to rebuild Tailwind CSS. Not needed if you keep the
  prebuilt `static/css/output.css`.

### Setup

```bash
git clone <this-repo> diytracker
cd diytracker

# Creates .venv and installs the locked dependencies from uv.lock.
# uv will fetch the pinned Python version automatically if needed.
uv sync

# Compile the translations (also after every pull that changes a .po file;
# the app logs a warning at startup when one is out of date)
uv run pybabel compile -d translations -D messages

# Tailwind (only needed if you edit templates or tailwind.config.js)
npm install
npx @tailwindcss/cli -i ./static/css/styles.css -o ./static/css/output.css --minify --watch
```

> uv does not activate the venv. Run project commands through `uv run`
> (e.g. `uv run python app.py`). A bare `gunicorn` or `python` will not
> see the project's dependencies.

### Environment

```bash
cp .env.example .env
```

then fill in at least `SECRET_KEY`. Every variable is documented in
[`.env.example`](.env.example); environment reading lives in one place,
`Config.from_env()` in `diytracker/config.py`.

Nothing runs in the background inside the web server. The scraper, the
traffic stats and the suspect report are one-shot `flask` commands (see
"Background work"); in production systemd timers run them, and in dev you
run them by hand when you need them:

```bash
uv run flask --app diytracker.app:create_app scrape
uv run flask --app diytracker.app:create_app stats
```

The SQLite database (`instance/events.db`) is created by the migrations.
Set up a new one, schema plus the genre seed, with:

```bash
uv run flask --app diytracker.app:create_app init-db
```

### Schema changes

The schema belongs to the Alembic revisions in `migrations/versions/`
(Flask-Migrate); the app never creates or alters tables itself. To change it:

```bash
# 1. change the models, then generate a revision and read it before keeping it
uv run flask --app diytracker.app:create_app db migrate -m "what changed"
# 2. apply it locally
uv run flask --app diytracker.app:create_app db upgrade
```

SQLite changes most things by rebuilding the table; the revisions use
Alembic's batch mode for that, and `migrations/env.py` turns foreign keys off
during a run and checks them afterwards. Data changes go in the same
revisions. `tests/test_migrations.py` fails when the models and the migrations
disagree, and `deploy/deploy.sh` runs `db upgrade` before every restart.
Downgrades are not supported: back the database up before a deploy that
migrates.

### Translations

The `.po` files in `translations/{de,fr,it}/LC_MESSAGES/` are the source of
every translation. English has no catalog: the msgids in the code *are* the
English text, which gettext shows when there's nothing else. The compiled
`.mo` files are build output and not committed; `deploy/deploy.sh` compiles
them on every deploy, and the tests compile their own.

To add or change a string:

```bash
# 1. wrap it in _() (templates and views) or _l() (form labels), then
uv run python scripts/i18n_extract.py     # updates messages.pot and each .po
# 2. fill in the new empty msgstr entries in the three .po files
# 3. check: fails on anything untranslated, fuzzy or out of sync (CI runs it too)
uv run python scripts/i18n_status.py
# 4. see it locally
uv run pybabel compile -d translations -D messages
```

### Architecture

The app is built by a factory: `create_app()` in `diytracker/app.py` wires
config, extensions and blueprints and has no import-time side effects (no
`.env` loading, no DB access, no threads). Entrypoints own those decisions:
the root-level `app.py` (gunicorn target `app:app` and the dev server),
the `flask` job commands in `diytracker/cli.py`, and `tests/conftest.py`
(builds a test app from `TestConfig`). To embed the app
elsewhere, pass your own `Config` instance to `create_app()`.

### Run

Dev server:

```bash
uv run python app.py            # http://127.0.0.1:5001
```

Production (matches `gunicorn_conf.py`):

```bash
uv run gunicorn -c gunicorn_conf.py app:app
```

### Managing the server

On the production server the app runs under systemd; see
[`deploy/README.md`](deploy/README.md) for the unit file, the login MOTD,
and install steps. Use `systemctl {status,restart} diytracker` there.

The admin tool lives in its own repo,
[diytracker-admin](https://github.com/lucaggett/diytracker-admin): a terminal
UI for users and invites, labels, venue/event/genre dedup, traffic analysis,
the audit log, database maintenance and log tailing. It reads this app's
database and logs directly and does not import `diytracker`, so it is cloned
next to this checkout rather than installed into it:

```
/srv/
  diytracker/          this repo
  diytracker-admin/    the admin tool (DIYTRACKER_ROOT defaults to ../diytracker)
```

Everything the web admin can already do — editing events and venues, the
flagged-duplicate queue — stays here, at `/admin`, `/edit_event/<id>`,
`/edit_venue/<id>` and `/queue/duplicates`.

### Managing users

There is no signup, and no user management in the web UI: creating an account
means the admin tool's Users screen or its `user` subcommands. See that repo's
README. Invite emails go out through this app's SMTP settings, read from the
same `.env`.

## Genres and tags

Events have two kinds of labels, both managed on `/genres`. Both are linked
through join tables that keep the order the labels were given in.

**Genres** (`services/genre_catalog.py`; tables `genre`, `parent_genre`,
`event_genre`) form a two-level taxonomy. Each catalog genre ("Black Metal")
can be filed under a parent genre ("Metal"). The parent genres are the
calendar's genre filter and the `/genre/<slug>/` landing pages. A genre
without a parent counts as "Other". Text from any source (the form's
picker, scraped styles, the push API) becomes genres in one function,
`resolve_genres()`. It matches the catalog loosely ("hip-hop" is "Hip Hop")
and applies spelling aliases. A name it doesn't know becomes an *unlisted*
genre: the event keeps it, but the picker doesn't offer it until an admin
files it under a parent or merges it into another genre. Admins manage the
tree (add, rename, reorder and delete parents, move genres). A genre that
events still use can't be deleted, only merged.

**Tags** (`services/tags.py`; tables `tag`, `event_tag`) describe an event
beyond its music: "all ages", "benefit", "free entry". They have no
hierarchy and no unlisted state. A name typed into the form's tag picker
that isn't a tag yet becomes one when the form is saved, and is offered to
everyone from then on. Names match case-insensitively. `,` and `;` separate
tags, so they can't be part of a name. Tags show on the calendar's event
cards and the event page, and fill the calendar filter's "Tags" category.
Scraped and pushed events arrive without tags.

Who can do what:

| | Genres | Tags |
|---|---|---|
| Pick on `/submit` / edit, type new ones | anyone logged in (new ones are unlisted) | anyone logged in |
| Add on `/genres` | anyone logged in | anyone logged in |
| Delete | creator or admin, only while unused | creator while unused; admin always (removes it from its events) |
| Rename, merge | admin (parents rename; genres merge) | admin |

The picker for both is `static/js/genre_picker.js` (`makeFreePicker`). Its
choices come from `/get_genres` (listed genres only) and `/get_tags`.

## Ingest

Events reach the site from three kinds of sources, all funnelling
through `diytracker/services/ingest.py` into the `ScrapedEvent` staging queue,
where an admin approves them into real `Event` rows:

1. User submissions (`/submit`), the only path that creates `Event`
   rows directly without going through the queue.
2. Built-in scrapers (metalgigs, petzi; see "Scrapers" below).
3. External pushers via `POST /api/ingest`, e.g. the Signal flyer bot
   ("eventbot") running on another machine.

`ingest_event()` owns validation (title and a `YYYY-MM-DD` start date
are required), normalisation (canton, genre tokens, ticket URLs),
dedup (by canonical `url`, or by `(source, source_id)` for sources
without URLs) and flyer storage: a pushed image is validated, resized
and stored exactly like a user-uploaded flyer, shows up as a thumbnail
in the approval queue, and is carried onto the `Event` when approved.

That URL-level dedup only catches the *same link* arriving twice, so
`services/ingest_dedup.py` runs a second, fuzzier pass on every source:
same date plus a normalised match on city, venue or title against both
the live calendar and the rest of the queue. A **strong** match (same
title, or same venue *and* city) sets `needs_review` on the new row and
on any staged row it collides with, which pulls both out of `/queue` and
onto `/queue/duplicates` for triage; a **weak**
one (the same night in the same town, nothing more — usually two
unrelated bands) only records `review_reason`, and the row stays in the
queue behind an inline notice. `scripts/scan_queue_duplicates.py`
re-derives both across the existing backlog and is safe to re-run.

Pending rows whose show is over, flagged or not, are rejected with the
reason `past` when `/queue` or `/queue/duplicates` loads
(`queue_review.purge_past`). Queue rows are never deleted: the row is what
stops the same URL or `(source, source_id)` being staged again.

Approving is gated by the same two ideas. The venue is resolved with
`services/venue.resolve_existing_venue`, which reuses an existing venue
when the normalised name and city match and the PLZs don't contradict
(scraped rows routinely carry no PLZ, and demanding an exact
`(name, city, plz)` tuple is what used to mint a second venue for
every one of them); anything merely *similar* stops the approval and
asks. Then the duplicate matcher re-runs against the final values, and
a strong collision has to be confirmed explicitly. Both checks run
before anything is written, and the override is recorded in the audit
log.

### Push API

`POST /api/ingest` authenticates with `Authorization: Bearer
<INGEST_TOKEN>` (set `INGEST_TOKEN` in `.env`; if unset, the endpoint
is disabled and returns 503). Two body shapes:

```bash
# JSON only
curl -X POST https://diytracker.ch/api/ingest \
  -H "Authorization: Bearer $INGEST_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"source":"eventbot","source_id":"abc123","title":"Grind Night",
       "start_date":"2026-08-01","venue_name":"Ebrietas","city":"Zürich"}'

# multipart: event JSON + flyer image (png/jpg/gif)
curl -X POST https://diytracker.ch/api/ingest \
  -H "Authorization: Bearer $INGEST_TOKEN" \
  -F 'event={"source":"eventbot","source_id":"abc123","title":"Grind Night","start_date":"2026-08-01"}' \
  -F 'flyer=@flyer.jpg'
```

The full payload key list is documented in `diytracker/services/ingest.py`.
Responses: `201` created, `200` duplicate (idempotent, so safe to mark
delivered), `422` invalid, `401` bad token. Pushers should treat 200
and 201 as success and 422 as a permanent rejection.

### The Signal eventbot

The eventbot runs on a separate machine, where it
watches a Signal flyer group and keeps a source-agnostic store of
parsed events plus the original flyer images. Two scripts connect it:

- `scripts/eventbot_forwarder.py` runs on the eventbot box via cron
  and POSTs each new record (content + flyer) to `/api/ingest` once,
  tracking delivery in a state file. It uses only the stdlib, so you
  can just copy it over.
- `scripts/import_eventbot.py` is a one-shot local backfill from an
  rsync'd copy of the store (see its docstring).

## Scrapers

### How they're organised

The scraping pipeline has two pieces:

| File | Role |
| --- | --- |
| `diytracker/services/scrape_events.py` | Pure scraping logic. One function per source that takes a URL and returns a dict. Also has helpers to discover URLs from each source's sitemap. Can be run standalone (`uv run python diytracker/services/scrape_events.py`) to dump everything to `instance/events.csv`. |
| `diytracker/services/scraper.py` | The runtime glue. Discovers new URLs, calls the per-source parsers, deduplicates against existing `Event.source_url` and `ScrapedEvent.url`, then writes new `ScrapedEvent` rows. Run by `flask scrape` (`diytracker/cli.py`), which a systemd timer starts every 6 hours. |

Scraped events live in their own table (`ScrapedEvent`). They aren't
shown to the public until an admin approves one in the event queue,
which copies its fields into a real `Event` row and sets
`approved_event_id` on the source.

### Venue sources

Aggregators are only half the picture: the DIY spaces the site exists for —
squats, autonomous centres, small bars — never appear on petzi. Those are
scraped per venue, and because there are nineteen sources rather than two,
they are declared rather than hardcoded:

| File | Role |
| --- | --- |
| `diytracker/services/venue_sources.py` | The registry. One `VenueSource` per venue: its key, the `VenueIdentity` copied from the `venue` table, the fetcher, the contact address and the language of the venue's site. Also `UNSCRAPED`, the venues deliberately left out and why. |
| `diytracker/services/venue_parsers.py` | The fetchers. Feed readers where a venue publishes iCal/RSS/CSV/JSON, listing-page parsers otherwise. |

Most venues are **listing sources**: `fetcher()` makes one request and returns
every row. Two venues (Gare de Lion, Safari Bar) hide the date from their
listing, so they set `discover()` + `parser(url)` instead and go through the
same per-URL dedup as metalgigs and petzi.

Two rules that are easy to get wrong:

- **Don't set `url` unless the event has its own page.** `ScrapedEvent.url` is
  UNIQUE, so reusing the listing URL across a venue's rows makes all but the
  first vanish as duplicates. Set `source_id` instead — the
  `UniqueConstraint("source", "source_id")` is what dedups those.
- **Venue name/PLZ come from the registry, not the page.** They are the values
  already in the database, warts included, so ingest matches the existing venue
  instead of creating a near-duplicate beside it.

Adding a venue means one entry in the registry and one fetcher; `scraper.py`
picks it up with no change. `docs/venue_permission_emails.md` holds the drafts
for asking a venue whether scraping is okay.

### Adding a new scraper

1. **Write a parser in `diytracker/services/scrape_events.py`.** It should take an
   event URL and return a dict using the same keys as the existing
   parsers (`source`, `url`, `title`, `performers`, `styles`,
   `description`, `start_date`, `end_date`, `doors_open`,
   `start_time`, `venue_name`, `street_address`, `city`, `region`,
   `postal_code`, `ticket_price`, `ticket_currency`, `ticket_url`,
   `organizer`, `event_status`). Dates as `YYYY-MM-DD`, times as
   `HH:MM`. Use `fetch_url()` for HTTP; it handles user-agent
   rotation, jittered delays, and 403/429 backoff. Use
   `resolve_canton(region, city)` to normalise the Swiss canton.

2. **Write a URL discovery function.** If the source has a sitemap
   you can reuse `get_sitemap_event_urls(sitemap_url, pattern)`;
   otherwise write a one-off helper (see `get_petzi_event_urls` for
   the pattern).

3. **Wire it into `diytracker/services/scraper.py`'s `_scrape_and_import`.** Import
   your new functions where the existing ones are imported, collect
   the URLs, and add a tuple to the `all_urls` list:

   ```python
   ('mysource', url, parse_mysource_event) for url in mysource_urls if url not in known_urls
   ```

   The dedup / cleanup / DB insert below the list is source-agnostic
   and will pick it up automatically. If your source needs special
   filtering (see the petzi `'concert'` filter), add it next to the
   existing one.

4. **(Optional) extend the standalone runner** in `main()` of
   `diytracker/services/scrape_events.py` if you want
   `python diytracker/services/scrape_events.py` to also include the
   new source.

No schema or admin-side changes are needed; new rows show up in the
admin event queue on the next scrape tick.

## Architecture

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
    scraper.py           Scrape-and-import run + its shared state (see above).
    i18n.py              Locale selection and URL-locale helpers.
    cache.py             Flask-Caching wrapper (data and non-HTML only).
    contact.py           SMTP for the contact form.
    venue.py             Venue matching, creation, edits, deletion, merging.
    ingest_dedup.py      Fuzzy same-day duplicate matching for everything
                         entering the queue (see "Ingest" above).
    queue_review.py      Triage for staged events the ingest dedup flagged;
                         backs /queue/duplicates.
    uploads.py           Flyer upload handling.
    analytics.py         goaccess-style log report glue.
    human_traffic.py     Admin Traffic panel: human visitors and page views
                         counted from the nginx logs, bots removed.
    calendar_image.py    OG-image generation for calendar pages.
    scrape_events.py     Source-specific scraping (see "Scrapers" above).

scripts/                 Operational tools: eventbot forwarder/importer, i18n
                         extraction, email config checks, dummy data, etc.
                         Run with `uv run python scripts/<name>.py`.

templates/               Jinja templates. `base_public.html` and
                         `base_admin.html` are the two layouts; `_partials/`
                         holds shared fragments.

static/                  Tailwind output, fonts, favicon, user-uploaded
                         flyers (under `static/uploads/`, gitignored).

translations/            Babel `.po` files for de / fr / it (English is the
                         source text). `.mo` files are compiled, not
                         committed. `babel.cfg` configures extraction.

instance/                SQLite DB, scrape state (`last_scrape.txt`),
                         cache dir, CSV output. Gitignored.
```

### Request lifecycle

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

### Background work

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
