#!/usr/bin/env bash
# Pre-release dependency/security gate (see HANDOFF.md section 6, CLAUDE.md).
#
#   scripts/security-audit.sh
#
# 1. pip-audit against backend/requirements.lock (hash-pinned)   -> gating
# 2. npm audit --omit=dev --audit-level=high in each frontend      -> gating
# 3. python manage.py check --deploy                              -> report-only
#
# Exits non-zero if any gating step finds a known vulnerability (or fails to
# run). check --deploy is informational because a dev .env (DEBUG=True,
# no HSTS, etc.) always warns; read its output before a real release.
#
# Env overrides:
#   PYTHON     interpreter used for manage.py (default backend/.venv/bin/python)
#   PIP_AUDIT  pip-audit command (default: `pip-audit` on PATH, else
#              `$PYTHON -m pip_audit`; install with `pip install pip-audit`)
#   NPM        npm command (default: npm)
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/backend/.venv/bin/python}"
NPM="${NPM:-npm}"
if [[ -z "${PIP_AUDIT:-}" ]]; then
  if command -v pip-audit >/dev/null 2>&1; then PIP_AUDIT="pip-audit"
  else PIP_AUDIT="$PYTHON -m pip_audit"; fi
fi

# Accepted, documented exceptions. Each entry MUST have a justification and
# be removed as soon as a fixed version exists.
#  - CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9: Pillow 13.0.0 (latest) ImageMath
#    INT32_MIN / -1 SIGFPE. No fixed release yet; the app never calls
#    ImageMath, so it is unreachable.
PIP_AUDIT_IGNORES=(--ignore-vuln CVE-2026-137940)

FRONTENDS=(student-app restaurant-dashboard driver-app)
failed=()

section() { printf '\n=== %s ===\n' "$1"; }

section "pip-audit backend/requirements.lock"
# shellcheck disable=SC2086
if ! $PIP_AUDIT -r "$ROOT/backend/requirements.lock" --require-hashes --disable-pip \
     --progress-spinner off "${PIP_AUDIT_IGNORES[@]}"; then
  failed+=("pip-audit")
fi

for app in "${FRONTENDS[@]}"; do
  section "npm audit --omit=dev --audit-level=high ($app)"
  if ! (cd "$ROOT/frontend/$app" && $NPM audit --omit=dev --audit-level=high); then
    failed+=("npm-audit:$app")
  fi
done

section "manage.py check --deploy (report-only)"
(cd "$ROOT/backend" && "$PYTHON" manage.py check --deploy) || \
  echo "(check --deploy reported issues; review before release - not gating)"

section "summary"
if ((${#failed[@]})); then
  echo "FAILED: ${failed[*]}"
  exit 1
fi
echo "OK: no known high/critical npm vulnerabilities; no unaccepted Python vulnerabilities."
