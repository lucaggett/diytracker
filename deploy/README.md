# Deployment files

Server-side config for the production box (app checked out at
`/home/diytrackeruser/diytracker`, running as `diytrackeruser`). If either
of those changes, update the paths in both files here.

## systemd unit (`diytracker.service`)

Runs gunicorn in the foreground under systemd instead of the old
the old `manage.py start` daemonization. First-time switch-over:

```bash
cd /home/diytrackeruser/diytracker
uv sync                                   # make sure .venv/bin/gunicorn exists

# stop the old self-daemonized gunicorn if it's still running
# (the tool's start/stop commands were removed when systemd took over)
kill -TERM "$(cat instance/gunicorn.pid)" 2>/dev/null || true

sudo cp deploy/diytracker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now diytracker
systemctl status diytracker
```

Day-to-day: deploy with `deploy/deploy.sh` (see "Remote deploy" below), or
manually:

```bash
sudo systemctl restart diytracker    # after a git pull / uv sync
systemctl status diytracker
journalctl -u diytracker -e          # gunicorn stdout/stderr; app logs stay in logs/
```

Background jobs don't run in the web service at all; see "Background
jobs" below.

Server lifecycle is systemctl's job. Admin rights, passwords, deleting
accounts and database maintenance live in the separate `diytracker-admin`
checkout alongside this one; everything else is on the web admin.

## Background jobs (`diytracker-job@.service` + timers)

The scraper, the traffic stats and the suspect report are one-shot `flask`
commands (`diytracker/cli.py`) started by systemd timers, each run in a
fresh process. Install once:

```bash
sudo cp deploy/diytracker-job@.service deploy/diytracker-job@*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now diytracker-job@scrape.timer \
    diytracker-job@stats.timer diytracker-job@suspect-report.timer
systemctl list-timers 'diytracker-job@*'
```

Day-to-day:

```bash
sudo systemctl start diytracker-job@scrape.service   # scrape now (full unit name: sudoers matches it literally)
journalctl -u diytracker-job@scrape -e         # what the last runs did
systemctl --failed                             # any job whose last run failed
```

Deploys need nothing extra: the next run of each job picks up the new code.

## Remote deploy (`deploy.sh`, `sudoers-diytracker`)

`deploy/deploy.sh` runs the whole day-to-day procedure on the server:
`git pull --ff-only`, `uv sync`, a database backup, `flask db upgrade` (applies any new schema
migration; a no-op otherwise), `sudo systemctl restart diytracker`, then
waits for the service to report active. A deploy that migrates changes the
database before the restart, so it backs the database up first (see below).
It needs passwordless sudo, which
`sudoers-diytracker` grants for systemctl on the diytracker units only:
restart, stop/start (for `scripts/recover_db.sh`, which also stops the jobs and
pauses their timers while it swaps the database) and starting a job by hand.
Re-install it on the server whenever it changes (below).
`security_audit.sh` knows these rules and reports any other NOPASSWD rule.

One-time setup on the server (after pulling these files):

```bash
# sudoers matches full paths: check `command -v systemctl` is /usr/bin/systemctl
sudo install -m 440 deploy/sudoers-diytracker /etc/sudoers.d/diytracker
sudo visudo -c                                # syntax check

# verify as diytrackeruser — must restart without a password prompt
sudo -n systemctl restart diytracker.service
```

Then deploy from the dev machine with one command:

```bash
scripts/deploy_remote.sh                          # production host
# or: scripts/deploy_remote.sh diytrackeruser@<host>
```

`scripts/deploy_remote.sh` just ssh-es in and runs `deploy/deploy.sh`,
streaming its output; a failed pull, sync, or restart exits non-zero.

`deploy.sh` backs up the database to `instance/backups/` whenever a migration
is pending (it keeps the newest 20, named after the commit the schema belonged
to), so a manual backup is no longer needed.
Given a commit SHA (`deploy/deploy.sh <sha>`), it fast-forwards to exactly that
commit of `main` rather than pulling whatever is newest.

