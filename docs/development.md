# Development

How to run diytracker locally and the day-to-day workflows: checks, schema changes and
translations. [CONTRIBUTING.md](../CONTRIBUTING.md) explains how to get a change merged.
For the code layout, see [architecture.md](architecture.md); for the production server, see
[operations.md](operations.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It installs the right Python version and
  all Python dependencies.
- Linux, macOS, or [WSL](https://learn.microsoft.com/windows/wsl/install) on
  Windows. The app doesn't run on Windows directly (it uses `fcntl` file locks).
- Node.js 26, only if you change styles or templates (see [CSS](#css)).

## Quick start

```bash
git clone https://github.com/lucaggett/diytracker.git   # or your fork
cd diytracker
uv sync                                                  # Python and dependencies
cp deploy/.env.example .env                              # the defaults work for development
uv run pybabel compile -d translations -D messages       # translations
uv run flask --app diytracker.app:create_app init-db     # empty database
uv run flask --app diytracker.app:create_app seed-dev    # sample data and logins
uv run python app.py
```

Open <http://localhost:5001>. `seed-dev` adds invented venues, bands, shows, a
label and a review queue, plus three accounts for `/login`. The password is
`diytracker-dev` for all of them:

| Account | Can |
|---|---|
| `admin@example.com` | do everything: `/admin`, `/queue` |
| `promoter@example.com` | submit shows and run a label page: `/promoter/` |
| `submitter@example.com` | submit shows: `/submit` |

Good to know:

- **Login doesn't stick?** Use Firefox or Chrome. The session cookie is marked
  Secure, and Safari doesn't accept those over plain http.
- **Start over:** stop the server, delete `instance/events.db*` and run
  `init-db` and `seed-dev` again. `seed-dev` only fills an empty database.
- **Don't run `scrape` just to get data.** It sends requests to the real
  websites of small venues. Use the sample data, and test parsers against the
  saved pages in `tests/fixtures/`.
- **Run everything through `uv run`.** uv doesn't activate the venv, so a bare
  `python` or `flask` won't find the dependencies.
- **After pulling:** run `uv sync`, the `pybabel compile` line, and
  `uv run flask --app diytracker.app:create_app db upgrade`.

## Checks

CI runs these on every pull request. Run them before you push:

```bash
uv run pytest -n auto                      # tests
uv run ruff check .                        # lint
uv run ruff format .                       # formatting
uv run python scripts/i18n_status.py       # every string translated?
```

The tests use their own temporary database and never touch `instance/`.

## CSS

```bash
npm ci     # installs the Tailwind version CI uses
npx @tailwindcss/cli -i ./static/css/styles.css -o ./static/css/output.css --minify --watch
```

The built file, `static/css/output.css`, is committed. If you forget to
rebuild it, CI does it on `main`.

## Environment

The settings live in `.env`. Every variable is documented in
[`deploy/.env.example`](../deploy/.env.example), and only `SECRET_KEY` is
required. Optional features such as mail and the flyer reader are off until
their variables are set. The code reads them in one place, `Config.from_env()`
in `diytracker/config.py`.

Nothing runs in the background inside the web server: the scraper, the traffic
stats and the suspect report are one-shot `flask` commands that systemd timers
run in production (see [Background work](architecture.md#background-work)).

## Schema changes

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

## Translations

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

## Running it like production

```bash
uv run gunicorn -c gunicorn_conf.py app:app
```
