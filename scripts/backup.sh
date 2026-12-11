#!/usr/bin/env bash
# NFR-04 nightly backup: encrypted PostgreSQL dump + reconciliation fingerprint, recorded on the System health dashboard (IT-04).
# Usage: BACKUP_PASSPHRASE=… scripts/backup.sh [backup_dir]       (schedule every night; WAL archiving covers the 15-min RPO in production)
# The passphrase comes from the secret manager / environment — never commit it.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${BACKUP_PASSPHRASE:?Set BACKUP_PASSPHRASE (from the secret manager)}"
DIR="${1:-${BACKUP_DIR:-./backups}}"; mkdir -p "$DIR"; chmod 700 "$DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"; OUT="$DIR/bridgelink-$STAMP.dump.enc"
record() { docker compose exec -T backend python manage.py record_backup "$@" >/dev/null || true; }
trap 'record --status failed --location "$OUT" --note "backup.sh failed at line $LINENO"' ERR
docker compose exec -T db pg_dump -U buildsmart -d buildsmart -Fc | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -out "$OUT"
docker compose exec -T backend python manage.py backup_fingerprint 2>/dev/null | tail -1 > "$OUT.fingerprint.json"
shasum -a 256 "$OUT" | awk '{print $1}' > "$OUT.sha256"
SIZE=$(wc -c < "$OUT" | tr -d ' ')
trap - ERR
record --status ok --size "$SIZE" --location "$OUT" --note "sha256 $(cat "$OUT.sha256" | cut -c1-16)…"
echo "Backup OK: $OUT ($SIZE bytes)"
