#!/usr/bin/env python3
"""Correctness gate executed before performance sampling (XFT-77)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

import requests

from adapters import execute_scenario


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--outage-check-out", default="")
    args = parser.parse_args()

    scenarios_cfg = json.loads(Path(args.scenarios).read_text())
    gt = json.loads(Path(args.ground_truth).read_text())
    sc_map = {s["id"]: s for s in scenarios_cfg["scenarios"]}

    session = requests.Session()

    if args.outage_check_out:
        sc = sc_map["S2_single_facet"]
        outcome = execute_scenario(session, args.base_url, args.mode, sc, surface="interactive", timeout=45.0)
        payload = {
            "check_id": "C5_es_outage_fallback",
            "mode": args.mode,
            "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "status_code": outcome.status_code,
            "elapsed_ms": round(outcome.elapsed_ms, 2),
            "total_count": outcome.total_count,
            "returned_products": len(outcome.parent_ids),
            "engine": outcome.engine,
            "fallback_reason": outcome.fallback_reason,
            "fallback_served_products": (outcome.status_code == 200 and len(outcome.parent_ids) > 0),
            "error": outcome.error,
        }
        Path(args.outage_check_out).write_text(json.dumps(payload, indent=2) + "\n")
        print(
            f"[C5 outage] mode={args.mode} http={outcome.status_code} "
            f"engine={outcome.engine} fallback={outcome.fallback_reason} "
            f"products={len(outcome.parent_ids)} ({outcome.elapsed_ms:.1f}ms)"
        )
        return

    results: list[dict[str, Any]] = []
    for sc in scenarios_cfg["scenarios"]:
        sid = sc["id"]
        expected = gt["scenarios"][sid]
        outcome = execute_scenario(session, args.base_url, args.mode, sc, surface="interactive", timeout=30.0)

        exp_strict = expected["total_strict_variation"]
        exp_parent = expected["total_parent_level"]
        exp_brands = expected["anchor_disjunctive_brands"]

        total_matches_strict = (outcome.total_count == exp_strict)
        total_matches_parent = (outcome.total_count == exp_parent)
        ids_overlap = len(set(outcome.parent_ids) & set(expected["page_ids_strict"]))

        brand_diffs: dict[str, dict[str, Any]] = {}
        for slug, exp_cnt in exp_brands.items():
            obs = outcome.brand_counts.get(slug)
            brand_diffs[slug] = {
                "expected_disjunctive": exp_cnt,
                "observed": obs,
                "exact_match": (obs == exp_cnt),
            }

        row = {
            "scenario_id": sid,
            "status_code": outcome.status_code,
            "transport_kind": outcome.transport_kind,
            "engine": outcome.engine,
            "fallback_reason": outcome.fallback_reason,
            "expected_total_strict_variation": exp_strict,
            "expected_total_parent_level": exp_parent,
            "observed_total": outcome.total_count,
            "total_matches_strict_variation": total_matches_strict,
            "total_matches_parent_level": total_matches_parent,
            "observed_page_ids": outcome.parent_ids,
            "expected_page_ids_strict": expected["page_ids_strict"],
            "page1_id_overlap_count": ids_overlap,
            "disjunctive_anchor_brands": brand_diffs,
            "error": outcome.error,
        }
        results.append(row)
        print(
            f"[{sid}] http={outcome.status_code} engine={outcome.engine} "
            f"obs_total={outcome.total_count} (exp_strict={exp_strict}, exp_parent={exp_parent}) "
            f"ids={len(outcome.parent_ids)} brand_counts={ {k: v['observed'] for k, v in brand_diffs.items()} }"
        )

    summary = {
        "mode": args.mode,
        "profile": gt["profile"],
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "all_http_200": all(r["status_code"] == 200 for r in results),
        "variation_stock_strict_pass": next(
            (r["total_matches_strict_variation"] for r in results if r["scenario_id"] == "S5_variation_stock"),
            False,
        ),
        "variation_stock_parent_only_match": next(
            (r["total_matches_parent_level"] for r in results if r["scenario_id"] == "S5_variation_stock"),
            False,
        ),
        "checks": results,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2) + "\n")
        print(f"Correctness report written: {out_path}")


if __name__ == "__main__":
    main()
