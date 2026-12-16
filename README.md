<p align="center">
  <a href="https://diytracker.ch"><img src="static/img/banner.webp" alt="DIY TRACKER" width="100%"></a>
</p>

<p align="center">
  <strong>DIY, punk and underground concerts in Switzerland.</strong>
</p>

<p align="center">
  <a href="https://diytracker.ch">diytracker.ch</a> ·
  <a href="https://diytracker.ch/en/">English version</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="docs/">Docs</a>
</p>

<p align="center">
  <a href="https://diytracker.ch"><img alt="diytracker.ch" src="https://img.shields.io/website?url=https%3A%2F%2Fdiytracker.ch%2Fstatus&label=diytracker.ch&up_message=online&down_message=offline"></a>
  <a href="https://github.com/lucaggett/diytracker/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/lucaggett/diytracker/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/lucaggett/diytracker/deployments/production"><img alt="Deploy" src="https://img.shields.io/github/deployments/lucaggett/diytracker/production?label=deploy"></a>
  <a href="https://github.com/lucaggett/diytracker/tree/python-coverage-comment-action-data"><img alt="Coverage" src="https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/badge.svg"></a>
  <br>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Flucaggett%2Fdiytracker%2Fmain%2Fpyproject.toml"></a>
  <a href="https://github.com/astral-sh/ruff"><img alt="Ruff" src="https://img.shields.io/badge/style-ruff-000000.svg"></a>
  <a href="docs/development.md#translations"><img alt="Languages: DE, FR, IT, EN" src="https://img.shields.io/badge/languages-DE%20%C2%B7%20FR%20%C2%B7%20IT%20%C2%B7%20EN-blue"></a>
  <a href="https://github.com/lucaggett/diytracker/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/lucaggett/diytracker"></a>
</p>

---

**diytracker** is a hand-curated, non-commercial calendar of DIY, punk,
hardcore, metal and underground shows across Switzerland.

## What's on the site

- **The calendar** of upcoming shows, filterable by canton, genre and tags
  ("all ages", "benefit", "free entry"), with search.
- **A page for every show:** bands, doors, price, ticket link, flyer, and a
  button to put it in your own calendar (`.ics`).
- **A page for every canton and genre**, and an archive of past shows by
  month.
- **The venue map:** every venue, plotted.
- **Accessibility info per venue:** step-free entrance, accessible toilets,
  strobes and smoke machines, sound levels, quiet rooms, hearing loops and
  more, filled in by the venues themselves through a private link.
- **Label pages** for the crews, collectives and labels behind the shows,
  each with its own calendar subscription, so anyone can follow a crew's
  shows.
- **Four languages:** German (the default), French, Italian and English.

## For bands, crews and venues

You don't need an account to browse. To add shows yourself, write to
**info@diytracker.ch** and say who you are; accounts are handed out by hand.
With one you can:

- **Add shows.** They go straight into the calendar, no approval needed.
- **Run a label page** for your crew, collective or label: logo,
  description, links, and all your upcoming shows.
- **Claim shows** that were already collected automatically, so they appear
  on your label page.
- **See how often** each of your shows' pages was opened, with bots
  filtered out.

Venues whose programme is read automatically are asked first, and the
scraper identifies itself, follows `robots.txt` and stops when it is
refused.

## How it works

Shows reach the calendar in three ways:

```mermaid
flowchart LR
    submit["People with an account<br/>add shows"] --> calendar
    aggregators["Event aggregators<br/>(petzi, metalgigs)"] --> queue
    venues["17 venue websites"] --> queue
    eventbot["Signal flyer bot<br/>(push API)"] --> queue
    queue["Review queue<br/>with duplicate check"] -->|"an admin approves"| calendar
    calendar[("Calendar")] --> site["diytracker.ch<br/>4 languages · map · .ics feeds"]
```

The scrapers run every six hours. Everything collected automatically waits in
a review queue, where duplicates are flagged and an admin checks each show
before it goes live. Shows added by people with an account skip the queue.

Under the hood it's a Flask app on SQLite (schema managed with Alembic),
server-rendered Jinja templates styled with Tailwind, served by gunicorn under
systemd. Background jobs such as scraping run as systemd timers. Every push to
`main` is tested, then deployed automatically.

To run it locally or find your way around the code, start with the
[docs](docs/):

- [Development](docs/development.md): setup, environment, migrations,
  translations
- [Architecture](docs/architecture.md): code layout, request lifecycle,
  background jobs
- [Ingest](docs/ingest.md) and [Scrapers](docs/scrapers.md): how shows get in
- [Genres and tags](docs/genres-and-tags.md)
- [Operations](docs/operations.md) and [deploy/](deploy/README.md): the
  production server

## Contributing

Help is welcome, with or without code: bands to look up, translations to
proofread, pages to improve, scrapers to fix. Start with
[CONTRIBUTING.md](CONTRIBUTING.md) and the
[open issues](https://github.com/lucaggett/diytracker/issues).

## License

The code is free software under the [AGPL-3.0](LICENSE) or any later version.
If you run a changed version as a public website, you have to offer its
visitors your source code.

The license doesn't cover work that belongs to others: the fonts in
`static/fonts/`, the libraries in `static/vendor/` (each under its own
license), and flyers, band pictures and band bios.
