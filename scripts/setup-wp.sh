#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$ROOT_DIR/.tmp"
WP_DIR="$TMP_DIR/wp-root"

# shellcheck disable=SC1091
source "$TMP_DIR/bench.env"

XFACETS_SRC="${XFACETS_SRC:-/home/alex/work/sites/demo.wpxfacets.com/wp-content/plugins/xfacets}"
FACETWP_SRC="${FACETWP_SRC:-}"
SITE_URL="http://127.0.0.1:${BENCH_HTTP_PORT:-18080}"

wp_exec() {
  docker exec -u www-data xft77-bench-wordpress wp --path=/var/www/html "$@"
}

echo "==> 1. Ensuring wp-cli is available inside wordpress container (mounted or downloaded)"
if ! docker exec xft77-bench-wordpress sh -c "command -v wp >/dev/null 2>&1"; then
  if [[ -x /usr/local/bin/wp ]]; then
    docker cp /usr/local/bin/wp xft77-bench-wordpress:/usr/local/bin/wp
    docker exec xft77-bench-wordpress chmod +x /usr/local/bin/wp
  else
    docker exec xft77-bench-wordpress sh -c "curl -fsSL https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar -o /usr/local/bin/wp && chmod +x /usr/local/bin/wp"
  fi
fi

# Make sure wp-root is writable by www-data inside the container
docker exec xft77-bench-wordpress chown -R www-data:www-data /var/www/html

echo "==> 2. Downloading & installing clean WordPress if missing"
if [[ ! -f "$WP_DIR/wp-load.php" ]]; then
  wp_exec core download --locale=en_US --force
fi

if [[ ! -f "$WP_DIR/wp-config.php" ]]; then
  wp_exec config create \
    --dbname="${BENCH_DB_NAME}" \
    --dbuser="${BENCH_DB_USER}" \
    --dbpass="${BENCH_DB_PASSWORD}" \
    --dbhost="mariadb" \
    --dbprefix="wp_" \
    --skip-check \
    --extra-php <<'PHP'
define( 'WP_DEBUG', false );
define( 'WP_DEBUG_LOG', true );
define( 'WP_DEBUG_DISPLAY', false );
define( 'WP_MEMORY_LIMIT', '512M' );
define( 'WP_MAX_MEMORY_LIMIT', '512M' );
define( 'DISABLE_WP_CRON', true );
define( 'EP_HOST', 'http://elastic:' . getenv('BENCH_ES_PASSWORD') . '@elasticsearch:9200' );
PHP
fi

if ! wp_exec core is-installed >/dev/null 2>&1; then
  wp_exec core install \
    --url="$SITE_URL" \
    --title="XFT-77 Benchmark Store" \
    --admin_user="benchadmin" \
    --admin_password="bench-local-password-not-prod" \
    --admin_email="bench@example.invalid" \
    --skip-email
fi

echo "==> 3. Installing MU-plugin bridge (strictly scoped to benchmark aliases + CA)"
docker exec xft77-bench-wordpress mkdir -p /var/www/html/wp-content/mu-plugins
docker cp "$ROOT_DIR/docker/mu-plugins/xft77-bench-bridge.php" xft77-bench-wordpress:/var/www/html/wp-content/mu-plugins/xft77-bench-bridge.php

echo "==> 4. Installing neutral theme (Storefront) & WooCommerce + ElasticPress"
wp_exec theme install storefront --activate --force || wp_exec theme activate storefront
wp_exec plugin install woocommerce --activate || wp_exec plugin activate woocommerce
wp_exec plugin install elasticpress --version=5.3.7 --force || wp_exec plugin install elasticpress

echo "==> 5. Staging XFacets plugin from $XFACETS_SRC (excluding .git)"
if [[ -d "$XFACETS_SRC" ]]; then
  docker exec xft77-bench-wordpress sh -c "rm -rf /var/www/html/wp-content/plugins/xfacets && mkdir -p /var/www/html/wp-content/plugins/xfacets"
  tar -C "$XFACETS_SRC" --exclude='.git' --exclude='.tmp' --exclude='node_modules' --exclude='tests' -cf - . \
    | docker exec -i xft77-bench-wordpress tar -C /var/www/html/wp-content/plugins/xfacets -xf -
fi

if [[ -n "$FACETWP_SRC" && -d "$FACETWP_SRC" ]]; then
  echo "==> 6. Staging user-supplied FacetWP plugin from $FACETWP_SRC (gitignored)"
  docker exec xft77-bench-wordpress sh -c "rm -rf /var/www/html/wp-content/plugins/facetwp && mkdir -p /var/www/html/wp-content/plugins/facetwp"
  tar -C "$FACETWP_SRC" --exclude='.git' -cf - . \
    | docker exec -i xft77-bench-wordpress tar -C /var/www/html/wp-content/plugins/facetwp -xf -
fi

docker exec xft77-bench-wordpress sh -c "find /var/www/html/wp-content/plugins -exec touch {} + && chown -R www-data:www-data /var/www/html/wp-content"

echo "==> 7. Configuring clean WooCommerce shop page & permalinks"
wp_exec rewrite structure '/%postname%/' --hard
wp_exec option update woocommerce_currency EUR
wp_exec option update woocommerce_calc_taxes no
wp_exec option update woocommerce_hide_out_of_stock_items no
wp_exec option update woocommerce_coming_soon no
wp_exec option update woocommerce_store_pages_only no
wp_exec option update posts_per_page 12

# Ensure WooCommerce core pages exist (Shop page)
SHOP_ID="$(wp_exec option get woocommerce_shop_page_id 2>/dev/null || echo "")"
if [[ -z "$SHOP_ID" || "$SHOP_ID" == "0" ]]; then
  SHOP_ID="$(wp_exec post create --post_type=page --post_title='Shop' --post_name='shop' --post_status=publish --porcelain)"
  wp_exec option update woocommerce_shop_page_id "$SHOP_ID"
fi
wp_exec option update show_on_front page
wp_exec option update page_on_front "$SHOP_ID"
wp_exec rewrite flush --hard

echo "==> 8. Ensuring gateway/cp-stub volume ownership & verifying health from WordPress container"
docker exec xft77-bench-es-gateway chown -R www-data:www-data /var/lib/xfacets-es-gateway /run/lock
docker exec xft77-bench-cp-stub chown -R www-data:www-data /var/lib/bench-cp
docker exec xft77-bench-wordpress php -r '
  $ca = "/etc/bench-tls/ca-bundle.pem";
  foreach (["https://bench-cp.wpxfacets.com/healthz", "https://bench-es.wpxfacets.com/readyz"] as $url) {
    $ch = curl_init($url);
    curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CAINFO => $ca, CURLOPT_TIMEOUT => 10]);
    $body = curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err  = curl_error($ch);
    curl_close($ch);
    echo "$url => HTTP $code $err $body\n";
    if ($code !== 200) exit(1);
  }
'

echo "==> WordPress benchmark site is ready at $SITE_URL"
