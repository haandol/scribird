#!/bin/bash
# Run `git push` inside this checkout's Git-only devcontainer instead of on the macOS host.
# Arguments go to `git push` unchanged, e.g. `scripts/container-push.sh origin main`.
# Commit on the host first: the container is only the push transport.
set -euo pipefail

devcontainer_cli="@devcontainers/cli@0.90.0"
root="$(git rev-parse --show-toplevel)"

# A linked worktree's .git is a file pointing at metadata outside the bind mount.
if [ ! -d "$root/.git" ]; then
    echo "container-push: run from the primary clone; $root is a linked worktree." >&2
    exit 2
fi

find_container() {
    docker ps --quiet --filter "label=devcontainer.local_folder=$root" | head -n 1
}

container="$(find_container)"
if [ -z "$container" ]; then
    # Starts the existing container or builds it from .devcontainer on first use.
    npx --yes "$devcontainer_cli" up --workspace-folder "$root" >&2
    container="$(find_container)"
fi
if [ -z "$container" ]; then
    echo "container-push: no running devcontainer for $root; do not push from the host instead." >&2
    exit 1
fi

workspace="$(docker inspect --format '{{json .Mounts}}' "$container" |
    jq -r --arg root "$root" 'first(.[] | select(.Source == $root) | .Destination) // empty')"
if [ -z "$workspace" ]; then
    echo "container-push: container $container does not mount $root." >&2
    exit 1
fi

exec docker exec --workdir "$workspace" "$container" git push "$@"
