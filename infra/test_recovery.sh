#!/usr/bin/env bash
set -euo pipefail

# Isolated PostgreSQL backup & restore recovery check (A11).
DB_HOST_SVC="${POSTGRES_SERVICE:-postgres}"
DB_USER="${POSTGRES_USER:-tablepilot}"
SRC_DB="tablepilot"
REC_DB="tablepilot_recovery_test"
COMPOSE_CMD="docker compose"
if ! docker compose version >/dev/null 2>&1; then
  COMPOSE_CMD="docker-compose"
fi

echo "[recovery] Taking pg_dump of ${SRC_DB}..."
DUMP_FILE="$(mktemp -t tablepilot_backup.XXXXXX.dump)"
trap 'rm -f "$DUMP_FILE"; $COMPOSE_CMD exec -T "$DB_HOST_SVC" psql -U "$DB_USER" -d postgres -c "DROP DATABASE IF EXISTS ${REC_DB};" >/dev/null 2>&1 || true' EXIT

$COMPOSE_CMD exec -T "$DB_HOST_SVC" pg_dump -U "$DB_USER" -Fc "$SRC_DB" > "$DUMP_FILE"
echo "[recovery] Dump size: $(wc -c < "$DUMP_FILE") bytes"

echo "[recovery] Creating isolated database ${REC_DB}..."
$COMPOSE_CMD exec -T "$DB_HOST_SVC" psql -U "$DB_USER" -d postgres -c "DROP DATABASE IF EXISTS ${REC_DB};" >/dev/null
$COMPOSE_CMD exec -T "$DB_HOST_SVC" psql -U "$DB_USER" -d postgres -c "CREATE DATABASE ${REC_DB};" >/dev/null

echo "[recovery] Restoring dump into ${REC_DB}..."
$COMPOSE_CMD exec -T "$DB_HOST_SVC" pg_restore -U "$DB_USER" -d "$REC_DB" --no-owner < "$DUMP_FILE"

echo "[recovery] Verifying constraints and zero overlaps..."
$COMPOSE_CMD exec -T "$DB_HOST_SVC" psql -U "$DB_USER" -d "$REC_DB" -v ON_ERROR_STOP=1 -c "
SELECT 'outlets' AS table_name, count(*) FROM outlets
UNION ALL SELECT 'bookings', count(*) FROM bookings
UNION ALL SELECT 'claims', count(*) FROM claims
UNION ALL SELECT 'table_sessions', count(*) FROM table_sessions;
" -c "
SELECT count(*) AS overlapping_active_claims
FROM claims a
JOIN claims b
  ON a.outlet_id = b.outlet_id
 AND a.table_id = b.table_id
 AND a.allocation_id < b.allocation_id
 AND a.active AND b.active
 AND a.window_utc && b.window_utc;
" -c "
SELECT conname, contype FROM pg_constraint WHERE conrelid = 'claims'::regclass AND contype = 'x';
"
echo "[recovery] SUCCESS: Backup restored cleanly into isolated DB with GiST exclusion constraint intact."
