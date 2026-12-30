#!/usr/bin/env bash
set -euo pipefail

PROFILE="${1:-1k}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$ROOT_DIR/.tmp"
SNAP_DIR="$TMP_DIR/snapshots"
ART_DIR="$TMP_DIR/artifacts"

# shellcheck disable=SC1091
source "$TMP_DIR/bench.env"

mkdir -p "$SNAP_DIR" "$ART_DIR"
chmod 0777 "$ART_DIR"

echo "==> 1. Ensuring all filtering plugins are deactivated before generating clean base snapshot"
docker exec -u www-data xft77-bench-wordpress wp --path=/var/www/html plugin deactivate xfacets elasticpress facetwp 2>/dev/null || true

echo "==> 2. Running deterministic catalog generator for profile '$PROFILE'"
docker cp "$ROOT_DIR/scripts/catalog-truth.php" xft77-bench-wordpress:/tmp/catalog-truth.php
docker exec -u www-data xft77-bench-wordpress wp --path=/var/www/html eval-file \
  /tmp/catalog-truth.php \
  "$PROFILE" \
  "/srv/bench-artifacts/ground-truth-${PROFILE}.json"

echo "==> 3. Exporting clean MariaDB snapshot to .tmp/snapshots/catalog-${PROFILE}.sql.gz"
docker exec xft77-bench-mariadb mariadb-dump \
  -u"${BENCH_DB_USER}" -p"${BENCH_DB_PASSWORD}" \
  --single-transaction --quick --routines --triggers \
  "${BENCH_DB_NAME}" | gzip -c > "$SNAP_DIR/catalog-${PROFILE}.sql.gz"

SNAP_SIZE="$(du -h "$SNAP_DIR/catalog-${PROFILE}.sql.gz" | awk '{print $1}')"
echo "==> Clean snapshot ready: $SNAP_DIR/catalog-${PROFILE}.sql.gz ($SNAP_SIZE)"
echo "==> Ground truth ready:   $ART_DIR/ground-truth-${PROFILE}.json"
