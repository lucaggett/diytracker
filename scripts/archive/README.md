# Archived one-off scripts

Backfill scripts that have already been run against production and are kept
only for reference. Nothing imports them; delete freely once they stop being
useful as documentation.

- `geocode_venues.py` / `geocode_venues_pass2.py` — Nominatim backfill of
  `venue.coords` (July 2026). Pass 2 imports pass 1, so they must stay
  together.
- `migrate_genre_taxonomy.py` — moved the genre taxonomy from code into the
  database (December 2026). It relies on the app factory creating tables,
  which it no longer does: schema changes are Alembic revisions in
  `migrations/` now.
