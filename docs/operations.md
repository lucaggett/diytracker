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

## One-off scripts

Run from the repo root with `uv run python scripts/<name>.py`:

- `check_email_config.py`: checks SPF, DKIM, DMARC and reverse DNS for the
  mail domain. Needs `dnspython` (`uv run --with dnspython ...`).
- `generate_goaccess_report.py [--timeframe 7d]`: builds a GoAccess HTML
  report from the nginx access logs into `instance/nginx_report.html`.
