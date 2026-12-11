#!/usr/bin/env bash
# Derive the Android version identity of a flavor from the commit being built.
#
# One authority for both callers: `just android-apk` and the release build.
# Gradle stays dumb and simply takes what it is handed, so the policy is here
# rather than spread across a build file and a workflow.
#
# versionCode is minutes since the Unix epoch, taken from the commit's own date
# rather than from the clock: monotonic along main, identical every time a given
# commit is rebuilt, and four millennia short of overflowing the signed 32-bit
# value Android requires. A day- or hour-resolution scheme would collide on a
# repository that sees several commits an hour.
#
# `git log`, not the working copy: in a jj-colocated repo that resolves to the
# last described commit, which is the only thing CI can have published
# anything for.
#
# Prints KEY=VALUE lines, so a caller can `eval` it or append it to $GITHUB_OUTPUT.
set -euo pipefail

flavor="${1:?usage: apk-version.sh <prod|staging>}"
case "${flavor}" in
    prod | staging) ;;
    *)
        echo "apk-version.sh: unknown flavor '${flavor}' (expected prod or staging)" >&2
        exit 1
        ;;
esac

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
commit_epoch="$(git -C "${repo_root}" log -1 --format=%ct)"
short_sha="$(git -C "${repo_root}" log -1 --format=%h)"
package_version="$(sed -n 's/.*"version": "\([^"]*\)".*/\1/p' "${repo_root}/frontend/package.json" | head -1)"

# Semver order: the pre-release tag goes before the "+" build metadata, never
# after it. That is why the flavor is not a Gradle versionNameSuffix, which
# could only append.
suffix=""
if [[ "${flavor}" == staging ]]; then
    suffix="-staging"
fi

echo "versionCode=$((commit_epoch / 60))"
echo "versionName=${package_version}${suffix}+${short_sha}"
