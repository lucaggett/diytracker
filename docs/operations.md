# Operations

## Managing the server

On the production server the app runs under systemd; see
[`deploy/README.md`](../deploy/README.md) for the unit file, the login MOTD,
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

## Managing users

There is no signup, and no user management in the web UI: creating an account
means the admin tool's Users screen or its `user` subcommands. See that repo's
README. Invite emails go out through this app's SMTP settings, read from the
same `.env`.

New accounts start with `submitter.can_submit` off: they can log in and edit
any band page granted to them on `/admin/bands`, but can't submit events or
add genres and tags. Set `can_submit` for real submitters (admins and
promoters can always submit). Accounts that existed before migration
`0011_submitter_can_submit` all have it on.

## One-off scripts

Run from the repo root with `uv run python scripts/<name>.py`:

- `check_email_config.py`: checks SPF, DKIM, DMARC and reverse DNS for the
  mail domain. Needs `dnspython` (`uv run --with dnspython ...`).
- `generate_goaccess_report.py [--timeframe 7d]`: builds a GoAccess HTML
  report from the nginx access logs into `instance/nginx_report.html`.

## Redirects for removed pages

A venue merged into another, or an event deleted as a duplicate, keeps its
URL: the `url_redirect` table maps the old ID to the one that replaced it, and
`/venues/<id>/` / `/events/<id>/` answer 301. The app writes these rows itself
in `merge_group` (so `scripts/merge_duplicate_venues.py`) and when an event is
deleted from `/admin` with "dup of #" filled in.

Anything that deletes venues or events straight in the database, including
the admin tool's dedup screens, writes no row, and those URLs 404. Add one by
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
