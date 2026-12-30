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

from adapters import QueryOutcome, execute_scenario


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
    latencies = [s["elapsed_ms"] for s in samples if s["status_code"] == 200 and s.get("valid_grid", True)]
    errors = len(samples) - len(latencies)
    fallbacks = sum(1 for s in samples if s["fallback_reason"] not in ("", "none", "filter_mode"))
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
        "response_bytes": sum(s["response_bytes"] for s in samples),
    }


def sample_row(out: QueryOutcome, sid: str, index: int) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "sample_idx": index,
        "status_code": out.status_code,
        "elapsed_ms": round(out.elapsed_ms, 2),
        "response_bytes": out.response_bytes,
        "total_count": out.total_count,
        "count_relation": out.count_relation,
        "engine": out.engine,
        "fallback_reason": out.fallback_reason,
        "transport_kind": out.transport_kind,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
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

    truth = json.loads(args.ground_truth.read_text())
    gate = json.loads((out_dir / "correctness.json").read_text())
    if not gate["timing_gate_pass"] or gate["mode"] != args.mode or gate["profile"] != truth["profile"]:
        parser.error("A passing preflight for this mode and profile is required")
    checks = {r["scenario_id"]: r for r in gate["checks"]}
    if truth["profile"] in ("10k", "50k"):
        conc_reqs = max(40, conc_reqs)
    conc_reqs += conc_reqs % 2  # equal proportions

    # 1. Only S1 is the first storefront request after the single restart.
    cold_rows: list[dict[str, Any]] = []
    if args.cold_reset_cmd:
        print("  Resetting services for COLD measurement...")
        subprocess.run([args.cold_reset_cmd], check=True)

    session = requests.Session()
    valid_ids = {sid: set(exp["strict_ids"]) for sid, exp in truth["scenarios"].items()}

    def matches_check(sid, out):
        check = checks[sid]
        ids = out.parent_ids
        return (
            out.successful(args.mode) and out.engine == check["engine"]
            and out.total_count == check["observed_total"]
            and out.count_relation == check["count_relation"]
            and bool(ids) and len(ids) == len(set(ids)) == len(check["observed_page_ids"])
            and set(ids) <= valid_ids[sid]
            and (check["ordering_pass"] is None or ids == check["observed_page_ids"])
        )

    for sc in scenarios:
        out = execute_scenario(session, args.base_url, args.mode, sc)
        row = sample_row(out, sc["id"], 1)
        row.update(phase="cold", surface="interactive", matches_check=matches_check(sc["id"], out))
        cold_rows.append(row)
        print(f"  [COLD {sc['id']}] {row['elapsed_ms']:.1f}ms (http={row['status_code']}, total={row['total_count']})")

    # 2. Keep warm capability timings, even for empty S3. Only stable, passing
    # interactive observations qualify for a comparison.
    warm_rows = []

    def measure_warm(sc, surface, warmups, samples):
        sid = sc["id"]
        for _ in range(warmups):
            execute_scenario(session, args.base_url, args.mode, sc, surface=surface)
        rows = []
        for index in range(1, samples + 1):
            out = execute_scenario(session, args.base_url, args.mode, sc, surface=surface)
            row = sample_row(out, sid, index)
            row.update(phase="warm", surface=surface,
                       matches_check=matches_check(sid, out) if surface == "interactive" else None)
            rows.append(row)
        warm_rows.extend(rows)
        stats = summarize_samples(rows)
        if surface == "interactive":
            stats["comparison_pass"] = checks[sid]["comparison_pass"] and all(r["matches_check"] for r in rows)
        print(f"  [WARM {surface} {sid}] p50={stats['p50_ms']}ms p95={stats['p95_ms']}ms "
              f"p99={stats['p99_ms']}ms err={stats['error_count']} fb={stats['fallback_count']}")
        if stats["error_count"]:
            time.sleep(6.0)  # allow the circuit breaker cooldown to expire
        return stats

    warm_summary = {sc["id"]: measure_warm(sc, "interactive", warmup, n_samples) for sc in scenarios}
    ssr_summary = {
        sc["id"]: measure_warm(sc, "ssr", 3, min(15, n_samples))
        for sc in scenarios if sc["id"] in ("S1_shop_initial", "S3_multi_facet_disjunctive")
    }

    # 3. Sweep the same two non-empty grids regardless of S3 capabilities.
    mix = [
        next(s for s in scenarios if s["id"] == "S2_single_facet"),
        next(s for s in scenarios if s["id"] == "S4_search_plus_facets"),
    ]
    conc_rows = []
    conc_summary = {}
    for c in conc_levels:
        def worker(job_idx: int) -> dict[str, Any]:
            sc = mix[job_idx % len(mix)]
            with requests.Session() as local_sess:
                out = execute_scenario(local_sess, args.base_url, args.mode, sc)
            row = sample_row(out, sc["id"], job_idx + 1)
            row.update(concurrency=c, valid_grid=matches_check(sc["id"], out))
            return row

        t_start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=c) as pool:
            batch = list(pool.map(worker, range(conc_reqs)))
        wall_s = time.perf_counter() - t_start
        conc_rows.extend(batch)
        st = summarize_samples(batch)
        st["comparison_pass"] = all(checks[sc["id"]]["comparison_pass"] for sc in mix) and not st["error_count"]
        st["wall_seconds"] = round(wall_s, 3)
        st["throughput_rps"] = round(st["ok_samples"] / wall_s, 2) if wall_s > 0 else 0.0
        conc_summary[f"c{c}"] = st
        print(f"  [CONC c={c}] p50={st['p50_ms']}ms p95={st['p95_ms']}ms rps={st['throughput_rps']} err={st['error_count']}")

    # Persist raw CSVs and summary JSON.
    with (out_dir / "samples_http.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cold_rows[0]))
        w.writeheader()
        w.writerows(cold_rows)
        w.writerows(warm_rows)

    with (out_dir / "samples_concurrency.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(conc_rows[0]))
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
        "concurrency_s2_s4_mix": conc_summary,
        "cold_phase_method": "single_restart_sequential" if args.cold_reset_cmd else "no_reset_sequential",
        "response_bytes_method": "sum of decoded response body bytes",
    }
    (out_dir / "summary_http.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"HTTP benchmark summary written: {out_dir / 'summary_http.json'}")


if __name__ == "__main__":
    main()
