# Development

How to run diytracker locally and the day-to-day workflows: schema changes and translations.
For the code layout, see [architecture.md](architecture.md); for the production server, see
[operations.md](operations.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (manages Python + dependencies)
- Node.js, only to rebuild Tailwind CSS while working on templates. Not
  needed otherwise: CI rebuilds `static/css/output.css` on every push to
  `main` and commits it if it changed, so a forgotten rebuild never ships
  stale CSS.

## Setup

```bash
git clone <this-repo> diytracker
cd diytracker

# Creates .venv and installs the locked dependencies from uv.lock.
# uv will fetch the pinned Python version automatically if needed.
uv sync

# Compile the translations (also after every pull that changes a .po file;
# the app logs a warning at startup when one is out of date)
uv run pybabel compile -d translations -D messages

# Tailwind (only needed to see template or tailwind.config.js changes
# locally; CI rebuilds and commits output.css on main either way).
# npm ci installs exactly the Tailwind in package-lock.json, the one CI uses.
npm ci
npx @tailwindcss/cli -i ./static/css/styles.css -o ./static/css/output.css --minify --watch
```

> uv does not activate the venv. Run project commands through `uv run`
> (e.g. `uv run python app.py`). A bare `gunicorn` or `python` will not
> see the project's dependencies.

## Environment

```bash
cp .env.example .env
```

then fill in at least `SECRET_KEY`. Every variable is documented in
[`.env.example`](../.env.example); environment reading lives in one place,
`Config.from_env()` in `diytracker/config.py`.

Nothing runs in the background inside the web server. The scraper, the
traffic stats and the suspect report are one-shot `flask` commands (see
[Background work](architecture.md#background-work)); in production systemd
timers run them, and in dev you run them by hand when you need them:

```bash
uv run flask --app diytracker.app:create_app scrape
uv run flask --app diytracker.app:create_app stats
```

The SQLite database (`instance/events.db`) is created by the migrations.
Set up a new one, schema plus the genre seed, with:

```bash
uv run flask --app diytracker.app:create_app init-db
```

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

## Run

Dev server:

```bash
uv run python app.py            # http://127.0.0.1:5001
```

Production (matches `gunicorn_conf.py`):

```bash
uv run gunicorn -c gunicorn_conf.py app:app
```
