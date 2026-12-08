# diytracker: architecture & code review

## Context
A review of the code structure and of how well the code holds up to change. Migration direction: adopt Alembic.

Baseline: about 13k lines of app code, 9k lines of tests, all tests passing, `ruff check` clean, CI gates for tests/lint/format/i18n/CSS. The foundations are good: an app factory with no import-time side effects, centralised config, fixture-based scraper tests and one hardened `fetch_url`. The problems are concentrated in a few places that change often. Most recent churn landed in `blueprints/public.py`, `admin.py`, `submissions.py` and `models.py`, and those are where logic is most tangled.

---

## P0: Real bugs (small and independent; fix first)
1. **The scheduler holds a lock while sleeping.** `services/scraper.py:284-288` calls `sleep(300)` inside `with _scrape_lock`. That blocks `run_scrape_now` and the `finally` in `_scrape_and_import` that resets `_scrape_running` for 5 minutes. Fix: release the lock, then sleep.
2. **The scheduler thread can die silently.** The `_auto_scheduler` loop has no try/except. An error from `get_last_scrape_time` (e.g. `PermissionError`) kills the thread for good. In `analytics._stats_scheduler`, the `finally` that resets `_stats_generating` covers only the third step.
3. **Background jobs stop for good after the first worker is recycled.** `gunicorn_conf.py` gates them on `worker.age == 1`, so a replacement worker never runs them. *Resolved:* the jobs left the web server entirely. They are `flask` commands (`diytracker/cli.py`) run by systemd timers (`deploy/diytracker-job@.service`).
4. **A state-changing GET.** `admin.py:358` `generate_accessibility_link` rotates the venue token on a GET, so any cross-site `<img>` from an admin's browser invalidates the venue's live link. Make it a POST.
5. **"Upcoming" is defined differently in different places.** `public.py:375` (map) and `public.py:609` (ICS feed) use `Event.date >= now`, so a festival that is in progress disappears from subscribed calendars. `admin.py:92` uses `>= today_start`. All of these should use `services/events.upcoming_filter()`.
6. **`scripts/deploy_remote.sh:5` hard-codes the deploy host,** so the documented `DIYTRACKER_DEPLOY_HOST` env override can never take effect. Decision: drop the env override and keep the hard-coded default plus the optional argument.
7. **Orphaned uploads.** `submissions.py:568` saves the flyer before the venue validation, so every validation redirect leaves a file behind (the same pattern is at `admin.py:228` and `promoter.py:225`). Save the file only after validation passes, or delete it on failure.
8. **Writes that split into two commits.** `admin.py:811-842` `genre_orphans` commits, then calls `add_genre` once per item (each commits and recomputes all events), then recomputes again. An `abort(400)` partway through leaves half the work applied. `submissions.py:725-731` commits the delete, busts the cache, then recomputes and commits again, so the cache can refill with stale parent genres in between.
9. **Mixed clocks in one row.** `ScrapedEvent.approved_at` is written with `datetime.now()` (local time) in `submissions.py:400,448` and `queue_review.py:132,181`, but `created_at` in the same row is UTC. Use `models.utcnow()`.

## P1: Change resilience (where future edits break things)

### 1. Schema migrations, using Alembic
The current approach is `create_all()` on every worker boot, plus hand-written `ALTER` scripts that are deleted once run. Its weaknesses:
- Nothing records which scripts have run on which database.
- A forgotten script still boots fine, then fails on the first query that touches the new column.
- Table rebuilds aren't possible, so indexes and constraints are effectively frozen.

