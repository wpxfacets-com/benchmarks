"""Offline regression tests. Run with python3 -m unittest discover -s harness."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

import adapters
import bench_http
import correctness
import report


CONFIG = Path(__file__).resolve().parents[1] / "config/scenarios.json"
SCENARIOS = {s["id"]: s for s in json.loads(CONFIG.read_text())["scenarios"]}


class HarnessTests(unittest.TestCase):
    def test_native_facetwp_refresh(self):
        for sid, scenario in SCENARIOS.items():
            data = adapters._facetwp_payload(scenario)["data"]
            self.assertEqual(data["is_bfcache"], 0)
            self.assertEqual(data["soft_refresh"], int(sid == "S6_sort_paginate"))
        second = dict(SCENARIOS[correctness.S5], page=2)
        self.assertEqual(adapters._facetwp_payload(second)["data"]["soft_refresh"], 1)
        session = Mock()
        session.get.return_value = Mock(text="", content=b"", status_code=200)
        adapters.execute_scenario(session, "http://bench", "facetwp", SCENARIOS[correctness.S3], surface="ssr")
        params = session.get.call_args.kwargs["params"]
        url = requests.Request("GET", "http://bench", params=params).prepare().url
        self.assertIn("fwp_price=60%2C450", url)
        self.assertEqual(params["orderby"], "date")

    def test_duplicate_widget_and_relation(self):
        html = "".join(f'<div id="ep-facet-{i}" class="widget"></div>' for i in [2, 3, 4, 5, 2])
        session = Mock()
        session.get.return_value = Mock(text=html, content=html.encode(), status_code=200,
                                        headers={"X-Bench-Count-Relation": "gte"})
        result = adapters.execute_scenario(session, "http://bench", "elasticpress", SCENARIOS[correctness.S1])
        self.assertEqual(list(result.widget_counts.values()), [2, 1, 1, 1])
        self.assertEqual(result.count_relation, "gte")

    def test_strict_set_independent_of_equal_total(self):
        ids = list(range(13, 0, -1))
        expected = {"strict_ids": ids, "page_ids_strict": ids[:12], "total_parent_level": 14,
                    "total_strict_variation": 13, "anchor_disjunctive_brands": {"a": 0, "b": 2}}
        for last in (1, 13, 99):
            def fetch(sc):
                return adapters.QueryOutcome(200, 1, 100, total_count=13, brand_counts={"b": 2},
                                             parent_ids=ids[:12] if sc["page"] == 1 else [last],
                                             fallback_reason="filter_mode")
            row = correctness.check_scenario(fetch, SCENARIOS[correctness.S5], expected, {99}, "xfacets-local")
            self.assertTrue(row["total_pass"] and row["all_page1_ids_strict_valid"])
            self.assertTrue(row["disjunctive_counts_pass"])
            self.assertEqual(row["traps_in_full_set_count"], int(last == 99))
            self.assertEqual(row["membership_pass"], last == 1)
            self.assertEqual(row["comparison_pass"], last == 1)

    def test_es_10k_lower_bound_policy(self):
        ids = list(range(12, 0, -1))
        expected_50k = {"strict_ids": ids, "page_ids_strict": ids, "total_parent_level": 50000,
                        "total_strict_variation": 50000, "anchor_disjunctive_brands": {"a": 1}}
        out_gte = adapters.QueryOutcome(200, 1, 100, total_count=10000, count_relation="gte",
                                        parent_ids=ids, brand_counts={"a": 1}, engine="managed")
        row_s1 = correctness.check_scenario(lambda sc: out_gte, SCENARIOS[correctness.S1], expected_50k, set(), "xfacets-managed")
        self.assertTrue(row_s1["total_pass"] and row_s1["comparison_pass"])
        self.assertEqual(row_s1["total_bound_status"], "lower_bound_10k")

        expected_small = {"strict_ids": ids, "page_ids_strict": ids, "total_parent_level": 9000,
                          "total_strict_variation": 9000, "anchor_disjunctive_brands": {"a": 1}}
        row_small = correctness.check_scenario(lambda sc: out_gte, SCENARIOS[correctness.S1], expected_small, set(), "xfacets-managed")
        self.assertFalse(row_small["total_pass"] or row_small["comparison_pass"])
        self.assertEqual(row_small["total_bound_status"], "mismatch")

    def test_price_tie_ordering_equivalence(self):
        expected = {
            "strict_ids": [1, 2, 3, 4],
            "page_ids_strict": [1, 2, 3],
            "total_parent_level": 4,
            "total_strict_variation": 4,
            "anchor_disjunctive_brands": {"a": 1},
            "price_by_id": {"1": 10.0, "2": 20.0, "3": 20.0, "4": 20.0},
            "expected_page_prices": [10.0, 20.0, 20.0],
        }
        # Tied-price swap (4 instead of 3 at price 20.0) passes price order.
        out_tie = adapters.QueryOutcome(200, 1, 100, total_count=4, count_relation="eq",
                                        parent_ids=[1, 2, 4], brand_counts={"a": 1}, engine="managed")
        row_tie = correctness.check_scenario(lambda sc: out_tie, SCENARIOS["S6_sort_paginate"], expected, set(), "xfacets-managed")
        self.assertTrue(row_tie["ordering_pass"] and row_tie["comparison_pass"])

        # Out-of-order prices (20.0 before 10.0) fails price order.
        out_bad = adapters.QueryOutcome(200, 1, 100, total_count=4, count_relation="eq",
                                        parent_ids=[2, 1, 3], brand_counts={"a": 1}, engine="managed")
        row_bad = correctness.check_scenario(lambda sc: out_bad, SCENARIOS["S6_sort_paginate"], expected, set(), "xfacets-managed")
        self.assertFalse(row_bad["ordering_pass"] or row_bad["comparison_pass"])

    def test_invalid_load_samples_and_failed_comparison(self):
        sample = dict(status_code=200, elapsed_ms=12, response_bytes=150, fallback_reason="none")
        stats = bench_http.summarize_samples([sample, dict(sample, valid_grid=False, elapsed_ms=1)])
        self.assertEqual(stats["p99_ms"], 12)
        self.assertEqual(stats["error_count"], 1)
        self.assertEqual(stats["response_bytes"], 300)
        stats["comparison_pass"] = False
        self.assertIn("diagnostic", report.format_latency_cell(stats))
        data = {"elasticpress": {"http": {"warm_interactive": {correctness.S3: stats}}}}
        self.assertNotIn("12.0 ms", report.render_p95_chart_html("10k", "local", data))


if __name__ == "__main__":
    unittest.main()
