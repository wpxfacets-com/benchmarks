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
    base = f"{st['p50_ms']} / {st['p95_ms']} ms"
    if error_count > 0:
        err_pct = round(float(st.get("error_rate") or 0.0) * 100.0)
        return f"{base} ({err_pct}% err)"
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
            if int(st.get("ok_samples") or 0) == 0:
                continue
            val = float(st.get("p95_ms") or 0.0)
            if val > max_val:
                max_val = val

    rows_html = []
    for sid, label in scenarios:
        bars = []
        for m in modes:
            st = ((mode_data[m].get("http") or {}).get("warm_interactive") or {}).get(sid, {})
            samples = int(st.get("samples") or 0)
            ok_samples = int(st.get("ok_samples") or 0)
            if samples > 0 and ok_samples == 0:
                err_txt = format_error_label(st)
                bars.append(
                    f'<div class="bar-row">'
                    f'<span class="bar-mode">{html.escape(MODE_LABELS.get(m, m))}</span>'
                    f'<div class="bar-track"><div class="bar-fill bar-err" style="width:100%"></div></div>'
                    f'<span class="bar-val bar-val-err">{html.escape(err_txt)}</span>'
                    f'</div>'
                )
            else:
                val = float(st.get("p95_ms") or 0.0)
                pct = max(2.0, (val / max_val) * 100.0)
                err_suffix = ""
                if int(st.get("error_count") or 0) > 0:
                    err_suffix = f" ({round(float(st.get('error_rate') or 0.0) * 100.0)}% err)"
                bars.append(
                    f'<div class="bar-row">'
                    f'<span class="bar-mode">{html.escape(MODE_LABELS.get(m, m))}</span>'
                    f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{colors.get(m, "#334155")}"></div></div>'
                    f'<span class="bar-val">{val:.1f} ms{html.escape(err_suffix)}</span>'
                    f'</div>'
                )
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
  .bar-err {{ background: repeating-linear-gradient(45deg, #fecaca, #fecaca 6px, #fee2e2 6px, #fee2e2 12px); }}
  .bar-val {{ text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; color: #0f172a; }}
  .bar-val-err {{ color: #b91c1c; }}
  .meta {{ margin-top: 16px; font-size: 11.5px; color: #64748b; }}
</style>
</head>
<body>
<div class="fig" id="figure-root">
  <div class="legend">{legend}</div>
  {"".join(rows_html)}
  <div class="meta">Warm interactive p95 response time (ms, lower is better) · Profile: {html.escape(profile)} · Run: {html.escape(run_tag)}</div>
</div>
</body>
</html>
"""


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

        lines.append(f"## Profile: `{profile}`")
        lines.append("")

        # Indexing & storage table
        lines.append("### Indexing & Storage Footprint")
        lines.append("")
        lines.append("| Mode | Full Index (s) | Products/min | Incremental 100 (s) | Indexed Docs/Rows | Storage |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for mode, d in mode_data.items():
            idx = d.get("indexing") or {}
            storage = format_bytes(int(idx.get("es_index_bytes") or 0) + int(idx.get("mysql_index_bytes") or 0))
            lines.append(
                f"| **{MODE_LABELS.get(mode, mode)}** | {idx.get('full_index_seconds', '-')} | "
                f"{idx.get('products_per_minute', '-')} | {idx.get('incremental_100_seconds', '-')} | "
                f"{idx.get('indexed_documents', '-')} | {storage} |"
            )
        lines.append("")

        # Correctness table
        lines.append("### Correctness Gate (before timing)")
        lines.append("")
        lines.append("| Mode | All HTTP 200 | S5 Strict Variation Stock | S5 Parent-Only Match | C5 Outage Fallback |")
        lines.append("| --- | --- | --- | --- | --- |")
        for mode, d in mode_data.items():
            cor = d.get("correctness") or {}
            out = d.get("outage") or {}
            c5 = "N/A (local)" if not out else f"HTTP {out.get('status_code')} ({out.get('engine')}, fb={out.get('fallback_reason')}, items={out.get('returned_products')})"
            lines.append(
                f"| **{MODE_LABELS.get(mode, mode)}** | {cor.get('all_http_200', '-')} | "
                f"{cor.get('variation_stock_strict_pass', '-')} | {cor.get('variation_stock_parent_only_match', '-')} | {c5} |"
            )
        lines.append("")

        # Warm p50 / p95 table
        lines.append("### Warm Interactive Latency (p50 / p95 ms)")
        lines.append("")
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

        # Concurrency & Browser summary
        lines.append("### Concurrency (S3+S4 Mix p95 / RPS) & Browser Interaction")
        lines.append("")
        lines.append("| Mode | c=1 p95 (RPS) | c=5 p95 (RPS) | c=10 p95 (RPS) | Browser Load p50 | Browser Click p50 / p95 |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for mode, d in mode_data.items():
            conc = (d.get("http") or {}).get("concurrency_s3_s4_mix") or {}
            br = (d.get("browser") or {}).get("summary") or {}
            def c_fmt(key: str) -> str:
                s = conc.get(key)
                if not s:
                    return "-"
                if int(s.get("samples") or 0) > 0 and int(s.get("ok_samples") or 0) == 0:
                    return format_error_label(s)
                base = f"{s['p95_ms']}ms ({s['throughput_rps']})"
                if int(s.get("error_count") or 0) > 0:
                    err_pct = round(float(s.get("error_rate") or 0.0) * 100.0)
                    return f"{base} [{err_pct}% err]"
                return base
            br_load = f"{br.get('initial_load_p50_ms', '-')}ms" if br else "-"
            br_clk = f"{br.get('interaction_p50_ms', '-')} / {br.get('interaction_p95_ms', '-')}ms" if br else "-"
            lines.append(f"| **{MODE_LABELS.get(mode, mode)}** | {c_fmt('c1')} | {c_fmt('c5')} | {c_fmt('c10')} | {br_load} | {br_clk} |")
        lines.append("")

        fig_path = fig_dir / f"latency-p95-{profile}.html"
        fig_path.write_text(render_p95_chart_html(profile, run_tag, mode_data))

    out_md = run_dir / "summary.md"
    out_md.write_text("\n".join(lines) + "\n")
    print(f"Summary written: {out_md}")


if __name__ == "__main__":
    main()
