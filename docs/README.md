# Documentation

The [project README](../README.md) explains what diytracker is. The files here
are for working on it.

| File | What's in it |
|---|---|
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | How to pick an issue and get a change merged |
| [development.md](development.md) | Running it locally, sample data, environment, schema changes (Alembic), translations |
| [architecture.md](architecture.md) | Code layout, the request lifecycle, background jobs |
| [ingest.md](ingest.md) | How events reach the queue: submissions, scrapers, the push API, the Signal eventbot, duplicate detection |
| [scrapers.md](scrapers.md) | The aggregator and venue scrapers, and how to add one |
| [genres-and-tags.md](genres-and-tags.md) | The genre taxonomy, tags, and who may change what |
| [operations.md](operations.md) | The production server and user management |
| [../deploy/README.md](../deploy/README.md) | Server setup: systemd units, nginx, deploys (manual and from CI) |
| [architecture-review.md](architecture-review.md) | Open architecture and code debt, from the 2026-12 reviews |
| [venue_permission_emails.md](venue_permission_emails.md) | Drafts asking venues whether their pages may be read |