## Automatic deploy from CI (`ci_deploy.sh`)

The `deploy` job in `.github/workflows/ci.yml` deploys every push to `main`
once test, lint, i18n and tailwind are green. It deploys the commit that was
tested: it sshes in and sends nothing but that commit's SHA. The `format` job's
auto-commit is layout-only and goes out with the next deploy.

The CI key is only accepted together with a forced command, `ci_deploy.sh`,
which checks that it was given a 40-character SHA and runs
`deploy.sh <sha>`. A leaked key can therefore only redeploy a commit that is
already on `main`, and gets no shell or port forwarding.

One-time setup:

```bash
# 1. On a dev machine: a dedicated key, used for nothing else.
ssh-keygen -t ed25519 -N '' -C 'diytracker GitHub Actions deploy' -f ./diytracker-deploy

# 2. On the server, as diytrackeruser: authorize it with the forced command,
#    on one line.
echo "command=\"$HOME/diytracker/deploy/ci_deploy.sh\",restrict $(cat diytracker-deploy.pub)" \
    >> ~/.ssh/authorized_keys

# 3. Check it from the dev machine: this must fail with
#    "expected a 40-character commit SHA".
ssh -i ./diytracker-deploy diytrackeruser@diytracker.ch ls

# 4. The server's host key, for the runner to check against (no trust on first use):
ssh-keyscan -t ed25519 diytracker.ch    # check its fingerprint against `ssh-keygen -lf` on the server
```

Then in the GitHub repository settings:

- **Environments → New environment `production`.** Under "Deployment branches
  and tags", allow only `main`. Required reviewers are optional; with them,
  each deploy waits for a click.
- **Environment secrets** (in `production`): `DEPLOY_SSH_KEY` = the contents of
  `diytracker-deploy` (the private key), `DEPLOY_KNOWN_HOSTS` = the
  `ssh-keyscan` output.
- **Repository variable** `AUTO_DEPLOY` = `true`. The job is skipped while it
  is unset, which is also the switch for turning automatic deploys off. If the
  host changes, set `DEPLOY_HOST` (default `diytrackeruser@diytracker.ch`).

Delete the local copy of the private key afterwards. To revoke it, remove
its line from `~/.ssh/authorized_keys`.

Migrations are deployed like everything else. If a release needs manual steps
(like the "Server-side (required)" notes in `CHANGELOG.md`), set `AUTO_DEPLOY`
to `false` before merging it, and deploy it by hand.

## Replacing the database file

To put a database prepared elsewhere in place (as for the December 2026 switch
to migrations, where the migrated file was prepared on a dev machine):

```bash
sudo systemctl stop diytracker
sudo systemctl stop 'diytracker-job@*.timer'      # no job may open it meanwhile
cd /home/diytrackeruser/diytracker
sqlite3 instance/events.db ".backup instance/events.db.replaced-$(date +%F)"
rm -f instance/events.db-wal instance/events.db-shm   # stale WAL must not be applied to the new file
# copy the new file to instance/events.db, then:
uv run flask --app diytracker.app:create_app db current   # prints the revision
sudo systemctl start diytracker
sudo systemctl start diytracker-job@scrape.timer diytracker-job@stats.timer diytracker-job@suspect-report.timer
```

## Log rotation (`logrotate-diytracker`)

The privacy policy promises that server logs are kept at most 90 days. The
app's own logs in `logs/` (gunicorn access/error logs, contact form,
notifications, scraper, suspect report) rotate daily and are deleted after
90 days:

```bash
sudo install -m 644 deploy/logrotate-diytracker /etc/logrotate.d/diytracker
sudo logrotate --debug /etc/logrotate.d/diytracker   # dry run
```

nginx's own access logs in `/var/log/nginx/` rotate under
`/etc/logrotate.d/nginx`. Make sure that file keeps them for at least 30 days
(the stats window, `STATS_WINDOW_DAYS`) and at most 90 (`rotate` ≤ 90 with
`daily`, or add `maxage 90`).

