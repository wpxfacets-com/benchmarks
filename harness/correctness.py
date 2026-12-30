#!/usr/bin/env python3
"""Check catalog membership and capabilities before collecting benchmark timings."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from collections import Counter
from pathlib import Path

import requests

from adapters import QueryOutcome, execute_scenario

S1 = "S1_shop_initial"
S2 = "S2_single_facet"
S3 = "S3_multi_facet_disjunctive"
S4 = "S4_search_plus_facets"
S5 = "S5_variation_stock"
PAGE_SIZE = 12


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def observed(out: QueryOutcome) -> dict:
    return {
        "status_code": out.status_code,
        "elapsed_ms": round(out.elapsed_ms, 2),
        "total_count": out.total_count,
        "count_relation": out.count_relation,
        "returned_products": len(out.parent_ids),
        "observed_page_ids": out.parent_ids,
        "engine": out.engine,
        "fallback_reason": out.fallback_reason,
        "error": out.error,
    }


def check_outage(args, session, scenario, footwear):
    samples = []
    for _ in range(3):
        out = execute_scenario(session, args.base_url, args.mode, scenario, timeout=15)
        samples.append({
            **observed(out),
            "all_ids_in_footwear": bool(out.parent_ids) and set(out.parent_ids) <= footwear,
            "fallback_served_products": (out.status_code == 200 and bool(out.parent_ids)
                                         and out.fallback_reason not in ("", "none", "unknown")),
        })
    path = args.outage_check_out
    # Start a new pair on C5a so a previous run cannot supply C5b.
    data = json.loads(path.read_text()) if path.exists() and args.outage_check == "C5b_es_paused" else {}
    data[args.outage_check] = {
        **samples[0],  # first failure, before subsequent retries or breaker effects
        "samples": samples,
        "mode": args.mode,
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "expected_total": len(footwear),
    }
    write_json(path, data)
    print(args.outage_check, [sample["elapsed_ms"] for sample in samples])


def elasticpress_controls(fetch, scenarios, footwear):
    category = scenarios[S2]
    multi = scenarios[S3]
    brand = multi["filters"]["product_brand"][0]
    cases = {
        "S2": category,
        "S2+Brand": {**category, "filters": {**category["filters"], "product_brand": [brand]}},
        "S3": multi,
        "S3_category_archive": {**multi, "category_archive": True},
    }
    controls = {}
    for match in ("all", "any"):
        controls[match] = {}
        for name, scenario in cases.items():
            out = fetch(scenario, ep_control=match)
            controls[match][name] = {
                **observed(out),
                "filters": scenario["filters"],
                "all_ids_in_footwear": bool(out.parent_ids) and set(out.parent_ids) <= footwear,
                "query_captured": bool(out.ep_control.get("es_query")),
                **out.ep_control,
            }
        baseline = controls[match]["S2"]["total_count"]
        narrowed = controls[match]["S2+Brand"]["total_count"]
        if baseline is not None and narrowed is not None:
            controls[match]["S2+Brand"]["narrows_s2"] = 0 < narrowed < baseline
    return controls


def verify_s5(fetch, scenario, first, expected, traps, mode):
    strict = set(expected["strict_ids"])
    ids = list(first.parent_ids)
    total = first.total_count
    # Bound even malformed totals, but walk parent-level overmatches too.
    limit = max(len(strict), expected["total_parent_level"])
    complete = (first.successful(mode) and total is not None and 0 <= total <= limit
                and len(ids) == min(PAGE_SIZE, total) and first.count_relation != "gte")
    pages = [observed(first)]
    if complete:
        for page in range(2, math.ceil(total / PAGE_SIZE) + 1):
            out = fetch({**scenario, "page": page})
            pages.append(observed(out))
            ids.extend(out.parent_ids)
            if (not out.successful(mode)
                    or out.total_count != total or out.count_relation == "gte"
                    or len(out.parent_ids) != min(PAGE_SIZE, total - (page - 1) * PAGE_SIZE)):
                complete = False
                break
    actual = set(ids)
    complete = complete and len(ids) == len(actual) == total
    return {
        "all_page1_ids_strict_valid": bool(first.parent_ids) and set(first.parent_ids) <= strict,
        "traps_in_page1_count": len(set(first.parent_ids) & traps),
        "traps_in_full_set_count": len(actual & traps),
        "expected_strict_ids": expected["strict_ids"],
        "seeded_trap_ids": sorted(traps),
        "pagination_complete": complete,
        "duplicate_ids": sorted(pid for pid, n in Counter(ids).items() if n > 1),
        "full_ordering_pass": complete and ids == expected["strict_ids"],
        "full_id_set_pass": complete and actual == strict and not actual & traps,
        "missing_strict_ids": sorted(strict - actual),
        "unexpected_ids": sorted(actual - strict),
        "pages": pages,
    }


def check_scenario(fetch, scenario, expected, traps, mode):
    sid = scenario["id"]
    out = fetch(scenario)
    ids = out.parent_ids
    page = expected["page_ids_strict"]
    valid_grid = bool(ids) and len(ids) == len(set(ids)) == len(page) and set(ids) <= set(expected["strict_ids"])
    # The generator has no relevance oracle. Date order is exact; price order compares exact prices (allowing ties).
    if scenario["orderby"] == "relevance":
        ordering = None
    elif scenario["orderby"] == "price" and "price_by_id" in expected and "expected_page_prices" in expected:
        observed_prices = [expected["price_by_id"].get(str(pid)) for pid in ids]
        ordering = valid_grid and observed_prices == expected["expected_page_prices"]
    else:
        ordering = ids == page
    anchors = {}
    for slug, count in expected["anchor_disjunctive_brands"].items():
        value = out.brand_counts.get(slug)
        anchors[slug] = {
            "expected_disjunctive": count,
            "observed": value,
            "exact_match": value == count or (value is None and count == 0 and bool(out.brand_counts)),
        }
    exact_total = out.total_count == expected["total_strict_variation"] and out.count_relation != "gte"
    valid_es_10k_bound = (
        sid != S5
        and out.count_relation == "gte"
        and out.total_count == 10000
        and expected["total_strict_variation"] >= 10000
    )
    row = {
        **observed(out),
        "scenario_id": sid,
        "transport_kind": out.transport_kind,
        "expected_total_strict_variation": expected["total_strict_variation"],
        "expected_total_parent_level": expected["total_parent_level"],
        "observed_total": out.total_count,
        "expected_page_ids_strict": page if ordering is not None else None,
        "membership_pass": valid_grid,
        "ordering_pass": ordering,
        "total_pass": exact_total or valid_es_10k_bound,
        "total_bound_status": "exact" if exact_total else ("lower_bound_10k" if valid_es_10k_bound else "mismatch"),
        "disjunctive_counts_pass": all(item["exact_match"] for item in anchors.values()),
        "disjunctive_anchor_brands": anchors,
    }
    if mode == "facetwp" and scenario["page"] > 1 and not out.brand_counts:
        row["disjunctive_counts_pass"] = None  # native soft refresh omits counts
    if sid == S5:
        row.update(verify_s5(fetch, scenario, out, expected, traps, mode))
        row["membership_pass"] = valid_grid and row["full_id_set_pass"]
        row["ordering_pass"] = row["full_ordering_pass"]
    if sid == S1 and out.widget_counts:
        row["widget_counts"] = out.widget_counts
    # Only C2 requires disjunctive counts.
    row["transport_pass"] = out.successful(mode)
    if mode == "xfacets-managed":
        row["transport_pass"] &= out.engine == "managed"
    elif mode == "elasticpress":
        row["transport_pass"] &= out.engine == "elasticpress_es"
    row["comparison_pass"] = (
        row["transport_pass"] and row["membership_pass"] and row["total_pass"]
        and row["ordering_pass"] is not False and (sid != S3 or row["disjunctive_counts_pass"])
    )
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--outage-check", choices=["C5a_es_stopped", "C5b_es_paused"])
    parser.add_argument("--outage-check-out", type=Path)
    args = parser.parse_args()
    scenarios = {s["id"]: s for s in json.loads(args.scenarios.read_text())["scenarios"]}
    gt = json.loads(args.ground_truth.read_text())
    expected = gt["scenarios"]
    if "variation_trap_ids" not in gt or any("strict_ids" not in expected[s] for s in scenarios):
        parser.error("Incomplete ground truth. Rebuild with scripts/build-catalog.sh.")
    traps = set(gt["variation_trap_ids"])
    if (len(traps) != gt["counts"]["variation_traps"] or traps.intersection(expected[S5]["strict_ids"])
            or any(len(set(e["strict_ids"])) != e["total_strict_variation"] for e in expected.values())):
        parser.error("Inconsistent ground truth IDs")
    footwear = set(expected[S2]["strict_ids"])
    session = requests.Session()
    if args.outage_check:
        if not args.outage_check_out:
            parser.error("--outage-check requires --outage-check-out")
        check_outage(args, session, scenarios[S2], footwear)
        return

    def fetch(scenario, **kwargs):
        return execute_scenario(session, args.base_url, args.mode, scenario, timeout=30, **kwargs)

    rows = {}
    for sid, scenario in scenarios.items():
        row = check_scenario(fetch, scenario, expected[sid], traps, args.mode)
        rows[sid] = row
        print(f"[{sid}] total={row['observed_total']} comparison_pass={row['comparison_pass']}")

    # Preserve unsupported capability measurements as diagnostics. A broken
    # transport, failed C1 or invalid S4 grid cannot enter the load sweep.
    gate = (
        all(r["transport_pass"] for r in rows.values())
        and rows[S2]["comparison_pass"] and rows[S4]["membership_pass"]
        and (rows[S4]["observed_total"] or 0) >= rows[S4]["returned_products"]
    )
    summary = {
        "mode": args.mode,
        "profile": gt["profile"],
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "all_http_200": all(r["status_code"] == 200 for r in rows.values()),
        "variation_stock_strict_pass": rows[S5]["membership_pass"] and rows[S5]["total_pass"],
        "checks": list(rows.values()),
    }
    if args.mode == "elasticpress":
        counts = rows[S1].get("widget_counts", {})
        summary["widgets_pass"] = counts == {f"ep-facet-{i}": 1 for i in range(2, 6)}
        controls = elasticpress_controls(fetch, scenarios, footwear)
        # Keep the diagnostic table small. The full ES bodies can include hundreds of buckets.
        if args.out:
            queries = {
                match: {name: {key: item.pop(key, None) for key in ("es_query", "aggregations")}
                        for name, item in cases.items()}
                for match, cases in controls.items()
            }
            write_json(args.out.with_name("elasticpress_queries.json"), queries)
        summary["elasticpress_s3_controls"] = controls
        summary["controls_pass"] = all(
            item.get("match_type") == match and item["query_captured"] and item["status_code"] == 200
            and item["total_count"] is not None and item["engine"] == "elasticpress_es"
            for match, cases in controls.items() for item in cases.values()
        )
        gate = gate and summary["widgets_pass"] and summary["controls_pass"]
    if not gate:
        for row in rows.values():
            row["comparison_pass"] = False
    summary["timing_gate_pass"] = gate
    summary["all_comparisons_pass"] = gate and all(r["comparison_pass"] for r in rows.values())
    if args.out:
        write_json(args.out, summary)
    if not gate:
        raise SystemExit("Timing gate failed. Inspect correctness.json before rerunning.")


if __name__ == "__main__":
    main()
