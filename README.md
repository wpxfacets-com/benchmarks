# WPXFacets Reproducible WooCommerce Filtering Benchmark

Reproducible catalog generator, correctness gate, and performance benchmark harness comparing
WooCommerce faceted filtering and search architectures on identical hardware and datasets:

- **WPXFacets Core (Free / Local)** — native WordPress/WooCommerce SQL query path
- **WPXFacets Managed** — standalone `es-gateway` + dedicated Elasticsearch 8.19 (with automatic WP Query fallback)
- **FacetWP** — dedicated local MySQL index table (`facetwp_index`)
- **ElasticPress** — WordPress Elasticsearch connector pointed at an identical Elasticsearch 8.19 instance

## Editorial & methodological contract

This benchmark satisfies the disclosure rules in WPXFacets' `claims-and-evidence.md` (`XFT-77`):

1. **Deterministic synthetic catalog (zero customer data):** seeded generator producing repeatable
   `1k`, `10k`, and `50k` parent-product catalogs (~35% variable products with 4–6 variations and
   mixed variation-level stock, hierarchical categories, medium/high-cardinality brands, colors,
   sizes, prices, ratings, SKUs, EANs, and DACH/English titles).
2. **Clean SQL snapshot per profile:** every plugin mode starts from the exact same database
   snapshot with only the tested plugin active (never multiple filtering plugins active together).
3. **Correctness gate before timing:** before collecting latency samples, `harness/correctness.py`
   verifies parent product IDs, total counts, disjunctive facet counts, variation-level stock
   filtering, and combined search + facet results against mathematical ground truth derived from
   the generated catalog. Any mismatch is reported explicitly alongside latency.
4. **Full latency & resource reporting:**
   - Full reindex duration, incremental update latency (100-product ERP batch), and DB/ES storage footprint.
   - Cold and warm `p50`, `p95`, `p99`, error rate, and fallback rate across 50 samples per scenario.
   - Separate server/AJAX latency (`harness/bench_http.py`) and browser-visible interaction time
     (`harness/bench_browser.mjs`).
   - Concurrency sweep (`c=1, 5, 10`).
   - Explicit Elasticsearch outage fallback verification.
5. **No commercial plugin code redistributed:** users supply their own licensed copy of FacetWP
   in `.tmp/plugins/facetwp/` when running the FacetWP mode; WordPress, WooCommerce, Storefront,
   and ElasticPress are fetched from official WordPress.org sources.

## Quick start (local harness validation)

```bash
# 1. Generate ephemeral local TLS CA + Ed25519 benchmark keys
./scripts/bootstrap-env.sh

# 2. Start isolated Docker stack (project: xft77-bench, port 127.0.0.1:18080)
docker compose -p xft77-bench --env-file .tmp/bench.env -f compose.local.yaml up -d

# 3. Bootstrap clean WordPress + WooCommerce + Storefront + plugins
./scripts/setup-wp.sh

# 4. Generate deterministic catalog + clean SQL snapshot + mathematical ground truth
./scripts/build-catalog.sh 1k

# 5. Switch to a mode, reindex, verify correctness gate, and run benchmark
./scripts/run-mode.sh xfacets-local 1k local-dev
./scripts/run-mode.sh xfacets-managed 1k local-dev
./scripts/run-mode.sh elasticpress 1k local-dev
./scripts/run-mode.sh facetwp 1k local-dev
```

## Directory layout

- `config/` — catalog profiles (`1k`, `10k`, `50k`), scenarios (`S1`–`S7`), manifest template
- `docker/` — Nginx TLS edge, PHP-FPM pool configs, local benchmark control-plane stub, MU-plugin bridge
- `generator/` — deterministic seeded WooCommerce catalog generator + ground-truth calculator
- `harness/` — correctness gate, HTTP/AJAX latency & concurrency runner, Chromium browser runner, report/chart generator
- `scripts/` — repeatable bootstrap, snapshot, mode-switching, and end-to-end orchestration scripts
- `results/` — official sanitized VPS results (CSV, JSON, hardware/version manifests)
- `.tmp/` — gitignored local runtime, ephemeral keys, plugin staging, and SQL snapshots
