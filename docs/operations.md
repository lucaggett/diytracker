# Operations

## Managing the server

On the production server the app runs under systemd; see
[`deploy/README.md`](../deploy/README.md) for the unit file, the login MOTD,
and install steps. Use `systemctl {status,restart} diytracker` there.

The admin tool lives in its own repo,
[diytracker-admin](https://github.com/lucaggett/diytracker-admin): a terminal
UI for what should need SSH (admin rights, passwords, deleting accounts,
database maintenance) plus traffic analysis, the audit log and log tailing. It reads this app's
database and logs directly and does not import `diytracker`, so it is cloned
next to this checkout rather than installed into it:

```
/srv/
  diytracker/          this repo
  diytracker-admin/    the admin tool (DIYTRACKER_ROOT defaults to ../diytracker)
```

Everything the web admin can do stays here: editing events and venues
(`/admin`, `/edit_event/<id>`, `/edit_venue/<id>`), the flagged-duplicate
queue (`/queue/duplicates`), labels (`/admin/labels`), merging duplicate
venues and events (`/admin/dedup/venues`, `/admin/dedup/events`) and
non-admin accounts (`/admin/accounts`).

## Managing users

There is no signup. Admins create accounts on `/admin/accounts`, which emails
the invite link (Schwiizerdütsch, English or French) through this app's SMTP
settings. An account has one of three types:

- **band only**: can log in and edit the band pages granted to it on
  `/admin/bands`, but can't submit events or add genres and tags
  (`can_submit` off);
- **regular**: can also submit events (`can_submit` on);
- **promoter**: can submit and own labels (`is_promoter` on).

The page can switch an account between these types and resend an invite
until it has been accepted. It never shows an invite link, can't make anyone
an admin and refuses to touch admin accounts. Granting or revoking admin,
setting a password and deleting an account are done with the admin tool, over
SSH: its Users screen or `user admin` / `user passwd` / `user delete`.

## One-off scripts

Run from the repo root with `uv run python scripts/<name>.py`:

- `check_email_config.py`: checks SPF, DKIM, DMARC and reverse DNS for the
  mail domain. Needs `dnspython` (`uv run --with dnspython ...`).
- `generate_goaccess_report.py [--timeframe 7d]`: builds a GoAccess HTML
  report from the nginx access logs into `instance/nginx_report.html`.
- `import_band_events.py data/band_events.json [--apply]`: adds researched past
  shows with their flyers, or completes the ones already there. A dry run
  unless `--apply` is given. Run it before `bands seed`, which skips bands
  without enough shows.

## Data clean-up

New writes are normalised on save: venue whitespace, bilingual city names
("Bienne" → "Biel/Bienne"), titles that repeat the venue and date, and
tracking parameters (`fbclid`, `utm_*`, …) on ticket and source links. To
apply the same rules to rows saved before that, back up the database, then:

```sh
uv run flask --app diytracker.app:create_app cleanup data --dry-run   # review
uv run flask --app diytracker.app:create_app cleanup data
```

Venues that would end up identical to another one are skipped and listed:
merge them in `/admin/dedup/venues`. Venues without a postcode are listed
for fixing by hand.

## Venue data

`data/venue_profiles.json` holds researched venue facts, each entry with its
sources. Both commands only fill blanks and are safe to run again; look at
`--dry-run` first:

```sh
uv run flask --app diytracker.app:create_app venues seed data/venue_profiles.json --dry-run
uv run flask --app diytracker.app:create_app venues geocode --dry-run
```

`seed` fills profiles, blank addresses and, for venues that have none,
accessibility info. That needs a `source_url` and `source_checked`, and only
a venue's own website or an accessibility organisation counts as a source.
`geocode` sends the addresses of venues without coordinates to swisstopo's
address search and stores exact matches; place the ones it lists by hand on
`/admin/venues`.

## Flyer copies

Every upload gets 400 px and 800 px WebP copies next to it (served via
`srcset`, with the original as the fallback). For uploads from before that,
run once after deploying (safe to rerun):

```sh
uv run flask --app diytracker.app:create_app flyers backfill
```

## Redirects for removed pages

A venue merged into another, or an event deleted as a duplicate, keeps its
URL: the `url_redirect` table maps the old ID to the one that replaced it, and
`/venues/<id>/` / `/events/<id>/` answer 301. The app writes these rows itself
in `merge_group` (so `scripts/merge_duplicate_venues.py` and
`/admin/dedup/venues`), when events are merged on `/admin/dedup/events`, and
when an event is deleted from `/admin` with "dup of #" filled in.

Anything that deletes venues or events straight in the database writes no
row, and those URLs 404. Add one by
hand:

```
uv run flask --app diytracker.app:create_app add-redirect venue OLD_ID NEW_ID
uv run flask --app diytracker.app:create_app add-redirect event OLD_ID NEW_ID
```

Search Console's Pages report ("Not found (404)") lists the old URLs worth
redirecting.

## Band pages

`/bands/<slug>/` pages exist only for local acts (Switzerland, Liechtenstein,
border region) that have an upcoming show or two shows in all. Each band's
origin is stored in the `act` table; `/admin/bands` lists the undecided ones
first. After new shows come in:

```
uv run flask --app diytracker.app:create_app acts classify          # "(CH)"/"(DE)" tags
uv run flask --app diytracker.app:create_app acts import data/act_origins.csv
uv run flask --app diytracker.app:create_app acts export /tmp/acts.csv
```

An admin decision is never overwritten by an import or by `classify`.

New shows from the queue need no step: approving a row lists its line-up,
known bands are matched by themselves, and each new name can be marked as a
new band (local/foreign) or as another spelling of a known one right there.
The submit page (`/submit`) has the same picker. Picks by a non-admin
submitter are stored like a line-up tag, the weakest source, so they never
overwrite a research or admin decision. Tags in the line-up ("(CH)")
classify new bands as they arrive. Shows added on the admin edit page or
the promoter pages still rely on `flask acts classify`.

Spellings that differ only in hyphens or spaces are merged automatically. For
a real misspelling, give the row an `alias_of` (the slug of the band it
belongs to) in the CSV, or fill in "same as…" on `/admin/bands`: its shows
then count for that band and its URL redirects there.
