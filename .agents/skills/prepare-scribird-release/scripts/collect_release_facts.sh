#!/bin/bash
#
# Collect local Git, bundle version and optional GitHub release state before a release.
# Read-only: it changes neither the repository nor the remote.
# printf formats are single-quoted so Markdown backticks are not command substitutions.
# shellcheck disable=SC2016
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: collect_release_facts.sh [--target <git-ref>] [--online]

  --target <git-ref>  commit or ref to inspect (default: HEAD)
  --online            also read public GitHub Release state with gh
EOF
}

target="HEAD"
online=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --target)
            [[ $# -ge 2 ]] || {
                echo "--target requires a git ref." >&2
                exit 2
            }
            target="$2"
            shift 2
            ;;
        --online)
            online=true
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

target_sha="$(git rev-parse "${target}^{commit}")"
target_subject="$(git show -s --format=%s "$target_sha")"
target_date="$(git show -s --format=%cI "$target_sha")"

bundle_version="$(
    git show "${target_sha}:Resources/Info.plist" \
        | plutil -extract CFBundleShortVersionString raw -o - -- -
)"
bundle_build="$(
    git show "${target_sha}:Resources/Info.plist" \
        | plutil -extract CFBundleVersion raw -o - -- -
)"

base_tag="$(git describe --tags --match 'v[0-9]*' --abbrev=0 "$target_sha" 2>/dev/null || true)"
if [[ -n "$base_tag" ]]; then
    base_sha="$(git rev-list -n 1 "$base_tag")"
    range="${base_tag}..${target_sha}"
else
    base_sha=""
    empty_tree="$(git hash-object -t tree /dev/null)"
    range="${empty_tree}..${target_sha}"
fi

commit_count="$(git rev-list --count "$range")"

origin_url="$(git remote get-url origin 2>/dev/null || true)"
github_repo="$origin_url"
github_repo="${github_repo#git@github.com:}"
github_repo="${github_repo#https://github.com/}"
github_repo="${github_repo%.git}"

printf '# Scribird release facts\n\n'
printf 'Generated: %s\n\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"

printf '## Target\n\n'
printf -- '- Ref: `%s`\n' "$target"
printf -- '- SHA: `%s`\n' "$target_sha"
printf -- '- Commit date: `%s`\n' "$target_date"
printf -- '- Subject: %s\n' "$target_subject"
printf -- '- Bundle version: `%s`\n' "$bundle_version"
printf -- '- Bundle build: `%s`\n' "$bundle_build"
printf -- '- Origin: `%s`\n\n' "${origin_url:-none}"

printf '## Candidate range\n\n'
if [[ -n "$base_tag" ]]; then
    printf -- '- Reachable version tag: `%s` (`%s`)\n' "$base_tag" "$base_sha"
else
    printf -- '- Reachable version tag: none (first release candidate)\n'
fi
printf -- '- Range: `%s`\n' "$range"
printf -- '- Commits after base: `%s`\n\n' "$commit_count"

printf '## Working tree\n\n'
working_tree="$(git status --short)"
if [[ -n "$working_tree" ]]; then
    printf 'Uncommitted changes are not part of the candidate range.\n\n```text\n%s\n```\n\n' "$working_tree"
else
    printf 'Clean\n\n'
fi

printf '## Commits and rationale\n\n'
if [[ "$commit_count" -eq 0 ]]; then
    printf 'No commits after the tag. Do not create an empty duplicate release.\n\n'
else
    git log --reverse --format='### %h %s%n%nAuthor: %an%nDate: %cI%n%n%b%n' "$range"
    printf '\n'
fi

printf '## Changed files\n\n'
if [[ "$commit_count" -eq 0 ]]; then
    printf 'None\n\n'
else
    printf '```text\n'
    git diff --name-status "$range"
    printf '```\n\n'
fi

printf '## Diff summary\n\n'
if [[ "$commit_count" -eq 0 ]]; then
    printf 'None\n\n'
else
    printf '```text\n'
    git diff --stat "$range"
    printf '```\n\n'
fi

printf '## App inputs\n\n'
# Everything build.sh puts into Scribird.app. Plugins, skills and mcp/ run from the checkout.
app_inputs="$(
    git diff --name-only "$range" -- \
        Sources \
        Resources \
        Package.swift \
        Package.resolved \
        build.sh \
        runtime/qwen \
        ':(exclude)runtime/qwen/tests'
)"
if [[ -n "$app_inputs" ]]; then
    printf '```text\n%s\n```\n\n' "$app_inputs"
else
    printf 'None: the app is unchanged, so this range needs no app release.\n\n'
fi

printf '## Changed decision and user documentation\n\n'
documentation="$(
    git diff --name-only "$range" -- \
        AGENTS.md \
        README.md \
        CONTRIBUTING.md \
        SECURITY.md \
        docs \
        plugin/README.md
)"
if [[ -n "$documentation" ]]; then
    printf '```text\n%s\n```\n\n' "$documentation"
else
    printf 'None\n\n'
fi

printf '## Local release artifacts for bundle version\n\n'
artifact_found=false
for artifact in \
    "build/Scribird.app" \
    "build/Scribird-${bundle_version}.zip" \
    "build/release-notes-v${bundle_version}.md"; do
    if [[ -e "$artifact" ]]; then
        artifact_found=true
        if [[ -f "$artifact" ]]; then
            size="$(stat -f '%z' "$artifact")"
            printf -- '- `%s` (%s bytes)\n' "$artifact" "$size"
            if [[ "$artifact" == *.zip ]]; then
                checksum="$(shasum -a 256 "$artifact" | awk '{print $1}')"
                printf '  - SHA-256: `%s`\n' "$checksum"
            fi
        else
            printf -- '- `%s`\n' "$artifact"
        fi
    fi
done
if [[ "$artifact_found" == false ]]; then
    printf 'None\n'
fi
printf '\n'

if [[ "$online" == true ]]; then
    printf '## GitHub Releases\n\n'
    if ! command -v gh >/dev/null 2>&1; then
        printf 'Not queried: `gh` was not found.\n'
    elif [[ -z "$github_repo" || "$github_repo" == "$origin_url" ]]; then
        printf 'Not queried: the GitHub repository could not be derived from origin.\n'
    elif ! gh auth status >/dev/null 2>&1; then
        printf 'Not queried: `gh` is not authenticated.\n'
    else
        printf 'Repository: `%s`\n\n```text\n' "$github_repo"
        gh release list --repo "$github_repo" --limit 10
        printf '```\n\n'
        printf '### Latest published release\n\n```json\n'
        gh release view \
            --repo "$github_repo" \
            --json name,tagName,isDraft,isPrerelease,publishedAt,url,assets
        printf '\n```\n'
    fi
fi
