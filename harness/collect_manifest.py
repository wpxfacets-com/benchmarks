#!/usr/bin/env python3
"""Collect complete hardware, software, and dataset disclosure manifest for a benchmark run."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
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
    ]) or "-Xms1g -Xmx1g"
    mariadb_bp_bytes = run_cmd([
        "docker", "exec", "xft77-bench-mariadb", "sh", "-c",
        'mariadb -N -s -uroot -p"${MARIADB_ROOT_PASSWORD}" -e "SELECT @@innodb_buffer_pool_size;"',
    ])
    if mariadb_bp_bytes.isdigit():
        mariadb_buffer_pool = f"{int(mariadb_bp_bytes) // (1024 * 1024)}M"
    else:
        mariadb_buffer_pool = "512M"

    env_class = "local-validation-only" if args.run_tag.startswith("local") else "dedicated-vps-official"
    manifest = {
        "schema_version": 1,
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
            "wp_fpm_max_children": 16,
            "gateway_fpm_max_children": 8,
        },
        "versions": {
            "wordpress": wp_ver,
            "woocommerce": wp_plugin_version("woocommerce"),
            "theme": f"storefront {theme_ver}".strip(),
            "php": php_ver,
            "mariadb": db_ver,
            "elasticsearch": es_ver,
            "es_gateway": gw_ver,
            "xfacets": wp_plugin_version("xfacets"),
            "facetwp": wp_plugin_version("facetwp"),
            "elasticpress": wp_plugin_version("elasticpress"),
        },
        "dataset_counts": gt.get("counts", {}),
        "harness_disclosures": [
            "XFacets single-IP REST traffic guard raised via documented filters within plugin clamps (600 req / 10s, 10 failures / 10.0s slow-query threshold) for single-client load generation.",
            "WooCommerce Coming Soon mode explicitly disabled (woocommerce_coming_soon=no, woocommerce_store_pages_only=no).",
            "Observational X-Bench-Engine and X-Bench-Fallback HTTP headers added without modifying query execution.",
            "Only the tested filtering plugin is active per run; database restored from identical clean SQL snapshot.",
        ],
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Manifest written: {out_path}")


if __name__ == "__main__":
    main()
