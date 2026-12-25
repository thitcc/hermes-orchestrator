#!/usr/bin/env bash
# Run after dependency installation, with a disposable home and no external network.
set -euo pipefail
: "${HERMES_SOURCE:?}" "${TMPDIR:?}" "${HOME:?}"
# Keep the test profile distinct from the path protected by the Hermes auth guard.
export HERMES_HOME="$HOME/test-profile" HERMES_RUNTIME_DIR="$HOME/run"
export PYTHONPATH="$PWD:$HERMES_SOURCE" HERMES_DISABLE_LAZY_INSTALLS=1
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 CI=1
mkdir -p "$HERMES_HOME" "$HERMES_RUNTIME_DIR"
python -c 'import hermes_cli, os, pathlib; assert pathlib.Path(hermes_cli.__file__).resolve().is_relative_to(pathlib.Path(os.environ["HERMES_SOURCE"]).resolve())'
if [[ ${EXPECT_LOOPBACK_ONLY:-} == 1 ]]; then
  python -c 'import errno, socket; assert socket.socket().connect_ex(("192.0.2.1", 443)) == errno.ENETUNREACH'
fi
case "$1" in
  backend)
    python -m hermes_cli.main plugins validate "$PWD"
    python -m hermes_cli.main plugins doctor "$PWD" --ci
    python -m pytest -q -p no:cacheprovider --tb=short --durations=8 --junitxml="$HOME/tests.xml" tests
    python ci/gate.py "$HOME/tests.xml"
    ;;
  gateway)
    python ci/gateway.py
    ;;
  chromium)
    app=${CLIENT:?}/apps/desktop
    export HO_NATIVE=60351 QA_DIR="$HOME/reports" NODE_PATH="$PWD/tests/ui/node_modules"
    export PLAYWRIGHT_JSON_OUTPUT_FILE="$HOME/results.json"
    TMPDIR="$(dirname "$CLIENT")" python tests/ui/prepare.py "$CLIENT"
    (cd "$app" && exec node_modules/.bin/vite --host 127.0.0.1 --port "$HO_NATIVE" --strictPort) &
    server=$!
    trap 'kill "$server" 2>/dev/null || true' EXIT
    curl --retry 20 --retry-delay 1 --retry-connrefused -fsS "http://127.0.0.1:$HO_NATIVE/orch.html" -o /dev/null
    tests/ui/node_modules/.bin/playwright test -c tests/ui/playwright.config.cjs --workers=2 --reporter=line,json
    python ci/gate.py "$HOME/results.json"
    ;;
  *) exit 2 ;;
esac
