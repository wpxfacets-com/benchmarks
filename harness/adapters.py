"""Shared HTTP request builders and response parsers for every benchmark mode."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests


@dataclass
class QueryOutcome:
    status_code: int
    elapsed_ms: float
    response_bytes: int
    total_count: int | None = None
    count_relation: str = "unknown"
    widget_counts: dict[str, int] = field(default_factory=dict)
    ep_control: dict[str, Any] = field(default_factory=dict)
    parent_ids: list[int] = field(default_factory=list)
    brand_counts: dict[str, int] = field(default_factory=dict)
    engine: str = ""
    fallback_reason: str = "none"
    transport_kind: str = ""
    error: str = ""

    def successful(self, mode: str) -> bool:
        # Core intentionally selects SQL and reports filter_mode in telemetry.
        local_sql = mode == "xfacets-local" and self.fallback_reason == "filter_mode"
        return (
            self.status_code == 200 and not self.error
            and (self.fallback_reason in ("", "none") or local_sql)
        )


_RE_POST_ID = re.compile(r'\bpost-(\d+)\b')
_RE_DATA_PID = re.compile(r'data-product_id=["\'](\d+)["\']')
_RE_WC_COUNT_OF = re.compile(
    r'Showing\s+\d+(?:&ndash;|&mdash;|&#8211;|&#8212;|[\u2013\u2014\-])\d+\s+of\s+([\d,]+)\s+results?',
    re.I,
)
_RE_WC_COUNT_SINGLE = re.compile(r'Showing\s+(?:the\s+single\s+result|all\s+([\d,]+)\s+results?)', re.I)
_RE_FWP_VAL = re.compile(
    r'data-value=["\']([^"\']+)["\'][^>]*>.*?facetwp-counter["\']>\((\d+)\)<',
    re.S | re.I,
)
_RE_EP_FACET = re.compile(
    r'data-term-slug=["\']([^"\']+)["\'][^>]*><a[^>]*ep_filter_product_brand=[^>]*>.*?<span>\((\d+)\)</span>',
    re.S | re.I,
)


def parse_wc_product_ids(html: str) -> list[int]:
    """Preserve duplicate cards so the membership gate can reject them."""
    ids: list[int] = []
    seen: set[int] = set()
    # Prefer <li class="... product ... post-123 ..."> matches inside product list.
    for m in re.finditer(r'<li[^>]*class=["\'][^"\']*\bproduct\b[^"\']*["\'][^>]*>', html, re.I):
        tag = m.group(0)
        pm = _RE_POST_ID.search(tag)
        if pm:
            ids.append(int(pm.group(1)))
    if not ids:
        for m in _RE_DATA_PID.finditer(html):
            pid = int(m.group(1))
            if pid not in seen:
                seen.add(pid)
                ids.append(pid)
    return ids


def parse_wc_total(html: str) -> int | None:
    m = _RE_WC_COUNT_OF.search(html)
    if m:
        return int(m.group(1).replace(",", ""))
    m = _RE_WC_COUNT_SINGLE.search(html)
    if m:
        if m.group(1):
            return int(m.group(1).replace(",", ""))
        return 1
    if "No products were found" in html or "woocommerce-no-products-found" in html:
        return 0
    return None


def _xfacets_query_params(scenario: dict[str, Any]) -> dict[str, str]:
    params: dict[str, str] = {}
    filters = scenario.get("filters") or {}
    if filters.get("product_cat"):
        params["f_product_cat"] = ",".join(filters["product_cat"])
    if filters.get("product_brand"):
        params["f_product_brand"] = ",".join(filters["product_brand"])
    if filters.get("color"):
        params["f_color"] = ",".join(filters["color"])
    if filters.get("size"):
        params["f_size"] = ",".join(filters["size"])
    if filters.get("price"):
        lo, hi = filters["price"]
        params["f_price"] = f"{lo},{hi}"
    if filters.get("stock"):
        params["f_stock"] = ",".join(filters["stock"])
    if scenario.get("search"):
        params["xfacets_q"] = str(scenario["search"])
    orderby = str(scenario.get("orderby") or "date")
    if orderby == "price":
        params["f_sort"] = "price-asc"
    elif orderby == "date":
        params["f_sort"] = "published-desc"  # date-desc is rejected by the public allowlist.
    page = int(scenario.get("page") or 1)
    if page > 1:
        params["f_page"] = str(page)
    return params


def _extract_xfacets_brand_counts(facets_payload: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    if isinstance(facets_payload, dict) and isinstance(facets_payload.get("product_brand"), dict):
        brand_obj = facets_payload["product_brand"]
        values = brand_obj.get("values") or []
        if isinstance(values, dict):
            values = list(values.values())
        for v in values:
            if not isinstance(v, dict):
                continue
            slug = str(v.get("slug") or v.get("value") or "")
            cnt = v.get("count")
            if slug and cnt is not None:
                try:
                    out[slug] = int(cnt)
                except (TypeError, ValueError):
                    pass
    return out


def _facetwp_payload(scenario: dict[str, Any]) -> dict[str, Any]:
    filters = scenario.get("filters") or {}
    # FacetWP woo/stock_status indexes "1" for In Stock and "0" for Out of Stock.
    stock_vals = ["1" if s == "instock" else ("0" if s == "outofstock" else s) for s in (filters.get("stock") or [])]
    fwp_facets: dict[str, Any] = {
        "search": str(scenario.get("search") or ""),
        "product_cat": list(filters.get("product_cat") or []),
        "product_brand": list(filters.get("product_brand") or []),
        "color": list(filters.get("color") or []),
        "size": list(filters.get("size") or []),
        "price": [str(x) for x in filters["price"]] if filters.get("price") else [],
        "stock": stock_vals,
    }
    url_vars: dict[str, Any] = {}
    get_params: dict[str, str] = {}
    orderby = str(scenario.get("orderby") or "date")
    if orderby in ("price", "date"):
        get_params["orderby"] = orderby
    page = int(scenario.get("page") or 1)
    soft = page > 1 or scenario.get("id") == "S6_sort_paginate" or scenario.get("sort_only", False)
    return {
        "action": "facetwp_refresh",
        "data": {
            "facets": fwp_facets,
            "frozen_facets": {},
            "http_params": {
                "get": get_params,
                "uri": "",
                "url_vars": url_vars,
            },
            "template": "wp",
            "extras": {
                "counts": True,
                "pager": True,
                "sort": "default",
            },
            "soft_refresh": int(soft),
            "is_bfcache": 0,
            "first_load": 0,
            "paged": page,
        },
    }


def _elasticpress_query_params(scenario: dict[str, Any]) -> dict[str, str]:
    params: dict[str, str] = {"post_type": "product"}
    filters = scenario.get("filters") or {}
    if filters.get("product_cat"):
        params["ep_filter_product_cat"] = ",".join(filters["product_cat"])
    if filters.get("product_brand"):
        params["ep_filter_product_brand"] = ",".join(filters["product_brand"])
    if filters.get("color"):
        params["ep_filter_pa_color"] = ",".join(filters["color"])
    if filters.get("size"):
        params["ep_filter_pa_size"] = ",".join(filters["size"])
    if filters.get("price"):
        lo, hi = filters["price"]
        params["min_price"] = str(lo)
        params["max_price"] = str(hi)
    if filters.get("stock"):
        params["stock_status"] = str(filters["stock"][0])
    if scenario.get("search"):
        params["s"] = str(scenario["search"])
    orderby = str(scenario.get("orderby") or "date")
    if orderby == "price":
        params["orderby"] = "price"
    elif orderby == "date":
        params["orderby"] = "date"
    page = int(scenario.get("page") or 1)
    if page > 1:
        params["paged"] = str(page)
    return params


def execute_scenario(
    session: requests.Session,
    base_url: str,
    mode: str,
    scenario: dict[str, Any],
    surface: str = "interactive",
    timeout: float = 60.0,
    ep_control: str = "",
) -> QueryOutcome:
    """Execute one benchmark scenario against the live WordPress instance."""
    base = base_url.rstrip("/")
    t0 = time.perf_counter()
    try:
        if mode in ("xfacets-local", "xfacets-managed"):
            params = _xfacets_query_params(scenario)
            if surface == "interactive":
                url = f"{base}/wp-json/xfacets/v1/search/products"
                resp = session.get(url, params=params, timeout=timeout)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                engine = resp.headers.get("X-Bench-Engine", "")
                fallback = resp.headers.get("X-Bench-Fallback", "none")
                if resp.status_code != 200:
                    return QueryOutcome(
                        status_code=resp.status_code,
                        elapsed_ms=elapsed_ms,
                        response_bytes=len(resp.content),
                        engine=engine,
                        fallback_reason=fallback,
                        transport_kind="rest_json",
                        error=resp.text[:300],
                    )
                data = resp.json()
                html = str(data.get("html") or "")
                return QueryOutcome(
                    status_code=resp.status_code,
                    elapsed_ms=elapsed_ms,
                    response_bytes=len(resp.content),
                    total_count=int(data["count"]) if data.get("count") is not None else None,
                    count_relation=data.get("count_relation") or resp.headers.get("X-Bench-Count-Relation", "unknown"),
                    parent_ids=parse_wc_product_ids(html),
                    brand_counts=_extract_xfacets_brand_counts(data.get("facets")),
                    engine=engine or "unknown",
                    fallback_reason=fallback,
                    transport_kind="rest_json",
                )
            else:
                resp = session.get(f"{base}/", params=params, timeout=timeout)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                html = resp.text
                return QueryOutcome(
                    status_code=resp.status_code,
                    elapsed_ms=elapsed_ms,
                    response_bytes=len(resp.content),
                    total_count=parse_wc_total(html),
                    parent_ids=parse_wc_product_ids(html),
                    count_relation=resp.headers.get("X-Bench-Count-Relation", "unknown"),
                    engine=resp.headers.get("X-Bench-Engine", "unknown"),
                    fallback_reason=resp.headers.get("X-Bench-Fallback", "none"),
                    transport_kind="ssr_html",
                )

        if mode == "facetwp":
            if surface == "interactive":
                payload = _facetwp_payload(scenario)
                resp = session.post(
                    f"{base}/",
                    json=payload,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    timeout=timeout,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status_code != 200:
                    return QueryOutcome(
                        status_code=resp.status_code,
                        elapsed_ms=elapsed_ms,
                        response_bytes=len(resp.content),
                        engine="facetwp_mysql",
                        transport_kind="ajax_json",
                        error=resp.text[:300],
                    )
                data = resp.json()
                tpl = str(data.get("template") or "")
                pager = (data.get("settings") or {}).get("pager") or {}
                total = int(pager["total_rows"]) if "total_rows" in pager else parse_wc_total(tpl)
                brand_html = str((data.get("facets") or {}).get("product_brand") or "")
                brand_counts = {m.group(1): int(m.group(2)) for m in _RE_FWP_VAL.finditer(brand_html)}
                return QueryOutcome(
                    status_code=resp.status_code,
                    elapsed_ms=elapsed_ms,
                    response_bytes=len(resp.content),
                    total_count=total,
                    parent_ids=parse_wc_product_ids(tpl),
                    brand_counts=brand_counts,
                    engine="facetwp_mysql",
                    transport_kind="ajax_json",
                )
            else:
                # Prefix is configured as fwp_. Let requests encode commas once.
                payload = _facetwp_payload(scenario)["data"]
                params = dict(payload["http_params"]["get"])
                for key, values in payload["facets"].items():
                    if values:
                        params[f"fwp_{key}"] = values if isinstance(values, str) else ",".join(values)
                if payload["paged"] > 1:
                    params["fwp_paged"] = str(payload["paged"])
                resp = session.get(f"{base}/", params=params, timeout=timeout)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return QueryOutcome(
                    status_code=resp.status_code,
                    elapsed_ms=elapsed_ms,
                    response_bytes=len(resp.content),
                    total_count=parse_wc_total(resp.text),
                    parent_ids=parse_wc_product_ids(resp.text),
                    engine="facetwp_mysql",
                    transport_kind="ssr_html",
                )

        if mode == "elasticpress":
            params = _elasticpress_query_params(scenario)
            if scenario.get("category_archive"):
                params["product_cat"] = params.pop("ep_filter_product_cat")
            headers = {"X-Bench-EP-Control": ep_control} if ep_control else {}
            resp = session.get(f"{base}/", params=params, headers=headers, timeout=timeout)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            html = resp.text
            diagnostic = None
            if ep_control:
                diagnostic = re.search(r'<script type="application/json" id="xft77-ep-control">(.*?)</script>', html, re.S)
            widgets = {}
            if scenario.get("id") == "S1_shop_initial":
                for number in range(2, 6):
                    widget = f"ep-facet-{number}"
                    widgets[widget] = len(re.findall(rf"""<[^>]+\sid=["']{widget}["']""", html, re.I))
            brand_counts = {
                urllib.parse.unquote(m.group(1)): int(m.group(2))
                for m in _RE_EP_FACET.finditer(html)
            }
            return QueryOutcome(
                status_code=resp.status_code,
                elapsed_ms=elapsed_ms,
                response_bytes=len(resp.content),
                total_count=parse_wc_total(html),
                parent_ids=parse_wc_product_ids(html),
                brand_counts=brand_counts,
                widget_counts=widgets,
                ep_control=json.loads(diagnostic.group(1)) if diagnostic else {},
                count_relation=resp.headers.get("X-Bench-Count-Relation", "unknown"),
                engine=resp.headers.get("X-Bench-Engine", "unknown"),
                fallback_reason=resp.headers.get("X-Bench-Fallback", "none"),
                transport_kind="ssr_html",
            )

        raise ValueError(f"Unsupported mode: {mode}")
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return QueryOutcome(
            status_code=0,
            elapsed_ms=elapsed_ms,
            response_bytes=0,
            error=f"{type(exc).__name__}: {exc}",
        )
