# WPXFacets Benchmarks — Agent Guide

This repository contains the reproducible WooCommerce product filtering and search benchmark suite
for WPXFacets (`XFT-77`), covering WPXFacets Core (local WP Query), WPXFacets Managed
(Gateway + Elasticsearch), FacetWP, and ElasticPress.

## Mandatory boundaries

1. **Docker isolation (CRITICAL):**
   - Always use the dedicated Compose project name `xft77-bench` (`docker compose -p xft77-bench -f compose.local.yaml ...`).
   - NEVER stop, restart, modify, or prune Docker containers, networks, volumes, or images outside
     the `xft77-bench` prefix. Protected M5, Orchestrator V2, and AI Search laboratory resources are
     tracked in `/home/alex/work/work-documents-git/wpxfacets.com/ops/local-lab-resources.md`.
2. **No commercial third-party plugin code in Git:**
   - Never commit FacetWP, ElasticPress, WooCommerce, or WordPress core files into this repository.
   - Stage third-party plugins strictly inside `.tmp/plugins/` (ignored by Git).
3. **No customer data, secrets, or production credentials:**
   - All catalogs are deterministically generated synthetic data (`generator/generate_catalog.php`).
   - Ephemeral TLS CAs and Ed25519 signing keys belong strictly in `.tmp/tls/`.
4. **Evidence and claims discipline:**
   - Follow `/home/alex/work/work-documents-git/wpxfacets.com/public-docs/blog/claims-and-evidence.md`
     and `how-to-write-articles.md`.
   - Local Docker runs are for harness development and validation only (`results/local-*`).
   - Official published numbers must come from a clean dedicated benchmark VPS with full hardware,
     version, cold/warm, p50/p95/p99, error/fallback, and correctness-gate disclosures.
   - Never publish benchmark results using an outdated competitor version (e.g., FacetWP 4.3.3 from
     2024 is strictly for local harness wiring; official published runs require the current release).
