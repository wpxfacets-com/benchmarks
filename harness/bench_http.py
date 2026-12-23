#!/usr/bin/env python3
"""Cold, warm (p50/p95/p99), and concurrency HTTP/AJAX latency benchmark runner (XFT-77)."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import math
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

from adapters import execute_scenario


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(ordered[int(k)], 2)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 2)


def summarize_samples(samples: list[dict[str, Any]]) -> dict[str, Any]:
    latencies = [s["elapsed_ms"] for s in samples if s["status_code"] == 200]
    errors = sum(1 for s in samples if s["status_code"] != 200)
    fallbacks = sum(1 for s in samples if s["fallback_reason"] not in ("", "none"))
    status_counts: dict[str, int] = {}
    for s in samples:
        code = str(s["status_code"])
        status_counts[code] = status_counts.get(code, 0) + 1
    avg_bytes = round(statistics.mean([s["response_bytes"] for s in samples]), 1) if samples else 0.0
    return {
        "samples": len(samples),
        "ok_samples": len(latencies),
        "error_count": errors,
        "error_rate": round(errors / len(samples), 4) if samples else 0.0,
        "status_counts": status_counts,
        "fallback_count": fallbacks,
        "fallback_rate": round(fallbacks / len(samples), 4) if samples else 0.0,
        "min_ms": round(min(latencies), 2) if latencies else 0.0,
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "max_ms": round(max(latencies), 2) if latencies else 0.0,
        "mean_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "avg_response_bytes": avg_bytes,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--samples", type=int, default=0)
    parser.add_argument("--conc-requests", type=int, default=0)
    parser.add_argument("--cold-reset-cmd", default="")
    args = parser.parse_args()

    cfg = json.loads(Path(args.scenarios).read_text())
    scenarios = cfg["scenarios"]
    warmup = int(cfg.get("warmup_requests", 5))
    n_samples = args.samples if args.samples > 0 else int(cfg.get("default_samples", 50))
    conc_levels = [int(c) for c in cfg.get("concurrency_levels", [1, 5, 10])]
    conc_reqs = args.conc_requests if args.conc_requests > 0 else int(cfg.get("concurrency_requests_per_level", 40))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Cold run: restart DB + ES + PHP-FPM, then capture first uncached request per scenario.
    cold_rows: list[dict[str, Any]] = []
    if args.cold_reset_cmd:
        print("  Resetting services for COLD measurement...")
        subprocess.run(args.cold_reset_cmd, shell=True, check=True)
        deadline = time.time() + 45.0
        while time.time() < deadline:
            try:
                r = requests.get(f"{args.base_url.rstrip('/')}/wp-json/", timeout=5.0)
                if r.status_code == 200:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.0)

    session = requests.Session()
    for sc in scenarios:
        out = execute_scenario(session, args.base_url, args.mode, sc, surface="interactive")
        row = {
            "phase": "cold",
            "surface": "interactive",
            "scenario_id": sc["id"],
            "sample_idx": 1,
            "status_code": out.status_code,
            "elapsed_ms": round(out.elapsed_ms, 2),
            "response_bytes": out.response_bytes,
            "total_count": out.total_count,
            "engine": out.engine,
            "fallback_reason": out.fallback_reason,
            "transport_kind": out.transport_kind,
        }
        cold_rows.append(row)
        print(f"  [COLD {sc['id']}] {row['elapsed_ms']:.1f}ms (http={row['status_code']}, total={row['total_count']})")

    # 2. Warm run: warmup + N samples per scenario.
    warm_rows: list[dict[str, Any]] = []
    warm_summary: dict[str, Any] = {}
    for sc in scenarios:
        for _ in range(warmup):
            execute_scenario(session, args.base_url, args.mode, sc, surface="interactive")

        sc_samples: list[dict[str, Any]] = []
        for idx in range(1, n_samples + 1):
            out = execute_scenario(session, args.base_url, args.mode, sc, surface="interactive")
            row = {
                "phase": "warm",
                "surface": "interactive",
                "scenario_id": sc["id"],
                "sample_idx": idx,
                "status_code": out.status_code,
                "elapsed_ms": round(out.elapsed_ms, 2),
                "response_bytes": out.response_bytes,
                "total_count": out.total_count,
                "engine": out.engine,
                "fallback_reason": out.fallback_reason,
                "transport_kind": out.transport_kind,
            }
            sc_samples.append(row)
            warm_rows.append(row)

        stats = summarize_samples(sc_samples)
        warm_summary[sc["id"]] = stats
        print(
            f"  [WARM {sc['id']}] p50={stats['p50_ms']}ms p95={stats['p95_ms']}ms "
            f"p99={stats['p99_ms']}ms err={stats['error_count']} fb={stats['fallback_count']}"
            + (f" statuses={stats['status_counts']}" if stats["error_count"] > 0 else "")
        )
        # Allow a tripped 5s circuit-breaker cooldown to expire so a slow scenario never bleeds into the next one.
        if stats["error_count"] > 0:
            print("  [COOLDOWN] Sleeping 6s after non-200 responses so circuit-breaker state does not bleed into the next scenario...")
            time.sleep(6.0)

    # Also measure SSR full-page render for S1 and S3 (apples-to-apples HTML document comparison).
    ssr_summary: dict[str, Any] = {}
    ssr_samples_n = min(15, n_samples)
    for sid in ("S1_shop_initial", "S3_multi_facet_disjunctive"):
        sc = next(s for s in scenarios if s["id"] == sid)
        for _ in range(3):
            execute_scenario(session, args.base_url, args.mode, sc, surface="ssr")
        sc_samples = []
        for idx in range(1, ssr_samples_n + 1):
            out = execute_scenario(session, args.base_url, args.mode, sc, surface="ssr")
            row = {
                "phase": "warm",
                "surface": "ssr",
                "scenario_id": sid,
                "sample_idx": idx,
                "status_code": out.status_code,
                "elapsed_ms": round(out.elapsed_ms, 2),
                "response_bytes": out.response_bytes,
                "total_count": out.total_count,
                "engine": out.engine,
                "fallback_reason": out.fallback_reason,
                "transport_kind": out.transport_kind,
            }
            sc_samples.append(row)
            warm_rows.append(row)
        ssr_summary[sid] = summarize_samples(sc_samples)
        print(f"  [SSR  {sid}] p50={ssr_summary[sid]['p50_ms']}ms p95={ssr_summary[sid]['p95_ms']}ms")

    # 3. Concurrency sweep on S3 + S4 mix.
    mix = [
        next(s for s in scenarios if s["id"] == "S3_multi_facet_disjunctive"),
        next(s for s in scenarios if s["id"] == "S4_search_plus_facets"),
    ]
    conc_rows: list[dict[str, Any]] = []
    conc_summary: dict[str, Any] = {}
    for c in conc_levels:
        total_reqs = min(conc_reqs, max(c * 4, n_samples))

        def worker(job_idx: int) -> dict[str, Any]:
            sc = mix[job_idx % len(mix)]
            with requests.Session() as local_sess:
                out = execute_scenario(local_sess, args.base_url, args.mode, sc, surface="interactive")
            return {
                "concurrency": c,
                "scenario_id": sc["id"],
                "sample_idx": job_idx + 1,
                "status_code": out.status_code,
                "elapsed_ms": round(out.elapsed_ms, 2),
                "response_bytes": out.response_bytes,
                "total_count": out.total_count,
                "engine": out.engine,
                "fallback_reason": out.fallback_reason,
            }

        t_start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=c) as pool:
            batch = list(pool.map(worker, range(total_reqs)))
        wall_s = time.perf_counter() - t_start
        conc_rows.extend(batch)
        st = summarize_samples(batch)
        st["wall_seconds"] = round(wall_s, 3)
        st["throughput_rps"] = round(st["ok_samples"] / wall_s, 2) if wall_s > 0 else 0.0
        conc_summary[f"c{c}"] = st
        print(f"  [CONC c={c}] p50={st['p50_ms']}ms p95={st['p95_ms']}ms rps={st['throughput_rps']} err={st['error_count']}")

    # Persist raw CSVs and summary JSON.
    csv_fields = [
        "phase", "surface", "scenario_id", "sample_idx", "status_code",
        "elapsed_ms", "response_bytes", "total_count", "engine", "fallback_reason", "transport_kind",
    ]
    with (out_dir / "samples_http.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=csv_fields)
        w.writeheader()
        w.writerows(cold_rows)
        w.writerows(warm_rows)

    conc_fields = [
        "concurrency", "scenario_id", "sample_idx", "status_code",
        "elapsed_ms", "response_bytes", "total_count", "engine", "fallback_reason",
    ]
    with (out_dir / "samples_concurrency.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=conc_fields)
        w.writeheader()
        w.writerows(conc_rows)

    summary = {
        "mode": args.mode,
        "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "samples_per_scenario": n_samples,
        "warmup_requests": warmup,
        "cold": {r["scenario_id"]: r for r in cold_rows},
        "warm_interactive": warm_summary,
        "warm_ssr": ssr_summary,
        "concurrency_s3_s4_mix": conc_summary,
    }
    (out_dir / "summary_http.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"HTTP benchmark summary written: {out_dir / 'summary_http.json'}")


if __name__ == "__main__":
    main()
