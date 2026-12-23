#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$ROOT_DIR/.tmp"
TLS_DIR="$TMP_DIR/tls"
GW_STAGE="$TMP_DIR/es-gateway"
ANALYSIS_DIR="$TMP_DIR/es-analysis"

XFACETS_SERVER_DIR="${XFACETS_SERVER_DIR:-/home/alex/work/sites/wpxfacets.com/wp-content/plugins/xfacets-server}"
GW_SRC="$XFACETS_SERVER_DIR/services/es-gateway"
DE_SRC="$XFACETS_SERVER_DIR/includes/.config/ansible/roles/elasticserver/files/analysis/de-v2"

mkdir -p "$TLS_DIR" "$TMP_DIR/wp-root" "$TMP_DIR/artifacts" "$TMP_DIR/snapshots" "$TMP_DIR/plugins" "$ANALYSIS_DIR"
chmod 0777 "$TMP_DIR/artifacts"

echo "==> 1. Preparing German analyzer artifacts (if available locally)"
if [[ -f "$DE_SRC/de_DR.xml" && -f "$DE_SRC/de_words.txt" ]]; then
  cp -f "$DE_SRC/de_DR.xml" "$ANALYSIS_DIR/de_DR.xml"
  cp -f "$DE_SRC/de_words.txt" "$ANALYSIS_DIR/de_words.txt"
  chmod 0644 "$ANALYSIS_DIR/de_DR.xml" "$ANALYSIS_DIR/de_words.txt"
  echo "    Copied de-v2 analyzer artifacts into .tmp/es-analysis/"
else
  echo "    Note: de-v2 artifacts not found at $DE_SRC (German decompounding disabled in ES)"
fi

echo "==> 2. Generating ephemeral local TLS CA & server certs (bench-es / bench-cp)"
if [[ ! -f "$TLS_DIR/bench-ca.crt" ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
    -keyout "$TLS_DIR/bench-ca.key" \
    -out "$TLS_DIR/bench-ca.crt" \
    -subj "/CN=XFT77 Benchmark Ephemeral CA" >/dev/null 2>&1
fi

for host in bench-es.wpxfacets.com bench-cp.wpxfacets.com; do
  if [[ ! -f "$TLS_DIR/${host}.crt" ]]; then
    cat > "$TLS_DIR/${host}.ext" <<EOF
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:${host}
EOF
    openssl req -newkey rsa:2048 -nodes \
      -keyout "$TLS_DIR/${host}.key" \
      -out "$TLS_DIR/${host}.csr" \
      -subj "/CN=${host}" >/dev/null 2>&1
    openssl x509 -req -days 30 \
      -in "$TLS_DIR/${host}.csr" \
      -CA "$TLS_DIR/bench-ca.crt" \
      -CAkey "$TLS_DIR/bench-ca.key" \
      -CAcreateserial \
      -out "$TLS_DIR/${host}.crt" \
      -extfile "$TLS_DIR/${host}.ext" >/dev/null 2>&1
    rm -f "$TLS_DIR/${host}.csr" "$TLS_DIR/${host}.ext"
  fi
done

# Build a combined CA bundle (system roots + ephemeral benchmark CA) so PHP/WP verify TLS cleanly.
SYSTEM_CA="/etc/ssl/certs/ca-certificates.crt"
if [[ -f "$SYSTEM_CA" ]]; then
  cat "$SYSTEM_CA" "$TLS_DIR/bench-ca.crt" > "$TLS_DIR/ca-bundle.pem"
else
  cp "$TLS_DIR/bench-ca.crt" "$TLS_DIR/ca-bundle.pem"
fi
chmod 0644 "$TLS_DIR"/*.crt "$TLS_DIR/ca-bundle.pem" "$TLS_DIR"/*.key

echo "==> 3. Generating ephemeral Ed25519 benchmark entitlement keypair"
KID="bench-2026-12"
if [[ ! -f "$TLS_DIR/ed25519-private.b64" || ! -f "$TLS_DIR/ed25519-public.b64url" ]]; then
  php -r '
    $kp = sodium_crypto_sign_keypair();
    $sk = sodium_crypto_sign_secretkey($kp);
    $pk = sodium_crypto_sign_publickey($kp);
    file_put_contents($argv[1], base64_encode($sk));
    file_put_contents($argv[2], rtrim(strtr(base64_encode($pk), "+/", "-_"), "="));
  ' "$TLS_DIR/ed25519-private.b64" "$TLS_DIR/ed25519-public.b64url"
  chmod 0644 "$TLS_DIR/ed25519-public.b64url"
  chmod 0644 "$TLS_DIR/ed25519-private.b64"
fi
PUB_B64URL="$(tr -d '\r\n' < "$TLS_DIR/ed25519-public.b64url")"

echo "==> 4. Staging production-faithful es-gateway into .tmp/es-gateway/"
if [[ ! -f "$GW_STAGE/vendor/autoload.php" ]]; then
  rm -rf "$GW_STAGE"
  mkdir -p "$GW_STAGE"
  cp -a "$GW_SRC/composer.json" "$GW_SRC/composer.lock" "$GW_SRC/VERSION" "$GW_SRC/config" "$GW_SRC/public" "$GW_SRC/src" "$GW_STAGE/"
  if command -v composer >/dev/null 2>&1; then
    composer --working-dir="$GW_STAGE" install --no-dev --no-interaction --prefer-dist --classmap-authoritative
  else
    docker run --rm -v "$GW_STAGE:/app" -w /app php:8.4-cli-bookworm sh -c \
      "curl -sS https://getcomposer.org/installer | php -- --install-dir=/usr/local/bin --filename=composer && composer install --no-dev --no-interaction --prefer-dist --classmap-authoritative"
  fi
fi
GW_VERSION="$(tr -d '\r\n' < "$GW_STAGE/VERSION")"
echo "    Staged es-gateway $GW_VERSION"

echo "==> 5. Writing .tmp/bench.env"
if [[ -f "$TMP_DIR/bench.env" ]]; then
  echo "    Preserving existing .tmp/bench.env (updating public keys JSON only if needed)"
else
  DB_PASS="$(openssl rand -hex 16)"
  DB_ROOT="$(openssl rand -hex 16)"
  ES_PASS="$(openssl rand -hex 16)"
  cat > "$TMP_DIR/bench.env" <<EOF
BENCH_MARIADB_IMAGE=mariadb:11.4
BENCH_ES_IMAGE=docker.elastic.co/elasticsearch/elasticsearch:8.19.17
BENCH_PHP_FPM_IMAGE=wpxfacets-runtime:20261120-demo-8.4.28
BENCH_NGINX_IMAGE=wpxfacets-runtime:20261120-finance-web-1.30.7
BENCH_HTTP_PORT=18080
BENCH_CACHE_SERVER_ID=9999
BENCH_ED25519_KID=${KID}
BENCH_DB_NAME=bench_wp
BENCH_DB_USER=bench_wp
BENCH_DB_PASSWORD=${DB_PASS}
BENCH_DB_ROOT_PASSWORD=${DB_ROOT}
BENCH_ES_PASSWORD=${ES_PASS}
BENCH_ES_JAVA_OPTS="-Xms1g -Xmx1g"
BENCH_GATEWAY_PUBLIC_KEYS_JSON='{"${KID}":"${PUB_B64URL}"}'
EOF
  chmod 0600 "$TMP_DIR/bench.env"
fi

echo "==> Bootstrap complete. Start stack with:"
echo "    docker compose -p xft77-bench --env-file .tmp/bench.env -f compose.local.yaml up -d"
