#!/usr/bin/env bash
# SSH forced command for the CI deploy key (see deploy/README.md, "Automatic
# deploy from CI"). sshd runs this instead of whatever the client asked for;
# the client's request arrives in SSH_ORIGINAL_COMMAND and must be nothing but
# a full commit SHA, which is handed to deploy.sh. So a leaked CI key can
# deploy a commit that is already on main, and do nothing else.
set -euo pipefail

sha="${SSH_ORIGINAL_COMMAND:-}"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ci_deploy: expected a 40-character commit SHA, got: ${sha:0:80}" >&2
    exit 2
fi

exec "$(dirname "${BASH_SOURCE[0]}")/deploy.sh" "$sha"
