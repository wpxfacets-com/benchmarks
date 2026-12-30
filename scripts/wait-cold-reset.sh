#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" != "--recover-es" ]]; then
  docker restart xft77-bench-mariadb xft77-bench-es xft77-bench-wordpress >/dev/null
  for attempt in $(seq 1 40); do
    if docker exec xft77-bench-mariadb healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1; then
      break
    fi
    if (( attempt == 40 )); then echo "MariaDB unavailable" >&2; exit 1; fi
    sleep 1
  done
fi

# Wait until Elasticsearch reports green/yellow.
for attempt in $(seq 1 60); do
  if docker exec xft77-bench-es sh -c 'curl --max-time 3 -fsS -u "elastic:${ELASTIC_PASSWORD}" http://127.0.0.1:9200/_cluster/health | grep -Eq "green|yellow"' >/dev/null 2>&1; then
    break
  fi
  if (( attempt == 60 )); then echo "Elasticsearch unavailable" >&2; exit 1; fi
  sleep 1
done

# Restart es-gateway (shares ES network namespace) and wait for /readyz HTTP 200.
docker restart xft77-bench-es-gateway >/dev/null
# Re-resolve FastCGI upstream addresses after the namespace restart.
docker exec xft77-bench-edge nginx -s reload
for _ in $(seq 1 30); do
  if docker exec xft77-bench-wordpress php -r '
    $ch = curl_init("https://bench-es.wpxfacets.com/readyz");
    curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CAINFO => "/etc/bench-tls/ca-bundle.pem", CURLOPT_TIMEOUT => 3]);
    curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    exit($code === 200 ? 0 : 1);
  ' >/dev/null 2>&1; then
    exit 0
  fi
  sleep 1
done
echo "Gateway unavailable after Elasticsearch restart" >&2
exit 1
