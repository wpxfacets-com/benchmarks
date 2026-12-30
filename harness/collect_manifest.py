#!/usr/bin/env python3
"""Collect complete hardware, software, and dataset disclosure manifest for a benchmark run."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
from pathlib import Path


def run_cmd(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=15)
        return out.strip()
    except Exception:  # noqa: BLE001
        return ""


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def ram_mib() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return kb // 1024
    except OSError:
        pass
    return 0


def wp_plugin_version(slug: str) -> str:
    return run_cmd(["docker", "exec", "-u", "www-data", "xft77-bench-wordpress", "wp", "--path=/var/www/html", "plugin", "get", slug, "--field=version"])


def pool_size(container: str) -> int | None:
    config = run_cmd(["docker", "exec", container, "cat", "/usr/local/etc/php-fpm.d/zzz-bench-pool.conf"])
    match = re.search(r"^pm\.max_children\s*=\s*(\d+)", config, re.M)
    return int(match[1]) if match else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--run-tag", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    gt = json.loads(Path(args.ground_truth).read_text())
    root = Path(__file__).resolve().parent.parent
    gw_ver_path = root / ".tmp" / "es-gateway" / "VERSION"
    gw_ver = gw_ver_path.read_text().strip() if gw_ver_path.is_file() else ""

    wp_ver = run_cmd(["docker", "exec", "-u", "www-data", "xft77-bench-wordpress", "wp", "--path=/var/www/html", "core", "version"])
    theme_ver = run_cmd(["docker", "exec", "-u", "www-data", "xft77-bench-wordpress", "wp", "--path=/var/www/html", "theme", "get", "storefront", "--field=version"])
    php_ver = run_cmd(["docker", "exec", "xft77-bench-wordpress", "php", "-r", "echo PHP_VERSION;"])
    db_ver = run_cmd(["docker", "exec", "xft77-bench-mariadb", "mariadb", "--version"])
    es_ver = run_cmd([
        "docker", "exec", "xft77-bench-es", "sh", "-c",
        'curl -fsS -u "elastic:${ELASTIC_PASSWORD}" http://127.0.0.1:9200 | grep -oE \'"number" : "[^"]+"\' | head -n1 | cut -d\'"\' -f4',
    ])

    es_heap_opts = run_cmd([
        "docker", "exec", "xft77-bench-es", "sh", "-c",
        'printf "%s" "${ES_JAVA_OPTS:-}"',
    ]) or None
    mariadb_bp_bytes = run_cmd([
        "docker", "exec", "xft77-bench-mariadb", "sh", "-c",
        'mariadb -N -s -uroot -p"${MARIADB_ROOT_PASSWORD}" -e "SELECT @@innodb_buffer_pool_size;"',
    ])
    if mariadb_bp_bytes.isdigit():
        mariadb_buffer_pool = f"{int(mariadb_bp_bytes) // (1024 * 1024)}M"
    else:
        mariadb_buffer_pool = None

    chrome = run_cmd([os.environ.get("CHROME_BIN", "/usr/bin/google-chrome"), "--version"]) or None
    settings = json.loads(run_cmd([
        "docker", "exec", "-u", "www-data", "xft77-bench-wordpress", "wp",
        "--path=/var/www/html", "eval-file", "/tmp/runtime-settings.php",
    ]))
    disclosures = [
        "Each mode restores the clean catalog snapshot and uses 12 products per page.",
        "Post-run batches change price and stock. Storage covers separate indexes only.",
        "Response sizes are decoded body bytes. Interactive transports differ by plugin.",
    ]
    if args.mode != "xfacets-local":
        disclosures.append("The initial incremental reindex uses 100 unchanged parents.")
    if args.mode in ("elasticpress", "xfacets-managed"):
        disclosures.append(
            "C5 stops and pauses Elasticsearch separately. The gateway shares its network namespace, "
            "so stopping ES can also interrupt gateway connectivity."
        )
    if args.mode.startswith("xfacets-"):
        disclosures.append(f"Single-client REST guard {settings['rest_rate_limit']}, breaker {settings['rest_circuit_breaker']}. Local filter_mode is intentional.")
    elif args.mode == "elasticpress":
        disclosures.extend([
            "Storefront renders sidebar-1 once. The bridge opts the main catalog query into ElasticPress.",
            "S5 stock_status=instock adds a parent _stock_status=instock meta query. It does not correlate stock with a child variation.",
            "Post-sync primary match_type is measured separately from request-only any controls. Controls capture the main ES query and aggregations.",
        ])
    elif args.mode == "facetwp":
        disclosures.append("The native woo/price index stores min/max. Slider intersect uses both endpoints. The full index wrapper flushes cache and collects cycles every 1,000 posts.")
    versions = {name: wp_plugin_version(name) for name in ("xfacets", "facetwp", "elasticpress")}
    if args.mode == "facetwp" and versions["facetwp"]:
        disclosures.append(f"Tested on FacetWP {versions['facetwp']}.")

    env_class = "local-validation-only" if args.run_tag.startswith("local") else "dedicated-vps-official"
    manifest = {
        "schema_version": 2,
        "run_id": f"{args.run_tag}-{args.profile}-{args.mode}",
        "environment_class": env_class,
        "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "catalog_profile": args.profile,
        "generator_sha256": gt.get("generator_sha256", ""),
        "seed": gt.get("seed"),
        "mode": args.mode,
        "hardware": {
            "hostname": platform.node(),
            "cpu_model": cpu_model(),
            "cpu_cores": os.cpu_count() or 0,
            "ram_total_mib": ram_mib(),
            "es_heap_opts": es_heap_opts,
            "mariadb_buffer_pool": mariadb_buffer_pool,
            "wp_fpm_max_children": pool_size("xft77-bench-wordpress"),
            "gateway_fpm_max_children": pool_size("xft77-bench-es-gateway"),
        },
        "versions": {
            "wordpress": wp_ver,
            "woocommerce": wp_plugin_version("woocommerce"),
            "theme": f"storefront {theme_ver}".strip(),
            "php": php_ver,
            "mariadb": db_ver,
            "elasticsearch": es_ver,
            "es_gateway": gw_ver,
            "chrome_version": chrome,
            **versions,
        },
        "dataset_counts": gt.get("counts", {}),
        "effective_settings": settings,
        "harness_disclosures": disclosures,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Manifest written: {out_path}")
    if (settings["woocommerce_hide_out_of_stock_items"] != "no"
            or settings["woocommerce_default_catalog_orderby"] != "date"):
        raise SystemExit("WooCommerce stock eligibility or ordering mismatch")
    if args.mode == "elasticpress" and (
        settings["elasticpress_match_type"] != "all"
        or not {"facets", "woocommerce", "search"} <= set(settings["elasticpress_active_features"])
    ):
        raise SystemExit("ElasticPress post-sync feature settings mismatch")
    if args.mode.startswith("xfacets-") and not settings["xfacets_match_variations"]:
        raise SystemExit("WPXFacets variation matching is disabled")
    if args.mode == "facetwp":
        price = settings["facetwp_price_slider"]
        if (settings["facetwp_wc_index_all"] != "yes" or settings["facetwp_wc_enable_variations"] != "yes"
                or price["source"] != "woo/price" or price["source_other"] != "woo/price"
                or price["compare_type"] != "intersect"):
            raise SystemExit("FacetWP stock, variation or price settings mismatch")
    if env_class == "dedicated-vps-official":
        if not (es_heap_opts and mariadb_buffer_pool and chrome):
            raise SystemExit("Incomplete runtime measurements for official run")
        if args.mode in ("elasticpress", "facetwp"):
            pin = os.environ.get(args.mode.upper() + "_VERSION")
            if not pin or versions[args.mode] != pin:
                raise SystemExit(f"Pin the tested {args.mode} release with {args.mode.upper()}_VERSION")


if __name__ == "__main__":
    main()
