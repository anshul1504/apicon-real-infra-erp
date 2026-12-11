#!/usr/bin/env bash
# NFR-04 restore drill: decrypt the latest (or given) backup into a throw-away staging database, reconcile journals, stock,
# evidence and outbox against the fingerprint taken at backup time, report the restore time (RTO), then drop the staging copy.
# Usage: BACKUP_PASSPHRASE=… scripts/restore-drill.sh [backup.dump.enc]
set -euo pipefail
cd "$(dirname "$0")/.."
: "${BACKUP_PASSPHRASE:?Set BACKUP_PASSPHRASE}"
FILE="${1:-$(ls -t ${BACKUP_DIR:-./backups}/*.dump.enc | head -1)}"
DB=buildsmart_restore_drill; T0=$(date +%s)
[ "$(shasum -a 256 "$FILE" | awk '{print $1}')" = "$(cat "$FILE.sha256")" ] || { echo "Checksum mismatch: $FILE"; exit 1; }
docker compose exec -T db psql -U buildsmart -d postgres -qc "DROP DATABASE IF EXISTS $DB" -c "CREATE DATABASE $DB"
openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE -in "$FILE" | docker compose exec -T db pg_restore -U buildsmart -d "$DB" --no-owner
GOT=$(docker compose exec -T -e POSTGRES_DB=$DB backend python manage.py backup_fingerprint --check 2>/dev/null | tail -1)
python3 - "$FILE.fingerprint.json" "$GOT" <<'PY'
import json, sys
want, got = json.load(open(sys.argv[1])), json.loads(sys.argv[2])
bad = [k for k in ('journals', 'stock', 'evidence') if want[k] != got[k]]
if want['outbox']['total'] != got['outbox']['total']: bad.append('outbox')
print('Reconciled: journals, stock, evidence, outbox' if not bad else f'MISMATCH in {bad}')
sys.exit(1 if bad else 0)
PY
SECS=$(( $(date +%s) - T0 ))
docker compose exec -T db psql -U buildsmart -d postgres -qc "DROP DATABASE $DB"
docker compose exec -T backend python manage.py record_backup --status ok --kind restore_drill --location "$FILE" --restore-tested --note "restore + reconcile in ${SECS}s (RTO target 4 h)" >/dev/null
echo "Restore drill OK in ${SECS}s"
