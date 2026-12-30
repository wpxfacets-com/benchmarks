# WPXFacets Reproducible WooCommerce Filtering Benchmark

Reproducible catalog generator, correctness gate, and performance benchmark harness comparing
WooCommerce faceted filtering and search architectures on identical hardware and datasets:

- **WPXFacets Core (Free / Local)** — native WordPress/WooCommerce SQL query path
- **WPXFacets Managed** — standalone `es-gateway` + dedicated Elasticsearch 8.19 (with automatic WP Query fallback)
- **FacetWP** — dedicated local MySQL index table (`facetwp_index`)
- **ElasticPress** — WordPress Elasticsearch connector pointed at an identical Elasticsearch 8.19 instance

## Editorial & methodological contract

The benchmark follows the disclosure rules in WPXFacets' `claims-and-evidence.md` (`XFT-77`):

1. **Deterministic synthetic catalog (zero customer data):** seeded generator producing repeatable
   `1k`, `10k`, and `50k` parent-product catalogs (~35% variable products with 4–6 variations and
   mixed variation-level stock, hierarchical categories, medium/high-cardinality brands, colors,
   sizes, prices, ratings, SKUs, EANs, and DACH/English titles).
2. **Clean SQL snapshot per profile:** every plugin mode starts from the exact same database
   snapshot with only the tested plugin active (never multiple filtering plugins active together).
3. **Correctness gate before timing:** before collecting latency samples, `harness/correctness.py`
   verifies parent product IDs, total counts, disjunctive facet counts, variation-level stock
   filtering, and combined search + facet results against mathematical ground truth derived from
   the generated catalog. Failed comparisons are marked diagnostic and excluded from latency charts.
4. **Full latency & resource reporting:**
   - Full indexing, reindexing 100 unchanged parents, repeated price and stock changes, and separate index storage.
   - One sequential restart phase and warm `p50`, `p95`, `p99`, errors and fallbacks over 50 samples per scenario by default.
   - Separate server/AJAX latency (`harness/bench_http.py`) and browser-visible interaction time
     (`harness/bench_browser.mjs`).
   - Concurrency sweep on S2 and S4 at `c=1, 5, 10`, at least 40 requests per level at 10k and 50k.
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

## Reading a run

Rebuild each profile with `scripts/build-catalog.sh` before using this harness. The wrapper
`scripts/catalog-truth.php` keeps the generator’s strict ID sets and the first seeded variable
parents in schema v2 ground truth. Earlier snapshots lack this evidence. Use a fresh run tag.
Run `python3 -m unittest discover -s harness` for offline checks and
`python3 harness/report.py --run-dir results/local-dev` to summarize new local runs.

- **Preflight** checks HTTP and unexpected fallbacks, exact S2 totals and ordered page IDs,
  a valid nonempty S4 grid and the ElasticPress widgets and controls where applicable.
  Other capability failures remain measurable. Only passing scenarios qualify for comparisons.
  S4 relevance has no reference order. S5 checks every page, including duplicate IDs and
  seeded parents with unavailable Black + M and available Navy + M. A `gte` lower bound of
  `10,000` is accepted on non-S5 scenarios when expected totals are `>= 10,000` (default
  Elasticsearch `track_total_hits: 10000`), and rejected on smaller totals or S5. Missing
  expected-zero buckets count as zero only when other brand data was parsed.
- **Eligibility and sort** use WooCommerce stock visibility and date order, except S4 relevance
  and S6 price. WPXFacets uses `published-desc` natively (`post_date` in both Core SQL and
  Managed ES) and deterministic `price` + `ID` tie-breaking. FacetWP indexes all stock states
  and uses `woo/price` for both slider sources with `compare_type=intersect`. Its native
  WooCommerce integration stores minimum and maximum prices. S6 and subsequent S5 pages use soft refresh.
- **ElasticPress** uses Storefront’s sidebar and a parent stock meta query. The primary run
  requires effective `all` after sync. Untimed controls compare it with a request-scoped
  `any` override on S2, S2 plus one brand, S3 and the category archive alternative.
  See `correctness.json` and `elasticpress_queries.json` for outcomes and ES queries.
- **Timing** starts S1 after one service restart without a WordPress readiness request.
  S2–S6 follow sequentially. Response bytes are decoded body sizes. The concurrency sweep
  excludes invalid grids from successful throughput. Chrome records real Footwear clicks
  through a paint boundary with active state and grid IDs verified on apply and reset.
- **Outages** stop ES for C5a and pause ES for C5b on both engines. Three requests per
  condition separate the first failure from retries. The gateway shares the ES network
  namespace, so C5a may interrupt its connectivity. The harness checks recovery before C5b.
- **Updates** follow all storefront tests. Three rounds change 100 simple products by EUR 1
  and toggle stock. WooCommerce saves include plugin hooks. Explicit reindex time is separate.
  The script restores original prices and stock and reindexes in a finally block.

Local runs are validation only. For a dedicated VPS run, export `FACETWP_VERSION` or
`ELASTICPRESS_VERSION` for the tested competitor. The manifest checks installed versions
against these pins and records the exact tested versions in every run artifact.

## Directory layout

- `config/` — catalog profiles (`1k`, `10k`, `50k`), scenarios (`S1`–`S6`), manifest template
- `docker/` — Nginx TLS edge, PHP-FPM pool configs, local benchmark control-plane stub, MU-plugin bridge
- `generator/` — deterministic seeded WooCommerce catalog generator + ground-truth calculator
- `harness/` — correctness gate, HTTP/AJAX latency & concurrency runner, Chromium browser runner, report/chart generator
- `scripts/` — repeatable bootstrap, snapshot, mode-switching, and end-to-end orchestration scripts
- `results/` — official sanitized VPS results (CSV, JSON, hardware/version manifests)
- `.tmp/` — gitignored local runtime, ephemeral keys, plugin staging, and SQL snapshots
