#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-}"
PROFILE="${2:-1k}"
RUN_TAG="${3:-local-dev}"
SAMPLES="${4:-}"

if [[ -z "$MODE" ]]; then
  echo "Usage: $0 <xfacets-local|xfacets-managed|facetwp|elasticpress> <1k|10k|50k> [run-tag] [samples]" >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$ROOT_DIR/.tmp"
SNAP_FILE="$TMP_DIR/snapshots/catalog-${PROFILE}.sql.gz"
GT_FILE="$TMP_DIR/artifacts/ground-truth-${PROFILE}.json"
OUT_DIR="$ROOT_DIR/results/${RUN_TAG}/${PROFILE}/${MODE}"

# shellcheck disable=SC1091
source "$TMP_DIR/bench.env"

if ! python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1])).get("schema_version") != 2)' "$GT_FILE"; then
  echo "ERROR: Rebuild full ground truth with ./scripts/build-catalog.sh $PROFILE first." >&2
  exit 1
fi

if [[ ! -f "$SNAP_FILE" ]]; then
  echo "ERROR: Missing clean SQL snapshot $SNAP_FILE. Run ./scripts/build-catalog.sh $PROFILE first." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"

wp_exec() {
  docker exec -u www-data xft77-bench-wordpress wp --path=/var/www/html "$@"
}

echo "================================================================="
echo " XFT-77 Benchmark Run: mode=${MODE} | profile=${PROFILE} | tag=${RUN_TAG}"
echo "================================================================="

echo "==> 1. Restoring clean MariaDB snapshot ($SNAP_FILE)"
docker exec -i xft77-bench-mariadb mariadb \
  -u"${BENCH_DB_USER}" -p"${BENCH_DB_PASSWORD}" "${BENCH_DB_NAME}" \
  -e "DROP DATABASE IF EXISTS \`${BENCH_DB_NAME}\`; CREATE DATABASE \`${BENCH_DB_NAME}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
gzip -dc "$SNAP_FILE" | docker exec -i xft77-bench-mariadb mariadb \
  -u"${BENCH_DB_USER}" -p"${BENCH_DB_PASSWORD}" "${BENCH_DB_NAME}"

echo "==> 2. Resetting Elasticsearch indices, gateway state, and cp-stub state"
# Delete non-system ES indices cleanly.
docker exec xft77-bench-es sh -c '
  for idx in $(curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_cat/indices?h=index" | grep -v "^\." || true); do
    curl -fsS -u "elastic:${ELASTIC_PASSWORD}" -XDELETE "http://127.0.0.1:9200/${idx}" >/dev/null || true
  done
  for syn in $(curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "http://127.0.0.1:9200/_synonyms" | grep -oE "\"id\":\"[^\"]+\"" | cut -d"\"" -f4 || true); do
    curl -fsS -u "elastic:${ELASTIC_PASSWORD}" -XDELETE "http://127.0.0.1:9200/_synonyms/${syn}" >/dev/null || true
  done
'
docker exec xft77-bench-es-gateway sh -c "rm -rf /var/lib/xfacets-es-gateway/* /run/lock/* && chown -R www-data:www-data /var/lib/xfacets-es-gateway /run/lock"
docker exec xft77-bench-cp-stub sh -c "rm -rf /var/lib/bench-cp/* && chown -R www-data:www-data /var/lib/bench-cp"

echo "==> 3. Syncing benchmark MU-plugin and activating ONLY the target plugin for mode '$MODE'"
docker cp "$ROOT_DIR/docker/mu-plugins/xft77-bench-bridge.php" xft77-bench-wordpress:/var/www/html/wp-content/mu-plugins/xft77-bench-bridge.php
docker exec xft77-bench-wordpress chown www-data:www-data /var/www/html/wp-content/mu-plugins/xft77-bench-bridge.php
wp_exec plugin deactivate xfacets elasticpress facetwp 2>/dev/null || true
case "$MODE" in
  xfacets-local|xfacets-managed)
    wp_exec plugin activate xfacets
    ;;
  facetwp)
    if ! wp_exec plugin is-installed facetwp >/dev/null 2>&1; then
      echo "ERROR: FacetWP is not staged in .tmp/wp-root/wp-content/plugins/facetwp." >&2
      exit 1
    fi
    wp_exec plugin activate facetwp
    ;;
  elasticpress)
    wp_exec plugin activate elasticpress
    ;;
  *)
    echo "ERROR: Unknown mode $MODE" >&2
    exit 1
    ;;
esac

echo "==> 4. Restarting WordPress PHP-FPM for clean OPcache"
docker restart xft77-bench-wordpress >/dev/null
sleep 2