Plan:
- Add `alembic` with `render_as_batch=True` (SQLite needs batch mode for table rebuilds) and `target_metadata = db.metadata`.
- Baseline revision = the current schema; `alembic stamp head` on production.
- Remove `db.create_all()` from `create_app()`. Keep it only in `tests/conftest.py` (or run `upgrade head` there). `deploy/deploy.sh` runs `alembic upgrade head` before the restart. This also ends the race where 4 workers run `create_all()` and `seed_taxonomy()` at the same time. Move the seeding into a data migration or a `flask seed` command.
- Add a CI check that `alembic check` (autogenerate diff) is empty, so a model change without a migration fails CI.
- First real migrations, now possible:
  - indexes on `Event.date`, `Event.venue_id`, `Event.submitter_id`, `ScrapedEvent.start_date`, `ScrapedEvent.approved_event_id` (production already has hand-made indexes on `Event.date` and `Event.venue_id` that the models don't declare; see "Hacks" below);
  - drop the duplicate index on `Label.slug`;
  - `UNIQUE(name, city, plz)` on `Venue`, after a merge pass;
  - `ondelete` rules on foreign keys, replacing the manual detach code in `events.detach_scrape_approvals`, `promoter.py:301` and `admin.py:350`;
  - drop the dead `ScrapedEvent.approved` column.
- Delete `scripts/migrate_genre_taxonomy.py` (already applied) and `scripts/archive/`.

### 2. Routes own the business logic, so there is no single place to change a rule
The blueprints contain 22 `db.session.commit()` calls. Worst offenders:
- `submissions.event_queue` (`submissions.py:177-442`, about 265 lines). It applies overrides, parses dates, resolves the venue, checks for duplicates, creates the event, publishes the queue row, writes the audit entry and commits. Extract it to `queue_review.approve(rec, overrides, confirmations) -> ApprovalResult`. The route then only maps form to overrides and result to flash/redirect.
- `admin.edit_event` (`admin.py:139-256`) copies the event form onto the model by hand. That copy is written 3 times (`admin.py:213-226`, `submissions.py:369-394`, `submissions.py:588-603`), and the hash/clash check is duplicated from `events.py:158`. Add `events.update_event(event, data)` next to `create_event`, and a single `event_data_from_form(form)`.
- Label create/edit/delete in `promoter.py:201-315` should become `services/labels.py` mutation functions.
- Excel export (`admin.py:401-488`), sitemap queries (`public.py:735-818`) and ICS filter building (`public.py:597-645`) should move to services.

*Done for events and the queue (2026-12-08):* `services/queue_approval.py` (`ApprovalValues`, `approve` → `Approved`/`NeedsConfirmation`, `reject`), `events.EventData`/`event_data_from_form`/`create_event`/`update_event`/`delete_event`, `EventForm.fill_from`, and venue edit/delete/link in `services/venue.py`. The commit rule below is in place as `services/transaction.py` (`unit_of_work`, `after_commit`); `queue_review`, `genre_catalog` and `ingest_event` only stage. Still open: labels (`services/labels.py`), the Excel export, sitemap and ICS query building, and the remaining self-committing routes (auth, promoter claims, page texts, scrape suspects) and counters.

**One commit rule:** services never commit; the route (or a `with unit_of_work():` helper) commits once. Today `events.py` follows this, while `genre_catalog` (4 commits) and `queue_review` (4 commits) commit internally. That is the root cause of the split commits in P0 #8. Add an `IntegrityError` handler for the check-then-insert races (label name/slug, genre name, event hash).

### 3. Magic strings and free-text value sets
- `Event.status` values are spelled out in 5 places: `events.EVENT_STATUSES`, `normalise_event_status`, `forms.py:104`, `seo.py:81`, `ics.py:61`.
- The 23 `VenueAccessibility` columns have their value sets only in comments.
- `ActionLog.action`, `PageText.kind` and the `"user_id" in session` check (4 places) are also bare strings.

Introduce `StrEnum`s (Python 3.11+, or `str, Enum` on 3.10) as the single source of truth for each set, and derive form choices, JSON-LD and ICS mappings from them. Once Alembic is in place, add CHECK constraints. Add an `is_logged_in()` helper to `services/auth.py`.

### 4. Dependency direction and import cycles
- **Models depend on the request context.** `models.py:490` lazily imports `genre_catalog`, which caches the taxonomy on `flask.g`. Break the cycle by making the parent-genre computation a pure function `parent_genres(genre, taxonomy)`. The listener then loads the taxonomy itself, and `genre_catalog` stays a service.
- **Other real cycles:** `analytics` ↔ `human_traffic`/`event_views`/`page_views`, and `venue_parsers` ↔ `venue_sources`.
- **Avoidable function-level imports:** the 18 in `admin.py` can be hoisted to the top of the file.
- **Request middleware is filed under `services/`:** `auth` decorators, `i18n` locale selection, `abuse`, `scrape_detection`, `limits`, `security`, `seo` (uses `request`/`url_for`). Move it to a `diytracker/web/` package so `services/` holds no Flask request code and can be used from scripts and the scheduler.

### 5. Module boundaries that cause confusion
- **Genres have 4 normalizers:** `utils.clean_genre_tokens`, `events.clean_genre_string`, `genre_catalog.canonicalize_genre_string`, `ingest_genres.normalize_scraped_genres`. As a result, submitted events aren't canonicalized but scraped ones are. Make one pipeline in `genre_catalog`, used by forms and ingest alike. Fold `ingest_genres` into it, and stop importing private `_GENRE_NOISE`/`_split_genre_tokens` from `utils`.
- **`utils.py`:** about 470 of its 600 lines are canton/geo data. Move it to `diytracker/geo/cantons.py` together with `services/cantons.py` and `i18n.canton_in`'s locative table. Move `linkify`/`is_safe_link` to a templating/security module and `clean_ticket_url` (hard-codes metalgigs) into ingest.
- **Traffic analysis:** five modules each parse the nginx logs with their own bot filters (`event_views.py:9-12` admits this). Write one `logparse.py` (an iterator of parsed lines plus a single `is_bot()` with named strictness levels), and have `human_traffic`, `page_views` and `event_views` consume it. Rename `event_views.py` to `event_popularity.py`.
- **Dead code:**
  - the stale `diytracker/admin/__pycache__` (the TUI moved repos);
  - `queue_review`'s `actor="tui"` default;
  - the misleading "mark approved" docstring;
  - the empty `Delete*Form`/`*ToggleForm` classes, whose CSRF check `CSRFProtect` already does globally.

### 6. Scraper subsystem
- **No single registry.** metalgigs/petzi are hard-coded in `scraper.py:101-123,190` and `utils.py:533`, outside the `VENUE_SOURCES` registry. Generalize `VenueSource` into a `Source` protocol (`discover() -> urls`, `parse(text, url) -> rows`) for aggregators too.
- **Fetching and parsing are mixed.** Every `fetch_*` fetches and parses, so tests have to monkeypatch the network by matching URL substrings in two modules. Have the runner fetch and the parsers take text. Tests then call `parse(fixture_text)` directly.
- **Rows are untyped dicts.** Replace them with a `ScrapedRow` dataclass. Today only `_row()` sets defaults, and petzi/metalgigs build their own dicts.
- **Date parsing:** about 15 `strptime` try/except sites. Replace them with one `parse_date(text, *formats)` plus a shared `GERMAN_MONTHS` (also duplicated in `calendar_image.py:64`). Petzi's `%B` depends on the locale and fails silently (`scrape_events.py:618-623`).
- **Venue identity:** `VenueIdentity("Kaschemme ", …)` has to match database rows byte for byte, trailing spaces included. Match on a normalized key, or better, on venue id.
- **Missing fixture tests:** add them for `ruempeltum`, `garedelion` and `safaribar`.
- **Library modules carry CLI code:** move the CLI `main()`/`_dry_run` out to `scripts/`.

## P2: Tests, scripts, templates
- **Tests:**
  - Freeze the clock. About 45 `datetime.now()`/`date.today()` uses (including `conftest.make_event`) will flake around midnight and week boundaries. Inject `now` or add `time-machine`.
  - Add a `make_scraped` factory (`ScrapedEvent` is built by hand in 6 files), and share `_future`, log-line builders and PNG builders.
  - Untested: the three schedulers, `run_scrape_now` locking, the venue-listing → ingest end-to-end path, and `api.py`.
  - Stop filtering *all* `DeprecationWarning`s in `pyproject.toml`. At least turn the app's own into errors, then migrate `Model.query.get_or_404` to `db.get_or_404` and the legacy `Query` API to `select()`.
- **Scripts:**
  - `merge_duplicate_venues.py`, `import_eventbot.py` and `suspect_report.py` import internals and have no tests. Convert them to `flask` CLI commands (`app.cli`) with smoke tests, so refactors break them loudly.
  - `deploy.sh` should run `alembic upgrade head` and compile the `.mo` files. Today only `i18n_populate.py` compiles them.
- **Templates:**
  - Move the large inline JS (`calendar.html`, `map.html`, `admin.html`) to `static/js`, passing translations through a JSON `<script>` block.
  - One pagination macro instead of 4 copies.
  - One bar-chart macro (7 copies).
  - Compute `parent_genres` per card in the view, not in `event_cards.html:53`.

## Suggested order
1. P0 bug fixes (one PR each, each with a regression test).
2. Alembic baseline + index migration + `create_all`/seed out of worker boot.
3. The commit rule + extract `queue_review.approve` and `events.update_event`.
4. Enums, genre pipeline, `utils.py` split, `web/` package.
5. Scraper `Source` protocol and parse/fetch split.
6. Test hygiene, scripts → CLI, template cleanup.

## Verification
- P0 #1–#6 were checked directly against the source. #7–#9 come from the review sweep and should be confirmed at fix time. Line numbers are as of `935dd41`. Each later fix should come with a regression test and keep `uv run pytest` and `uv run ruff check .` green.

---

## Hacks: findings and fix order (2026-12-08)

### Context
You asked me to look for "hacky" code after the background-jobs rewrite: workarounds, state synced by hand, sentinel strings, hand-kept copies, and code that fights the framework. Three read-only sweeps covered data/services, web/templates and ops/i18n/tests, and I spot-checked the main claims in the source. Most of the hacks trace back to **a handful of root causes**, so they're grouped that way below: fixing a root cause deletes a whole cluster of workarounds.

Each group below is a separate change.

---

### What the production database shows (`instance/events.db`, copied 2026-12-08)
I inspected it read-only (`mode=ro&immutable=1`). For the checks that needed app code, I used a copy in the scratchpad. Its integrity check is clean and it has no foreign-key violations. The data confirms some of the code-level findings, shows several are worse than the code suggests, and corrects two.

1. **`event_hash` is wrong for 442 of 909 events (49%).** Recomputing with `compute_event_hash` gives a different value for half the rows.
   - 100 of them match if a different `venue_id` is used, so they come from venue merges (`venue.py:378` leaves the hash stale on purpose).
   - The other 342 come from edits and genre/text normalization that happened after the hash was stored.
   - The stored hash is UNIQUE and is the duplicate check for new events, yet for half the events it no longer describes the row. **It moves to the top of the list:** replace it with a duplicate check over normalized columns (venue, date and name), which `ingest_dedup` already partly does.
2. **The schema has drifted between production and the models.** This is the real starting point for Alembic.
   - Production has `ix_event_date` and `ix_event_venue_id`, which the models don't declare, so test and fresh databases lack them. (My earlier statement that `Event.date` has no index was wrong for production.)
   - Production **lacks** `ix_event_label_id` and the UNIQUE constraint on `submitter.invite_token`, which the models do declare.
   - `event.updated_at` and `venue.updated_at` are nullable in production but NOT NULL in the models. There are server defaults on `is_festival`, `status`, `is_admin` and `is_promoter` that exist only in production.
   - `scraped_event`, `submitter` and `venue` use differently named, but equivalent, unique indexes.
   - **The Alembic baseline therefore has to come from the production schema plus a first migration that reconciles it, not from `create_all()`.**
3. **`scrape_suspect` makes up 45% of the database (11.7 MB, 43,061 rows) and is never pruned.**
   - 34,326 rows have a score of 2–5 with an average of **2 requests**. Only 17 rows have a score ≥ 10.
   - `FLAG_THRESHOLD = 4.0` is crossed by IPs that make two requests, mostly from the proxy-pool scraper (17–18k rows a month in September and October).
   - **Fix:** a retention job (`flask prune-suspects`, on the existing job timer) plus a minimum request count before a row is stored.
4. **"Unknown" is spelled many different ways, and empty strings stand in for NULL.**
   - `ticket_price` is NOT NULL and holds `""` in 203 events. A further ~80 distinct non-numeric values include `unknown`, `Unknown`, `?`, `tba`, `T.B.A.`, `no info`, `unbekannt`, `unkown / AK`, `Check Link`, `-`, plus free/donation spellings (`Kollekte`, `Free entry`, `Eintritt frei (Kollekte)`, `Donation`), plus real structure (`VVK 15.- AK 20.-`).
   - `coords` is `""` in 95 venues and NULL in only 2; 40% of venues have no coordinates.
   - `canton` is `""` in 12 venues, and `plz` holds `""` because the column is NOT NULL.
   - **Fix:** turn empty strings into NULL with a data migration, and store price as `price_kind` (unknown/free/donation/priced) + `price_chf` + the original text. A single number column would lose the VVK/AK information.
5. **The canton problem isn't the one the code comment describes.** There are **no** full canton names in the data (the comment in `cantons.py:3` is out of date). What's actually there:
   - **foreign venues stored with made-up codes:** Austria (`W`, `ST`, `T`, `S`, `V`, `Steiermark (AT)`), Liechtenstein (`LI`), and venues in Germany with no canton;
   - typos: `WS` (meant `VS`, 2 venues with 16 events), `ZU` (meant `ZG`), `Lu`.

   The data model assumes Switzerland, but the data covers its neighbours too. **Fix:** a `country` column plus a validated region code. Fix the typos in the same migration.
6. **The genre catalog covers only about half of what's in use.** 102 of the 187 distinct genre tokens on events have no exact match in the catalog. 127 events (14%) end up under "Other". `parent_genres` itself is in sync (0 stale rows). **This shapes the join-table migration (A):** unknown tokens have to become `Genre` rows with no parent, not be dropped.
7. **The legacy `ScrapedEvent.approved` column contradicts `status`.** 200 *rejected* rows have `approved=1`. Drop the column; nothing reads it.
8. **`review_reason` hits its 300-character cap in practice,** so the text is cut off. This supports computing it when needed instead of storing it.
9. **8 venue names have trailing spaces** (`Sedel `, `Alte Post `, `Kaschemme `, `Photobastei `, `LA COUTELLERIE `…). The scraper's `VenueIdentity` entries have to copy them exactly. **Fix:** strip them once in a migration, normalize on write, and match scraper identities on the normalized name.
10. **Smaller points:**
    - 2 rows named "Unknown venue" carry 5 events;
    - 9 venues have no events;
    - 1,302 queue rows are pending, 299 of them flagged as possible duplicates.
11. **Good news, where the data allows simplifying:**
    - `Event.created_at`, `Label.created_at` and every `updated_at` are fully populated, so the nullable workarounds can become NOT NULL straight away.
    - The foreign keys are clean, and the `parent_genres` sync works.

---

### Root causes (each one removes a cluster of workarounds)

#### A. Genres stored as free text on `Event.genre`
The `Genre` table isn't linked to events (`models.py:246`), so a lot of code exists only to make up for it:
- The `parent_genres` column holds a `',Metal,Punk,'` sentinel string. An ORM listener keeps it in sync, and the listener reads the taxonomy cached on `flask.g`, which is why the models depend on the request context.
- `recompute_event_parents()` rewrites every event, and stops `updated_at` from changing by setting `updated_at=Event.updated_at` (`genre_catalog.py:393`).
- The sentinel format is built in 2 places and taken apart in 3. It's also queried with `LIKE '%,X,%'` (`public.py:628`, `calendar_image.py:87`).
- `api.py:19` and `admin.py:173` split the comma string by hand, and `api.py` uses `!= None  # noqa`.
- Genres are matched by exact and "loose" spelling, through a list of noise words, with 4 different normalizers.
- Event cards carry a small `data-tags="canton:..,genre:a;b"` text format that JS takes apart with `split` (`event_cards.html:53`, `calendar.html:229`). It breaks on any value that contains `,`, `:` or `;`.

**Fix:** an `event_genre` many-to-many table linking events to `Genre` (this needs migrations, see B). Parent genres then come from a join: no sentinel, no listener, no recompute. Cards get `data-genres='{{ ids|tojson }}'`.

*Done (2026-12-08):* migration 0004 links every event to `Genre` rows through `event_genre`, then drops `event.genre` and `event.parent_genres`. Tokens not in the catalog became unlisted genres without a parent. `genre_catalog.resolve_genres()` is the one text-to-genre path, used by the submit form, the admin edit and queue approval. The listener and `recompute_event_parents()` are gone, and with them the import of `genre_catalog` inside the models' write path. The four normalizers are one (`split_genre_tokens`). Admins get a merge action, and a genre in use can't be deleted. Still open: the cards' `data-tags` text format.

#### B. No migrations
- Columns are nullable only because SQLite can't add a NOT NULL column (`Event.created_at`, `Label.created_at`).
- `server_default=text("0")` is used to avoid a migration.
- The dead column `ScrapedEvent.approved` is still NOT NULL.
- `approved_at` holds a mix of local time and UTC, and is also used for rejections.
- FTS5 search was ruled out (`search.py:4`).
- `Venue.canton` is free text: every read runs `resolve_canton()`, guesses from a city table, and keeps unknown values as they are. (The production data holds foreign regions and typos rather than full names; see "What the production database shows", item 5.)

**Fix:** Alembic (Flask-Migrate), as you chose earlier. It goes first, because A, E and parts of G depend on it.

*Done (2026-12-08):* `migrations/` has a baseline of production's schema (0001), a reconcile revision (0002: drift fixed, `event_hash` and `approved` dropped, timestamps NOT NULL), and 0003, which removed the non-Swiss venues and added a CHECK on `venue.canton`. Workers no longer run `create_all`, deploys run `flask db upgrade`, and `tests/test_migrations.py` guards model/migration drift. Still open from this list: empty strings → NULL, venue-name whitespace, a `country` column (not needed now that only CH/LI venues exist).

#### C. The language is chosen through a session redirect
The language switcher links go through `/set-language/`, which writes the session and redirects (`lang_switcher.html:18`), even though the real `/fr/...` URLs are already computed. The workarounds this needs:
- the `/set-language/` route has its own rate limit;
- `robots.txt` disallows it;
- `abuse.py` blocks a specific user agent and checks Referer/Sec-Fetch-Site just for this route;
- caching needs `Vary: Cookie` and a separate cache key per locale;
- the locale is decided in 5 places (`select_locale`, `_bind_locale_to_g`, `g.url_locale`, `validate_lang`, `current_locale`), and the template keeps its own copy of the locale list;
- `/` serves French to a visitor whose session says French, even though `/` is the canonical German page.

**Fix:** the URL is the only source of the locale on public pages, resolved in one `before_request`. The switcher becomes plain `<a href="{{ alt_paths[code] }}" hreflang>` links. The bare URLs always serve German, or redirect once based on Accept-Language.

#### D. Whole-page caching with a cache-wide wipe
- `@cache.cached` stores the rendered page, so a cached page carries a stale CSP nonce. That's why CSP is stuck in Report-Only mode "for now" (`security.py:15-30`).
- The seasonal theme had to be added to the cache key.
- After midnight, past events stay listed as upcoming for up to an hour.
- `bust_cache()` = `cache.clear()` is called after every write.
- `deploy.sh` deletes `instance/cache/*` with `rm`.

**Fix:** cache data, not pages. The expensive queries are memoized with keys that include the date; templates render on every request (they're cheap); nonces stay correct. Then move the inline handlers to `static/js` and turn CSP enforcement on. This depends on C, because the per-locale page keys go away along with whole-page caching.

*Done (2026-12-08), C and D together:* `select_locale()` is the one resolver. Public pages take the URL (bare URLs always German); backstage pages use the language of the last public page a logged-in user viewed, then Accept-Language. The switcher links to the real URLs, and `/set-language/` answers 410. No HTML page is cached any more (the calendar renders in about 14 ms on production data); the sitemap and `.ics` keys include the date. The 17 inline handlers moved to `static/js/site.js` (`data-confirm`, `data-copy`, ...) or to page scripts. CSP is enforced, with violations logged via `/csp-report`, and `tests/test_csp.py` renders the pages to keep it that way. `bust_cache()` still clears everything on writes: now it only covers data and non-HTML responses.

#### E. Structured data stored as strings
| Where | Hack | Fix |
|---|---|---|
| `Venue.coords` | the string `"lat,lon"`, parsed in `seo.parse_swiss_coords`; `""` is stored instead of NULL | `lat`/`lon` Float columns |
| `Event.ticket_price` | free text, parsed back into a number in `seo.py:161` and `db_stats.py:113` | add a numeric `price_chf` column alongside the display text |
| `Event.event_hash` | the fields are joined with **no separator** (`events.py:48`) and recomputed by hand. It goes stale on purpose after a venue merge (`venue.py:378`) | a dedup check over normalized columns, or a composite UNIQUE constraint; drop the stored hash |
| `ScrapedEvent.review_reason` | a list stored as a `"; "`-joined string, deduped by substring check, and stale by its own admission | compute it when needed (the matcher reruns anyway), or a collision table |
| `ScrapeSuspect.signals/sample_paths` | JSON in Text columns, `json.loads/dumps` by hand | `db.JSON` |
| Sentinels | `"Unknown venue"` placeholder rows, `venue_id="new"`, `coords: "N/A"` sent to the JS | nullable venue on staged rows; `null` |

#### F. The i18n pipeline is run by hand
- The source of truth is a Python dict of about 2,000 lines (`scripts/i18n_populate.py`), which overwrites the `.po` files.
- `.mo` files are committed and compiled **only** by that script, so CI can pass while production shows English.
- The `en` catalog copies each msgid, plus code to patch up the bad fuzzy matches that copying causes. gettext already falls back to the msgid when there's no catalog.
- `i18n_extract.py` exists only because Babel skips the `_partials` folder.
- There's a dead `ImportError` fallback for Babel (`i18n.py:6-18`) and leftover `is defined` checks in templates.

**Fix:**
- Treat the `.po` files as the source.
- Compile with `pybabel compile` in `deploy.sh` and stop committing `.mo` files.
- Delete `translations/en`.
- Rename `_partials` to `partials` and use plain `pybabel extract/update`.
- Drop the dead fallbacks.

*Done (2026-12-08):* the `.po` files are the source and `i18n_populate.py` is deleted; `deploy.sh`, CI and the test fixtures compile the catalogs; `.mo` files and `translations/en` are gone; the app warns about stale catalogs at startup. The `_partials` rename was skipped: `scripts/i18n_extract.py` keeps its directory filter, so the rename would buy nothing.

---

### Standalone hacks (no root cause, fix individually)

**Copies kept in sync by hand:**
- `seo.RESERVED_SLUGS`: every new top-level route has to be added by hand, or `/<canton_slug>/` captures it. Use a `/kanton/` prefix, or build the list from `url_map`.
- `ingest._MAX_LEN` duplicates the `ScrapedEvent` column lengths. Read them from `__table__`.
- `calendar.html:138` hard-codes German canton names in the JS. Inject the translated server map.
- The bot regex exists in 3 copies: `event_views`, `human_traffic` and the awk in `traffic_audit.sh`, which is 270 lines of awk re-parsing the logs. Make one `logparse` module and turn the audit into `flask traffic-audit`.
- The event-page regex is copied between `event_views` and `scrape_detection`.
- `package.json` is at version 0.64.0 while `pyproject.toml` is at 0.70.0. Keep the version in one place.

**Forms and requests:**
- 7 empty `FlaskForm` classes repeat a CSRF check that `CSRFProtect` already does globally. Use `csrf_token()` in templates instead.
- Queue approval reads 15+ raw `override_*` fields and posts back to the list page, so the full listing query runs and is thrown away. Make it a `QueueApproveForm` on its own `/queue/<id>/approve` endpoint.
- `admin.edit_event` fills the venue fields by hand, twice. Use a `FormField(VenueSubForm)`.
- A second open-redirect check, `back.startswith("/genres") and "//" not in back` (`admin.py:660`). Reuse `safe_redirect_target`.
- `"user_id" in session` appears in 4 places. Add one `is_authenticated()` helper.
- `auth.current_user()` is a hand-rolled cache on `g` with an ordering rule.

**Templates and static files:**
- 13 `data-*` attributes on every event card are never read. Delete them.
- `?v=` cache busting for **JS** files uses the CSS file's modification time, so a JS-only change never reaches browsers. Add a per-file `static_url()` helper.
- **Choices.js and flatpickr load from a CDN with no version pin and no SRI** (`event_form_scripts.html:3-4`), on logged-in pages. Vendor them the way Leaflet already is.
- `fetch('/get_genres')` is hard-coded although a config object is already injected.
- The 500 error page renders footer helpers that query the database, so it fails when the database is the problem. Use a static template.
- 403/429 fall back to Werkzeug's default English pages.

**Ops:**
- Scripts add the repo to `sys.path` (7 of them) because `package = false`. Make the project a package and turn the scripts into `flask` commands next to the new job commands.
- `security_audit.sh` always fails on the NOPASSWD rule the repo itself installs. Allow-list it.
- **`recover_db.sh` runs `sudo -n systemctl stop/start`, but sudoers only allows `restart`**, so it fails exactly when it's needed.
- CI auto-commits formatting fixes to main. Gate on `ruff format --check` and use a pre-commit hook instead.
- The built `output.css` is committed, with a CI job to check it's up to date. Build it at deploy time instead.
- `deploy.sh` patches PATH to find `uv`, and the MOTD script reads `gunicorn_conf.py` with grep.
- The Tailwind v4 setup still uses a v3 `tailwind.config.js` whose `content`/`safelist` are ignored. Move the theme to `@theme`.
- `analytics.py:42` reads `os.environ` outside `config.py`, and the dev log takes priority over the production one if it exists.

**Tests:**
- The app is built when `conftest.py` is imported, and the limiter is disabled through a module global that tests flip back in try/finally.
- The schema is dropped, recreated and reseeded for every test.

Use a session-scoped app fixture, `monkeypatch` for the limiter, and a transaction per test that is rolled back.

**Leftovers:**
- the `seed_genres` alias;
- the TEMPORARY `genre_orphans` route;
- the unused `venue_selection` form field;
- imports inside functions where there's no import cycle (`admin.py`, `submissions.py`);
- `migrate_genre_taxonomy.py`, which should move to `scripts/archive/`.

---

### Suggested order (re-ranked with the production data)
0. **Stop the bleeding (small, no schema change):**
   - a `flask prune-suspects` job with retention, plus a minimum request count before storing a suspect;
   - stop relying on `event_hash` for duplicate detection in queue approval and editing: use the existing same-day venue/title match in `ingest_dedup` instead, and only then drop the hash.
1. **Quick wins (one session, low risk):**
   - vendor the CDN scripts;
   - fix `recover_db.sh` sudo and the security-audit allow-list;
   - per-file static cache busting;
   - static 500 page;
   - delete the unused `data-*` attributes, dead fields, the Babel fallback and the `seed_genres` alias;
   - `is_authenticated()`;
   - reuse `safe_redirect_target`;
   - the translated canton map in JS;
   - one version source.
2. **i18n pipeline (F):** self-contained, and stops "CI green, production in English".
3. **Alembic (B):** unblocks the rest.
   - Baseline = the **production** schema, then a reconcile migration: add `ix_event_label_id` and the `invite_token` UNIQUE, declare `ix_event_date`/`ix_event_venue_id` in the models, and make the `created_at`/`updated_at` columns NOT NULL.
   - Then data migrations: empty strings → NULL, strip venue names, fix canton typos, add `country`, drop `approved`.
   - CI runs `alembic check`.
4. **Locale from the URL (C), then data-level caching and CSP enforcement (D).**
5. **The event-genre join table (A)** and the typed columns from E, as migrations.
6. **Forms cleanup, scripts → `flask` commands, test fixtures, CI auto-commit, committed CSS.**

### Verification
This pass is documentation only. The production numbers come from read-only queries and from app code run against a scratch copy. Rerun those queries after each data migration to confirm the counts drop to zero. Every finding has a file:line reference, and the ones marked in bold above were checked directly in the source: the CDN scripts, `recover_db.sh`/sudoers, the hash without separators, the language switcher, the CSP note, JS cache busting and version drift.
