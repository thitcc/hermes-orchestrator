#!/usr/bin/env bash
# GitHub-hosted Ubuntu only. Set up loopback, then drop privileges before running tests.
set -euo pipefail
scratch=$(mktemp -d /tmp/ho.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
sudo -n /usr/bin/unshare --net -- /bin/sh -ec '
  /usr/sbin/ip link set lo up
  exec /usr/bin/setpriv --reuid="$1" --regid="$2" --clear-groups --no-new-privs \
    /usr/bin/env -i "HOME=$3" "TMPDIR=$4" "PATH=$5" "HERMES_SOURCE=$6" \
    "CLIENT=$7" "PLAYWRIGHT_BROWSERS_PATH=$8" LANG=C.UTF-8 EXPECT_LOOPBACK_ONLY=1 /bin/bash ci/check.sh "$9"
' sh "$(id -u)" "$(id -g)" "$RUNNER_TEMP/qa" "$scratch" "$PATH" "$GITHUB_WORKSPACE/core" \
  "$RUNNER_TEMP/client" "$RUNNER_TEMP/browsers" "$1"
