#!/usr/bin/env python3
"""Aggregate benchmark outputs into comparison Markdown tables and code-native HTML figures."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any


MODE_LABELS = {
    "xfacets-local": "WPXFacets Core (Local WP Query)",
    "xfacets-managed": "WPXFacets Managed (Gateway + ES 8.19)",
    "facetwp": "FacetWP (MySQL Index Table)",
    "elasticpress": "ElasticPress (Direct ES 8.19)",
}


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text())


def format_bytes(b: int) -> str:
    if b <= 0:
        return "0 B"
    for unit in ("B", "KiB", "MiB", "GiB"):
        if b < 1024 or unit == "GiB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{b} B"
        b = b / 1024.0
    return f"{b:.1f} GiB"


def format_error_label(st: dict[str, Any]) -> str:
    """Render an explicit error label when a scenario returned non-200 responses."""
    counts = st.get("status_counts") or {}
    err_codes = sorted(code for code, cnt in counts.items() if str(code) != "200" and int(cnt) > 0)
    err_pct = round(float(st.get("error_rate") or 0.0) * 100.0)
    if err_codes:
        codes_str = "/".join(err_codes)
        return f"HTTP {codes_str} ({err_pct}% err)"
    return f"ERR ({err_pct}% err)"


def format_latency_cell(st: dict[str, Any] | None) -> str:
    if not st:
        return "-"
    samples = int(st.get("samples") or 0)
    ok_samples = int(st.get("ok_samples") or 0)
    error_count = int(st.get("error_count") or 0)
    if samples > 0 and ok_samples == 0:
        return format_error_label(st)
    base = f"{st['p50_ms']} / {st['p95_ms']} / {st.get('p99_ms', '-')} ms"
    base += f" ({error_count} err, {st.get('fallback_count', 0)} fb)"
    if not st.get("comparison_pass"):
        base += " · diagnostic"
    return base


def render_p95_chart_html(profile: str, run_tag: str, mode_data: dict[str, dict[str, Any]]) -> str:
    """Flat-edge standalone HTML figure suitable for 2x lossless WebP export (editorial §9.1)."""
    scenarios = [
        ("S1_shop_initial", "S1: Shop initial (0 filters)"),
        ("S2_single_facet", "S2: 1 facet (Category)"),
        ("S3_multi_facet_disjunctive", "S3: 3 facets (Disjunctive)"),
        ("S4_search_plus_facets", "S4: Search + 2 facets"),
        ("S5_variation_stock", "S5: Variation attrs + Stock"),
        ("S6_sort_paginate", "S6: Sort + Page 5"),
    ]
    colors = {
        "xfacets-managed": "#0f766e",
        "xfacets-local": "#64748b",
        "facetwp": "#2563eb",
        "elasticpress": "#d97706",
    }
    modes = [m for m in ("xfacets-managed", "facetwp", "elasticpress", "xfacets-local") if m in mode_data]
    max_val = 1.0
    for sid, _ in scenarios:
        for m in modes:
            st = ((mode_data[m].get("http") or {}).get("warm_interactive") or {}).get(sid, {})
            if not st.get("comparison_pass") or int(st.get("ok_samples") or 0) == 0:
                continue
            val = float(st.get("p95_ms") or 0.0)
            if val > max_val:
                max_val = val

    rows_html = []
    for sid, label in scenarios:
        bars = []
        for m in modes:
            st = ((mode_data[m].get("http") or {}).get("warm_interactive") or {}).get(sid, {})
            if not st.get("comparison_pass"):
                continue
            val = float(st["p95_ms"])
            pct = max(2.0, (val / max_val) * 100.0)
            bars.append(
                f'<div class="bar-row">'
                f'<span class="bar-mode">{html.escape(MODE_LABELS.get(m, m))}</span>'
                f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{colors[m]}"></div></div>'
                f'<span class="bar-val">{val:.1f} ms</span></div>'
            )
        if not bars:
            continue
        rows_html.append(f'<div class="scenario"><h3>{html.escape(label)}</h3>{"".join(bars)}</div>')

    legend = "".join(
        f'<span class="leg-item"><i style="background:{colors.get(m, "#334155")}"></i>{html.escape(MODE_LABELS.get(m, m))}</span>'
        for m in modes
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: #ffffff; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; }}
  .fig {{ width: 1120px; padding: 28px 32px; background: #ffffff; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 18px; margin-bottom: 20px; font-size: 13px; color: #334155; }}
  .leg-item {{ display: inline-flex; align-items: center; gap: 7px; font-weight: 500; }}
  .leg-item i {{ display: inline-block; width: 12px; height: 12px; border-radius: 2px; }}
  .scenario {{ margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid #e2e8f0; }}
  .scenario:last-child {{ border-bottom: none; margin-bottom: 0; padding-bottom: 0; }}
  h3 {{ margin: 0 0 8px 0; font-size: 14px; font-weight: 600; color: #0f172a; }}
  .bar-row {{ display: grid; grid-template-columns: 270px 1fr 145px; align-items: center; gap: 12px; margin: 5px 0; font-size: 13px; }}
  .bar-mode {{ color: #334155; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .bar-track {{ height: 16px; background: #f1f5f9; border-radius: 3px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 3px; }}
  .bar-val {{ text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; color: #0f172a; }}
  .meta {{ margin-top: 16px; font-size: 11.5px; color: #64748b; }}
</style>
</head>
<body>
<div class="fig" id="figure-root">
  <div class="legend">{legend}</div>
  {"".join(rows_html)}
  <div class="meta">Warm interactive p95 (ms) · Passing comparisons only · Profile: {html.escape(profile)} · Run: {html.escape(run_tag)}</div>
</div>
</body>
</html>
"""


