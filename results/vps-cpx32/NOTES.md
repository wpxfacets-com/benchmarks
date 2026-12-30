# Official Run Notes — `vps-cpx32` (2026-12-30)

## Environment & Verified Runtime Parameters

This official run executed on a clean, disposable Hetzner Cloud `CPX32` (`fsn1`, 4 vCPU AMD
EPYC-Genoa, 7.6 GiB RAM, 150 GB NVMe, Ubuntu 24.04) that was deleted immediately after syncing
these artifacts. Every per-mode `manifest.json` captures live container settings dynamically:

- **WordPress / WooCommerce / Theme:** WordPress `7.1.2`, WooCommerce `11.4.2`, Storefront `4.6.2`
  (`woocommerce_hide_out_of_stock_items = no`, `woocommerce_default_catalog_orderby = date`,
  `woocommerce_coming_soon = no`, `woocommerce_store_pages_only = no`).
- **Elasticsearch (`8.19.17`):** `ES_JAVA_OPTS="-Xms1536m -Xmx1536m"` (`1.5 GiB` JVM heap).
- **MariaDB (`11.4.14`):** `--innodb-buffer-pool-size=1G` (`1024M` verified via `SELECT @@innodb_buffer_pool_size`).
- **PHP (`8.4.28`):** `16` WordPress PHP-FPM workers (`wp-fpm-pool.conf`), `8` Gateway FPM workers.
- **WPXFacets (`0.2.3`, Gateway `0.28.8`):** installed from the exact published `v0.2.3` ZIP
  (SHA-256 `12d9d6523017db5a11f7ca77fbbbdf93b34c7843e0522b75516d3656546ebed3`), with opt-in
  `general.product.match_variations = true` and zero bridge query rewrites. WPXFacets' single-IP
  REST traffic guard was configured through its documented WordPress filters within plugin clamps
  (`600 req / 10 s`, `10` failures / `10.0 s` slow-query threshold) so single-client concurrency
  sweeps were not rate-limited.
- **ElasticPress (`5.3.7`):** installed from WordPress.org (`Search`, `WooCommerce`, `Facets`
  active; Storefront renders `sidebar-1` once, verified by `widgets_pass: true`; post-sync
  `match_type = all` verified via Features API; untimed `all` vs `any` + `S3_category_archive`
  controls archived in `elasticpress_queries.json`). S5 stock filtering uses a disclosed parent
  `_stock_status = instock` meta query baseline.
- **FacetWP (`4.3.3`):** tested with `wc_enable_variations = yes`, `wc_index_all = yes` (matching
  WooCommerce's out-of-stock visibility), `woo/price` slider with `source_other = woo/price` and
  `compare_type = intersect`, and native `soft_refresh = 1` on `S6` and subsequent `S5` pages.
- **Headless Chrome:** Google Chrome `159.0.8154.112`, viewport `1440x900`, `5` warm initial loads
  plus `10` real `Input.dispatchMouseEvent` clicks on the visible `Footwear` control (`5` apply +
  `5` reset), verifying active state and 12 valid grid product IDs across a double-rAF paint
  boundary.
- **Sampling & Concurrency:** `50` warm samples/scenario at `10k`, `30` warm samples/scenario at
  `50k`; balanced `S2 + S4` concurrency mix (`40` requests per concurrency level at `c = 1, 5, 10`);
  one single-restart sequential first-request pass (`S1`–`S6`); symmetric Elasticsearch outages
  (`C5a_es_stopped` and `C5b_es_paused`, `3` requests each) on both ES engines; and `3` post-run
  rounds of real `+EUR 1` price + stock-toggle mutations on `100` simple products followed by
  restoration.

## Verified Mode-Specific Observations

1. **WPXFacets (`0.2.3`, both Managed and Core Free) passed `6/6` correctness checks** at both
   `10k` and `50k` (`0/150` and `0/750` variation-stock traps, exact `S3` disjunctive counts, exact
   `S4` search+facet totals, deterministic `S6` price order). At `50k`, `S1` (`50,000`) and `S6`
   (`10,023`) returned Elasticsearch's default `track_total_hits: 10000` lower bound (`relation: gte`)
   on both ES engines, verified against `expected >= 10,000`.
2. **ElasticPress (`5.3.7`) `S3_multi_facet_disjunctive = 0` hits:** Verified in source
   (`includes/classes/Feature/Facets/Facets.php:687` and `Types/Taxonomy/FacetType.php:264–278`)
   and in archived `elasticpress_queries.json`. Under `match_type = all`, multi-brand `S3` returns
   `0` hits (`10k` and `50k`). Under the request-scoped `any` control, `S2 + Brand` widens instead
   of narrowing (`2,090 -> 2,423` at `10k`; `9,961 -> 10,000+` at `50k`) and `S3` leaks non-Footwear
   products; only a dedicated WooCommerce category archive combined with `any` reaches `199` / `839`.
3. **ElasticPress (`5.3.7`) `S5_variation_stock` parent-level overmatching:** Returns `259/71` at
   `10k` (`188` excess: all `150` seeded `Black + M` / `Navy + M` traps + `38` others) and
   `1,259/378` at `50k` (`881` excess: `815` unavailable combinations including all `750` seeded
   traps + `66` nonexistent combinations).
4. **FacetWP (`4.3.3`) `S4_search_plus_facets` `50k` truncation (`144/635`):** Verified in source
   (`facetwp/includes/facets/search.php:52–62`). Hardcoded `'posts_per_page' => 200` caps keyword
   matches (`845 -> 200`) before intersecting with Category and Price, dropping `77.3%` of valid
   results at `50k` (at `10k`, only `171` keyword hits existed, so `129/129` passed).
5. **FacetWP (`4.3.3`) `S5_variation_stock` binary stock trade-off (`239/71` at `10k`, `1,193/378`
   at `50k`):** Verified in source (`facetwp/includes/integrations/woocommerce/woocommerce.php:400,446-451`).
   `woo/stock_status` indexes only parent `product` posts, never `product_variation` rows. With
   `wc_index_all = yes` (required to match `woocommerce_hide_out_of_stock_items = no` on `S1–S4,S6`),
   FacetWP indexes out-of-stock variations too and leaks `168` false positives at `10k` (`150/150`
   traps) and `815` false positives at `50k` (`750/750` traps).
6. **FacetWP (`4.3.3`) `50k` CLI indexing memory:** Native `FWP()->indexer->index()` lacks periodic
   `wp_cache_flush()` and exhausted `2 GiB` PHP RAM during the initial `50k` build; our harness
   flushes object cache + GC every `1,000` posts, finishing `50k` (`491,596` rows, `80.2 MiB`) in
   `1,322.0 s` (`22.0 min`) at `257.6 MiB` peak PHP memory.
7. **Symmetric `C5` Elasticsearch outages (`Footwear` selected):** Both `C5a_es_stopped` and
   `C5b_es_paused` ran `3` requests each on both ES engines. WPXFacets Managed preserved the exact
   `Footwear` filter (`2,090/2,090` at `10k`, `9,961/9,961` at `50k`, `all_ids_in_footwear = true`
   on all `3/3` samples for both faults); ElasticPress lost the `ep_filter_product_cat` filter on
   every request (`10,000/2,090` at `10k`, `50,000/9,961` at `50k`, `all_ids_in_footwear = false`)
   and stalled `5.20 s` per request under `C5b_es_paused` vs Managed's `2.52 s` at `50k`.
