#!/usr/bin/env bash
# Build, sign and publish the student app's web bundle as a live update.
#
#   scripts/publish-web-bundle.sh --key-file ~/.cubeats/live-update.key [--min-native-version 1.0] [--version X]
#
# Writes deploy/bundles/student/ (override with OUT=...). Then upload it to
# the server — see deploy/README.md "Live updates". The signing key never
# goes into the repo or onto the server.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-backend/.venv/bin/python}
[[ -x $PYTHON ]] || PYTHON=python3
# Production API by default — a bundle built against localhost is refused.
export VITE_API_BASE_URL=${VITE_API_BASE_URL:-https://api.cubeats.de}
export VITE_WS_BASE_URL=${VITE_WS_BASE_URL:-wss://api.cubeats.de}
exec "$PYTHON" scripts/live_update.py publish \
  --out "${OUT:-deploy/bundles/student}" \
  --build-cmd "${BUILD_CMD:-mise exec node@24 -- npm run build}" \
  "$@"