def verdict(value: bool | None) -> str:
    return {True: "pass", False: "fail", None: "-"}[value]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True, help="e.g. results/local-dev")
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    run_tag = run_dir.name
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [f"# XFT-77 Benchmark Summary — `{run_tag}`", ""]

    profiles = sorted([p.name for p in run_dir.iterdir() if p.is_dir() and p.name != "figures"])
    for profile in profiles:
        pdir = run_dir / profile
        mode_data: dict[str, dict[str, Any]] = {}
        for mdir in sorted([d for d in pdir.iterdir() if d.is_dir()]):
            mode_data[mdir.name] = {
                "manifest": load_json(mdir / "manifest.json"),
                "indexing": load_json(mdir / "indexing.json"),
                "correctness": load_json(mdir / "correctness.json"),
                "http": load_json(mdir / "summary_http.json"),
                "browser": load_json(mdir / "browser.json"),
                "outage": load_json(mdir / "outage-c5.json"),
            }
        if not mode_data:
            continue
        # A failed rerun may leave old timing artifacts in an existing directory.
        for data in mode_data.values():
            if (data["correctness"] or {}).get("timing_gate_pass") is False:
                data["http"] = data["browser"] = data["outage"] = None

        lines.append(f"## Profile: `{profile}`")
        lines.append("")

        # Indexing & storage table
        lines.append("### Indexing & Storage Footprint")
        lines.append("")
        lines.append("| Mode | Full Index (s) | Products/min | Reindex 100 unchanged (s) | Indexed Docs/Rows | Index storage | Full index PHP peak |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for mode, d in mode_data.items():
            idx = d.get("indexing") or {}
            peak = format_bytes(idx["peak_php_memory_bytes"]) if idx.get("peak_php_memory_bytes") else "-"
            storage = format_bytes(int(idx.get("es_index_bytes") or 0) + int(idx.get("mysql_index_bytes") or 0))
            lines.append(
                f"| **{MODE_LABELS.get(mode, mode)}** | {idx.get('full_index_seconds', '-')} | "
                f"{idx.get('products_per_minute', '-')} | {idx.get('incremental_100_seconds', '-')} | "
                f"{idx.get('indexed_documents', '-')} | {storage} | {peak} |"
            )
        lines.append("")

        lines.extend(["### Repeated price and stock changes on 100 simple products", "",
                      "Save times include plugin hooks. Explicit reindex time includes CLI launch for ElasticPress.", "",
                      "| Mode | WooCommerce saves by round (s) | Explicit reindex by round (s) |",
                      "| --- | ---: | ---: |"])
        for mode, d in mode_data.items():
            samples = (d["indexing"] or {}).get("changed_100_samples", [])
            if samples:
                saves = ", ".join(str(s["save_seconds"]) for s in samples)
                syncs = ", ".join(str(s["reindex_seconds"]) for s in samples if s["reindex_seconds"] is not None)
                lines.append(f"| {mode} | {saves} | {syncs or '-'} |")
        lines.append("")
        lines.extend([
            "### Correctness before timing", "",
            "Membership checks the rendered page, plus every page for S5. Order is unscored for search relevance. "
            "C2 requires the three disjunctive brand counts. A dash means unverified or inapplicable.", "",
            "| Mode | Scenario | HTTP | Total / strict | Relation | Total | Membership | Order | Brand counts | S5 traps (page 1 / all) | Comparison |",
            "| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |",
        ])
        for mode, d in mode_data.items():
            cor = d["correctness"] or {}
            for row in cor.get("checks", []):
                sid = row["scenario_id"]
                traps = "-"
                if "traps_in_page1_count" in row:
                    traps = f"{row['traps_in_page1_count']} / {row['traps_in_full_set_count']}"
                lines.append(
                    f"| {mode} | {sid} | {row['status_code']} | {row['observed_total']} / "
                    f"{row['expected_total_strict_variation']} | {row.get('count_relation', '-')} | "
                    f"{verdict(row.get('total_pass'))} | {verdict(row.get('membership_pass'))} | "
                    f"{verdict(row.get('ordering_pass'))} | {verdict(row.get('disjunctive_counts_pass'))} | "
                    f"{traps} | {verdict(row.get('comparison_pass'))} |"
                )
        ep = (mode_data.get("elasticpress") or {}).get("correctness") or {}
        if ep:
            lines.extend(["", f"ElasticPress widgets · {verdict(ep.get('widgets_pass'))}. "
                          f"Match controls · {verdict(ep.get('controls_pass'))}."])
        lines.extend([
            "", "### C5 Elasticsearch outages with Footwear selected", "",
            "First response per outage. The JSON includes two follow-up requests under the same fault.", "",
            "| Mode | Condition | HTTP | ms | Engine | Fallback reason | Total / expected | Cards | All IDs in Footwear |",
            "| --- | --- | ---: | ---: | --- | --- | ---: | ---: | --- |",
        ])
        for mode, d in mode_data.items():
            if mode not in ("xfacets-managed", "elasticpress"):
                continue
            for key in ("C5a_es_stopped", "C5b_es_paused"):
                out = (d["outage"] or {}).get(key, {})
                lines.append(
                    f"| {mode} | {key} | {out.get('status_code', '-')} | {out.get('elapsed_ms', '-')} | "
                    f"{out.get('engine', '-')} | {out.get('fallback_reason', '-')} | "
                    f"{out.get('total_count', '-')} / {out.get('expected_total', '-')} | "
                    f"{out.get('returned_products', '-')} | {verdict(out.get('all_ids_in_footwear'))} |"
                )

        lines.extend(["", "### First requests in sequence (ms)", "",
                      "| Mode | Reset method | S1 | S2 | S3 | S4 | S5 | S6 |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for mode, d in mode_data.items():
            http = d["http"] or {}
            cold = http.get("cold", {})
            cells = [f"{r['elapsed_ms']} (HTTP {r['status_code']}, {r['fallback_reason']})" for r in cold.values()]
            lines.append(f"| {mode} | {http.get('cold_phase_method', '-')} | " + " | ".join(cells or ["-"] * 6) + " |")

        lines.extend(["", "### Warm interactive latency (p50 / p95 / p99, errors and fallbacks)", "",
                      "Diagnostic timings are excluded from comparison charts.", ""])
        header = "| Scenario | " + " | ".join(MODE_LABELS.get(m, m) for m in mode_data) + " |"
        sep = "| --- | " + " | ".join("---:" for _ in mode_data) + " |"
        lines.extend([header, sep])
        for sid in (
            "S1_shop_initial",
            "S2_single_facet",
            "S3_multi_facet_disjunctive",
            "S4_search_plus_facets",
            "S5_variation_stock",
            "S6_sort_paginate",
        ):
            cells = []
            for mode, d in mode_data.items():
                st = ((d.get("http") or {}).get("warm_interactive") or {}).get(sid)
                cells.append(format_latency_cell(st))
            lines.append(f"| `{sid}` | " + " | ".join(cells) + " |")
        lines.append("")

        lines.extend([
            "### Concurrency on the S2 + S4 mix", "",
            "| Mode | c | n | p50 / p95 / p99 (ms) | Wall (s) | Valid RPS | Decoded bytes | Errors | Fallbacks | Comparison |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ])
        for mode, d in mode_data.items():
            for level, st in (d["http"] or {}).get("concurrency_s2_s4_mix", {}).items():
                lines.append(
                    f"| {mode} | {level[1:]} | {st['samples']} | {st['p50_ms']} / {st['p95_ms']} / {st['p99_ms']} | "
                    f"{st['wall_seconds']} | {st['throughput_rps']} | {format_bytes(st['response_bytes'])} | "
                    f"{st['error_count']} | {st['fallback_count']} | {verdict(st.get('comparison_pass'))} |"
                )

        lines.extend(["", "### Chrome Footwear interactions (p50 / p95 ms)", "",
                      "| Mode | Chrome | Load | Apply | Reset | Overall |",
                      "| --- | --- | ---: | ---: | ---: | ---: |"])
        for mode, d in mode_data.items():
            browser = d["browser"] or {}
            br = browser.get("summary", {})
            cells = [f"{br.get(k + '_p50_ms', '-')} / {br.get(k + '_p95_ms', '-')}"
                     for k in ("initial_load", "apply", "reset", "interaction")]
            lines.append(f"| {mode} | {browser.get('chrome_version', '-')} | " + " | ".join(cells) + " |")
        lines.append("")

        fig_path = fig_dir / f"latency-p95-{profile}.html"
        fig_path.write_text(render_p95_chart_html(profile, run_tag, mode_data))

    out_md = run_dir / "summary.md"
    out_md.write_text("\n".join(lines) + "\n")
    print(f"Summary written: {out_md}")


if __name__ == "__main__":
    main()
