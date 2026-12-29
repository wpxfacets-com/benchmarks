# Official Run Notes — `vps-cpx32` (2026-12-29)

## Environment & Actual Runtime Parameters

This official run executed on a clean, disposable Hetzner Cloud `CPX32` (`fsn1`, 4 vCPU AMD
EPYC-Genoa, 7.6 GiB RAM, 150 GB NVMe, Ubuntu 24.04) that was deleted immediately after syncing
these artifacts.

Actual container runtime settings used during all `10k` and `50k` runs:

- **Elasticsearch (`8.19.17`):** `ES_JAVA_OPTS="-Xms1536m -Xmx1536m"` (1.5 GiB JVM heap)
- **MariaDB (`11.4.14`):** `--innodb-buffer-pool-size=1G` (1 GiB InnoDB buffer pool)
- **PHP (`8.4.28`):** `16` WordPress PHP-FPM workers (`wp-fpm-pool.conf`), `8` Gateway FPM workers
- **WPXFacets (`0.2.2`, Gateway `0.28.8`):** installed from the exact published `v0.2.2` ZIP
  (SHA-256 `06db1448b74f92d6993303535e3973d681fff03be7ee8d2d07f29a66cc786e0f`), with opt-in
  `general.product.match_variations = true`. XFacets's single-IP REST traffic guard was configured
  through its documented WordPress filters within plugin clamps (`600 req / 10 s`, `10` failures /
  `10.0 s` slow-query threshold) so single-client concurrency testing was not rate-limited.
- **ElasticPress (`5.3.7`):** installed from WordPress.org (`Search`, `WooCommerce`, `Facets`
  enabled; default `match_type = all`).
- **FacetWP (`4.3.3`):** tested from the available licensed copy (`wc_enable_variations = yes`,
  matching 7 storefront facets). FacetWP `4.4` and `4.5` official changelogs were audited and
  showed no documented changes to `wp_facetwp_index` schema or WooCommerce query execution; a
  follow-up run on `4.5+` is planned.
- **Headless Chrome:** Google Chrome `159.0.8154.112`, viewport `1440x900`, `5` initial loads +
  `10` real facet clicks per mode.

> **Manifest clarification:** The per-mode `manifest.json` files inside `results/vps-cpx32/` were
> recorded before `harness/collect_manifest.py` was updated to inspect live container memory flags
> dynamically, so those historical JSON files still show the script's original template strings
> (`-Xms1g -Xmx1g`, `512M`, and `100000 / 60s`). The actual values applied on the `CPX32` host are
> the `1.5 GiB` ES heap, `1 GiB` MariaDB InnoDB buffer pool, and `600 req / 10 s` + `10.0 s`
> XFacets clamps documented above.

## Verified Mode-Specific Observations

1. **WooCommerce 11.4.1 Coming Soon mode:** Disabled explicitly (`woocommerce_coming_soon = no`,
   `woocommerce_store_pages_only = no`) before running all `10k` and `50k` modes so storefront
   HTML responses rendered real product grids rather than the Coming Soon splash page.
2. **ElasticPress `5.3.7` `S3_multi_facet_disjunctive = 0` hits:** Verified in source
   (`includes/classes/Feature/Facets/Facets.php:687` and `Types/Taxonomy/FacetType.php:264–278`).
   ElasticPress exposes only a global `match_type` (`all` vs `any`) with no per-facet `OR`
   combined with cross-facet `AND` out of the box.
3. **FacetWP `4.3.3` `50k` CLI memory limit:** FacetWP's native single-process indexer
   (`wp facetwp index` / `FWP()->indexer->index()`) exhausted `2 GiB` PHP RAM during the `50k`
   catalog build because its loop does not call `wp_cache_flush()`. `scripts/configure-mode.php`
   wraps FacetWP's own `manage_temp_table()` + `index_post()` loop with `wp_cache_flush()` and
   `gc_collect_cycles()` every `1,000` posts, completing `50k` indexing cleanly in `1,003.4 s`.
4. **FacetWP `4.3.3` `S4_search_plus_facets` `50k` truncation (`136/635`):** Verified in source
   (`facetwp/includes/facets/search.php:52–62`). FacetWP's default WordPress search facet
   hardcodes `'posts_per_page' => 200` before intersecting with active Category and Price facets,
   silently truncating `79%` of valid hits on `S4` at `50k` (whereas at `10k` only `129` total
   products matched `Wanderschuhe`, so the `200`-post cap was not hit).

