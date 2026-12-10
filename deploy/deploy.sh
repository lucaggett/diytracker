#!/usr/bin/env bash
# Deploy the current main branch on this server. Run as diytrackeruser
# (needs the sudoers rule in deploy/sudoers-diytracker for the restart):
#
#   deploy/deploy.sh            # deploy the tip of origin/main
#   deploy/deploy.sh <sha>      # deploy exactly this commit of main
#
# Or from a dev machine via scripts/deploy_remote.sh, which ssh-es in and
# runs this, or from CI via deploy/ci_deploy.sh, which passes the tested SHA. Exits non-zero if any step fails or the service doesn't come up.
#
# Everything runs inside main(), called on the last line: bash reads a script
# as it executes, and the `git pull` below can rewrite this very file. With
# the body in a function, the whole file is parsed before the pull happens.
set -euo pipefail

main() {
    local repo_root
    repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    cd "$repo_root"

    # Non-interactive ssh sessions don't source ~/.profile, so uv (installed
    # to ~/.local/bin or ~/.cargo/bin) may be missing from PATH.
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if ! command -v uv >/dev/null; then
        echo "uv not found on PATH (checked ~/.local/bin and ~/.cargo/bin too)" >&2
        exit 1
    fi

    # Dev tools (pytest, ruff, ...) stay out of the production venv: a bare
    # `uv run` syncs the default groups, dev included, on every call.
    export UV_NO_DEV=1

    # The code the current schema belongs to, for naming the backup below.
    local deployed_sha
    deployed_sha="$(git rev-parse --short HEAD)"

    local target="${1:-}"
    if [[ -n "$target" ]]; then
        # CI deploys the commit it tested, not whatever main has become since.
        # Fast-forward only: a commit older than HEAD (a late, out-of-order CI
        # run) is "Already up to date" instead of a rollback, and a commit
        # that isn't on main fails.
        echo "==> git fetch + fast-forward to $target"
        git fetch --quiet origin main
        if ! git merge-base --is-ancestor "$target" origin/main; then
            echo "$target is not a commit of origin/main; refusing to deploy it" >&2
            exit 1
        fi
        git merge --ff-only "$target"
    else
        echo "==> git pull"
        git pull --ff-only
    fi

    echo "==> uv sync"
    uv sync --locked --no-dev

    # The .mo files are build output, not committed: compile them from the
    # .po files every deploy, or the site falls back to English.
    echo "==> compiling translations (pybabel compile)"
    uv run pybabel compile -d translations -D messages

    # Unattended deploys migrate with nobody there to take a backup first, so
    # take one whenever a migration is pending. Several migrations can't be
    # downgraded ("restore the database backup"), and CI deploys every push
    # to main, so backing up on every deploy and keeping 5 rotated the
    # pre-migration copy away within hours. sqlite's .backup is safe while
    # the app is running.
    local db="$repo_root/instance/events.db"
    local current_rev=""
    if ! current_rev="$(uv run flask --app diytracker.app:create_app db current 2>/dev/null)"; then
        current_rev=""  # unknown: treat as pending and back up
    fi
    if [[ -f "$db" && "$current_rev" != *"(head)"* ]]; then
        if ! command -v sqlite3 >/dev/null; then
            echo "sqlite3 not found; it is needed to back up the database before migrating" >&2
            exit 1
        fi
        local backup_dir="$repo_root/instance/backups"
        local backup
        backup="$backup_dir/pre-deploy-$(date +%Y%m%d-%H%M%S)-${deployed_sha}.db"
        echo "==> backing up the database to ${backup#"$repo_root"/}"
        mkdir -p "$backup_dir"
        sqlite3 "$db" ".backup '$backup'"
        # Keep the newest 20: only schema-changing deploys make one now.
        find "$backup_dir" -maxdepth 1 -name 'pre-deploy-*.db' -printf '%T@ %p\n' \
            | sort -rn | tail -n +21 | cut -d' ' -f2- | xargs -r rm -f --
    else
        echo "==> no migration pending; skipping the database backup"
    fi

    # Before the restart: the new code expects the new schema. An existing
    # database at the latest revision makes this a no-op.
    echo "==> migrating the database (flask db upgrade)"
    uv run flask --app diytracker.app:create_app db upgrade

    echo "==> busting cache (rm instance/cache/*)"
    rm -f "$repo_root"/instance/cache/*

    echo "==> restarting diytracker.service"
    # -n: fail immediately if the sudoers rule is missing instead of hanging on
    # a password prompt we can't answer over a non-interactive ssh session.
    sudo -n systemctl restart diytracker.service

    # Type=notify: "active" means gunicorn actually finished starting, but give
    # systemd a moment in case restart returned before the state settled.
    local state=""
    for _ in $(seq 1 10); do
        state="$(systemctl is-active diytracker.service || true)"
        [[ "$state" == "active" ]] && break
        sleep 1
    done
    if [[ "$state" != "active" ]]; then
        echo "diytracker.service is '$state' after restart; check: journalctl -u diytracker -e" >&2
        exit 1
    fi

    echo "==> deployed $(git log -1 --oneline)"
    systemctl status diytracker.service --no-pager --lines=0
}

main "$@"