echo "==> 5. Configuring mode & running full + incremental indexing"
docker cp "$ROOT_DIR/scripts/configure-mode.php" xft77-bench-wordpress:/tmp/configure-mode.php
wp_exec eval-file /tmp/configure-mode.php "$MODE" "/srv/bench-artifacts/indexing-${MODE}-${PROFILE}.json"
cp -f "$TMP_DIR/artifacts/indexing-${MODE}-${PROFILE}.json" "$OUT_DIR/indexing.json"

# Reload PHP-FPM once more so OPcache warms cleanly after plugin setup.
docker restart xft77-bench-wordpress >/dev/null
sleep 2

BASE_URL="http://127.0.0.1:${BENCH_HTTP_PORT:-18080}"

echo "==> 6. Recording runtime hardware & version manifest"
docker cp "$ROOT_DIR/scripts/runtime-settings.php" xft77-bench-wordpress:/tmp/runtime-settings.php
python3 "$ROOT_DIR/harness/collect_manifest.py" \
  --mode "$MODE" \
  --profile "$PROFILE" \
  --run-tag "$RUN_TAG" \
  --ground-truth "$GT_FILE" \
  --out "$OUT_DIR/manifest.json"

echo "==> 7. Running Correctness Gate BEFORE timing"
python3 "$ROOT_DIR/harness/correctness.py" \
  --base-url "$BASE_URL" \
  --mode "$MODE" \
  --scenarios "$ROOT_DIR/config/scenarios.json" \
  --ground-truth "$GT_FILE" \
  --out "$OUT_DIR/correctness.json"

echo "==> 8. Running Cold & Warm HTTP/AJAX latency + Concurrency sweep"
SAMPLE_ARGS=()
if [[ -n "$SAMPLES" ]]; then
  SAMPLE_ARGS=(--samples "$SAMPLES")
fi
if [[ -n "${CONC_REQUESTS:-}" ]]; then
  SAMPLE_ARGS+=(--conc-requests "$CONC_REQUESTS")
fi
python3 "$ROOT_DIR/harness/bench_http.py" \
  --base-url "$BASE_URL" \
  --mode "$MODE" \
  --scenarios "$ROOT_DIR/config/scenarios.json" \
  --ground-truth "$GT_FILE" \
  --out-dir "$OUT_DIR" \
  --cold-reset-cmd "$ROOT_DIR/scripts/wait-cold-reset.sh" \
  "${SAMPLE_ARGS[@]}"

if [[ "${SKIP_BROWSER:-0}" != "1" ]]; then
  echo "==> 9. Running Browser-visible interaction timing (headless Chrome CDP)"
  node "$ROOT_DIR/harness/bench_browser.mjs" \
    --base-url "$BASE_URL" \
    --mode "$MODE" \
    --ground-truth "$GT_FILE" \
    --out "$OUT_DIR/browser.json"
fi

if [[ "$MODE" == "xfacets-managed" || "$MODE" == "elasticpress" ]]; then
  echo "==> 10. Running matched Elasticsearch outages"
  # Arm cleanup before injection so an interrupt during docker stop/pause is safe.
  recover_es() {
    case "$outage" in
      C5a_es_stopped)
        docker start xft77-bench-es >/dev/null
        "$ROOT_DIR/scripts/wait-cold-reset.sh" --recover-es
        ;;
      C5b_es_paused)
        docker unpause xft77-bench-es >/dev/null
        ;;
    esac
    outage=""
  }

  outage=""
  trap recover_es EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  trap 'exit 129' HUP
  for outage in C5a_es_stopped C5b_es_paused; do
    if [[ "$outage" == C5a_es_stopped ]]; then
      docker stop xft77-bench-es >/dev/null
    else
      docker pause xft77-bench-es >/dev/null
    fi
    sleep 1
    timeout --kill-after=5s 55s python3 "$ROOT_DIR/harness/correctness.py" \
      --base-url "$BASE_URL" \
      --mode "$MODE" \
      --scenarios "$ROOT_DIR/config/scenarios.json" \
      --ground-truth "$GT_FILE" \
      --outage-check "$outage" \
      --outage-check-out "$OUT_DIR/outage-c5.json"
    recover_es
  done
  trap - EXIT INT TERM HUP
fi

echo "==> 11. Measuring repeated price and stock changes after storefront tests"
docker cp "$ROOT_DIR/scripts/measure-updates.php" xft77-bench-wordpress:/tmp/measure-updates.php
wp_exec eval-file /tmp/measure-updates.php "/srv/bench-artifacts/indexing-${MODE}-${PROFILE}.json"
cp -f "$TMP_DIR/artifacts/indexing-${MODE}-${PROFILE}.json" "$OUT_DIR/indexing.json"

echo "==> Run complete! Artifacts written to: $OUT_DIR"
