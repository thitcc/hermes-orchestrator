#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  actionlint)
    archive=actionlint_1.7.12_linux_amd64.tar.gz
    url=https://github.com/rhysd/actionlint/releases/download/v1.7.12
    digest=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 ;;
  gitleaks)
    archive=gitleaks_8.30.1_linux_x64.tar.gz
    url=https://github.com/gitleaks/gitleaks/releases/download/v8.30.1
    digest=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;;
  *) exit 2 ;;
esac
tool=$1
shift
dir=$(mktemp -d "$RUNNER_TEMP/scan.XXXXXXXX")
curl --retry 3 -fsSL "$url/$archive" -o "$dir/archive"
printf '%s  %s\n' "$digest" "$dir/archive" | sha256sum --check
# Keep scanners outside the repository they inspect.
tar -xzf "$dir/archive" -C "$dir" "$tool"
exec "$dir/$tool" "$@"
