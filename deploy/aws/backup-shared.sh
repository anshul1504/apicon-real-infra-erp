#!/usr/bin/env bash
# Daily BridgeLink backup on the shared small server: database dump + uploaded files. Keeps 14 days on the server and
# copies to S3 when BACKUP_BUCKET is set in .env.production (prefix bridgelink/).
# cron:  30 3 * * * $HOME/bridgelink/deploy/aws/backup-shared.sh >> $HOME/bridgelink-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/../.."
ENV=deploy/aws/.env.production
BACKUP_BUCKET=$(grep "^BACKUP_BUCKET=" "$ENV" | cut -d= -f2- || true)  # not sourced: values like "Name <mail>" are not shell-safe
DC="docker compose -f deploy/aws/docker-compose.prod.yml -f deploy/aws/docker-compose.shared.yml --env-file $ENV"
day=$(date +%F); out=$HOME/bridgelink-backups; mkdir -p "$out"; chmod 700 "$out"
$DC exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$out/db-$day.dump"
$DC exec -T backend tar -C /app -czf - media > "$out/files-$day.tar.gz"
find "$out" -type f -mtime +14 -delete
if [ -n "${BACKUP_BUCKET:-}" ]; then aws s3 sync "$out" "s3://$BACKUP_BUCKET/bridgelink/" --only-show-errors; fi
echo "bridgelink backup $day done"
