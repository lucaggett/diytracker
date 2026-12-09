#!/usr/bin/env bash
set -euo pipefail

sha="${SSH_ORIGINAL_COMMAND:-}"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ci_deploy: expected a 40-character commit SHA, got: ${sha:0:80}" >&2
    exit 2
fi

exec "$(dirname "${BASH_SOURCE[0]}")/deploy.sh" "$sha"
