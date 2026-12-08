#!/usr/bin/env bash
# Deploy the current main branch on this server. Run as diytrackeruser
# (needs the sudoers rule in deploy/sudoers-diytracker for the restart):
#
#   deploy/deploy.sh
#
# Or from a dev machine via scripts/deploy_remote.sh, which ssh-es in and
# runs this. Exits non-zero if any step fails or the service doesn't come up.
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

    echo "==> git pull"
    git pull --ff-only

    echo "==> uv sync"
    uv sync

    # The .mo files are build output, not committed: compile them from the
    # .po files every deploy, or the site falls back to English.
    echo "==> compiling translations (pybabel compile)"
    uv run pybabel compile -d translations -D messages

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