## nginx (`nginx-diytracker.conf`)

Reference copy of the nginx site config — the live one is
`/etc/nginx/sites-available/diytracker` on the box and is NOT tracked here,
so apply changes by hand and keep the two in sync. It covers:

- **Canonicalization (SEO):** 301s from plain HTTP and from
  `www.diytracker.ch` to `https://diytracker.ch`, so canonical tags,
  `og:url` and the sitemap all agree on one origin. Pair with
  `CANONICAL_HOST=https://diytracker.ch` in the production `.env`.
- **Static files from disk** with long-lived cache headers.
- **App-down error page:** `error_page 502 503 504` serves
  `static/errors/offline.html` — a self-contained zine-styled page that
  auto-retries every 30 s — instead of nginx's default white error page
  whenever gunicorn is unreachable. App-rendered errors (the styled
  404/500 pages) are untouched since `proxy_intercept_errors` stays off.

After editing the live config:

```bash
sudo nginx -t && sudo systemctl reload nginx
# simulate an outage to see the offline page:
sudo systemctl stop diytracker && curl -sk https://diytracker.ch | head -5
sudo systemctl start diytracker
```

## Audit scripts (`security_audit.sh`, `traffic_audit.sh`)

Both are read-only — they report findings and never change anything.

- `security_audit.sh` checks host hardening (updates, sshd, firewall,
  accounts, …). Run as root for full coverage:
  `sudo bash deploy/security_audit.sh`.
- `traffic_audit.sh` analyzes the nginx access logs (rotated + gzipped
  included) to tell legitimate audience growth from bots, scrapers and
  scanners: daily requests vs. unique-IP trend, a per-day "estimated real
  users" count (IPs that look human), traffic concentration,
  per-IP burst rates, scripted/rotating user agents, fake-Googlebot
  reverse-DNS spot-check, exploit-path probes, POST abuse and referrers.
  Run it as root or an `adm`-group member (the logs aren't world-readable):
  `sudo bash deploy/traffic_audit.sh`. By default it only looks at the last
  30 days of log data, so old incidents (e.g. past DDoS attacks still
  sitting in rotated logs) don't skew the picture. Tunables via env:
  `DAYS` (window in days, `0` = all data), `LOG_GLOB` (default
  `/var/log/nginx/access.log*`), `TOP_N`, `TREND_DAYS`.

Note that static assets have `access_log off` in the nginx config, so the
traffic audit sees only real app requests.

## Security headers

Response headers (HSTS, CSP, `X-Content-Type-Options`, `Referrer-Policy`,
`X-Frame-Options`, `Permissions-Policy`) are set **by the app**, in
`diytracker/services/security.py`, so they ship with a normal git deploy and
need no nginx change. Don't add them to the nginx config as well or every
header goes out twice. The one exception is `/static/`, which nginx serves
without touching gunicorn — the reference config adds `nosniff` there.

The CSP is enforced. Browsers report violations to `/csp-report`, which logs
them; after a deploy that touches templates or JavaScript, check:

```bash
journalctl -u diytracker --since today | grep csp-report
```

Empty means nothing was blocked. If a deploy does break a page, set
`CSP_ENFORCE = False` in `diytracker/services/security.py` to fall back to
Report-Only (violations still reported, nothing blocked) while it's fixed. The
module docstring has the rules templates must follow: no inline `on…=`
handlers, a nonce on every inline `<script>`.

## MOTD (`update-motd.d/50-diytracker`)

Dynamic login banner showing service state, last scrape, DB and disk usage
(Debian/Ubuntu `pam_motd`):

```bash
sudo install -m 755 deploy/update-motd.d/50-diytracker /etc/update-motd.d/50-diytracker
sudo run-parts --test /etc/update-motd.d/    # sanity check it's picked up
```

The output regenerates on each login. To preview: `sudo /etc/update-motd.d/50-diytracker`.
