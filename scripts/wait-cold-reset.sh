#!/usr/bin/env bash
set -euo pipefail

docker restart xft77-bench-mariadb xft77-bench-es xft77-bench-wordpress >/dev/null

# Wait until MariaDB accepts connections.
for _ in $(seq 1 40); do
  if docker exec xft77-bench-mariadb healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

# Wait until Elasticsearch reports green/yellow.
for _ in $(seq 1 60); do
  if docker exec xft77-bench-es sh -c 'curl -fsS -u "elastic:${ELASTIC_PASSWORD}" http://127.0.0.1:9200/_cluster/health | grep -Eq "green|yellow"' >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

# Restart es-gateway (shares ES network namespace) and wait for /readyz HTTP 200.
docker restart xft77-bench-es-gateway >/dev/null
for _ in $(seq 1 30); do
  if docker exec xft77-bench-wordpress php -r '
    $ch = curl_init("https://bench-es.wpxfacets.com/readyz");
    curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CAINFO => "/etc/bench-tls/ca-bundle.pem", CURLOPT_TIMEOUT => 3]);
    curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    exit($code === 200 ? 0 : 1);
  ' >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
