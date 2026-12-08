#!/usr/bin/env bash
# Trigger a production deploy (git pull + uv sync + service restart) over ssh.
# Runs deploy/deploy.sh in the checkout on the server (~/diytracker) and
# streams its output; the exit code propagates.
#
# Usage: scripts/deploy_remote.sh [user@host]   (defaults to production)

set -euo pipefail

DEFAULT_HOST="diytrackeruser@diytracker.ch"
host="${1:-$DEFAULT_HOST}"

exec ssh "$host" diytracker/deploy/deploy.sh
