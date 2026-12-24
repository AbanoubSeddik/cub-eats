#!/usr/bin/env bash
# Database + uploaded files backup, kept 14 days in /var/backups/cubeats.
# Runs before every deploy and daily from cron (see README.md). The dumps
# contain personal data: they stay on this server (chmod 600) and go off-box
# only to EU storage you control (Hetzner backups / Storage Box).
set -euo pipefail
cd "$(dirname "$0")"
DEST=${BACKUP_DIR:-/var/backups/cubeats}
KEEP_DAYS=${BACKUP_KEEP_DAYS:-14}
COMPOSE=(docker compose --env-file .env.production -f docker-compose.prod.yml)
umask 077
mkdir -p "$DEST"
ts=$(date -u +%Y%m%dT%H%M%SZ)

"${COMPOSE[@]}" exec -T postgres pg_dump -U cubeats -d cubeats -Fc > "$DEST/db-$ts.dump.part"
mv "$DEST/db-$ts.dump.part" "$DEST/db-$ts.dump"
docker run --rm -v cubeats_media:/media:ro -v cubeats_private_media:/private_media:ro alpine \
  tar -czf - -C / media private_media > "$DEST/files-$ts.tar.gz.part"
mv "$DEST/files-$ts.tar.gz.part" "$DEST/files-$ts.tar.gz"

find "$DEST" -type f \( -name 'db-*.dump' -o -name 'files-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
find "$DEST" -type f -name '*.part' -delete
echo "Backup written: $DEST/db-$ts.dump, $DEST/files-$ts.tar.gz"
