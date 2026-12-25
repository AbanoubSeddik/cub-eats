#!/usr/bin/env bash
# Deploy the current main branch. Run on the server as the deploy user:
#   ~/cub-eats/deploy/deploy.sh            # pull main, back up, build, restart
#   ~/cub-eats/deploy/deploy.sh --no-pull  # rebuild what's checked out
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env.production ]] || { echo "Missing deploy/.env.production (see README.md)" >&2; exit 1; }
COMPOSE=(docker compose --env-file .env.production -f docker-compose.prod.yml)

if [[ ${1:-} != --no-pull ]]; then
  git -C .. fetch --quiet origin
  git -C .. checkout --quiet main
  git -C .. pull --ff-only --quiet origin main
fi
echo "Deploying $(git -C .. log -1 --format='%h %s')"

# Back up before migrations touch the database (skipped on the first deploy).
if "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx postgres; then
  ./backup.sh
fi

# Live-update bundle directory (bind-mounted read-only into Caddy). Created
# here so Docker doesn't create it as root.
mkdir -p bundles/student

"${COMPOSE[@]}" build --pull
# Containers are recreated in place: expect ~10-30 s of downtime per deploy
# (fine for a pilot; deploy outside meal times). If migrations fail, the
# new backend never starts and the deploy stops with the migration log.
if ! "${COMPOSE[@]}" up -d --remove-orphans; then
  "${COMPOSE[@]}" logs --no-color --tail 100 migrate >&2 || true
  exit 1
fi

# Wait for the migration job to finish and the long-running services to be
# up (backend: healthy).
for _ in $(seq 1 60); do
  migrate=$("${COMPOSE[@]}" ps -a --format '{{.State}} {{.ExitCode}}' migrate)
  case $migrate in
    "exited 0") ;;
    exited*) echo "Migration failed:" >&2; "${COMPOSE[@]}" logs --no-color migrate >&2; exit 1 ;;
    *) sleep 5; continue ;;
  esac
  health=$("${COMPOSE[@]}" ps --format '{{.Health}}' backend)
  running=$("${COMPOSE[@]}" ps --status running --services | sort | tr '\n' ' ')
  if [[ $health == healthy && $running == *caddy* && $running == *sweeper* ]]; then
    ready=1; break
  fi
  sleep 5
done
"${COMPOSE[@]}" ps -a
[[ ${ready:-} == 1 ]] || { echo "Stack did not become healthy in 5 minutes" >&2; "${COMPOSE[@]}" logs --no-color --tail 100 >&2; exit 1; }
docker image prune -f >/dev/null
echo "Deployed."
