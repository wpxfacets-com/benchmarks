# XFT-77 Benchmark Summary — `vps-cpx32`

## Profile: `10k`

### Indexing & Storage Footprint

| Mode | Full Index (s) | Products/min | Reindex 100 unchanged (s) | Indexed Docs/Rows | Index storage | Full index PHP peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 68.892 | 8709.3 | 1.887 | 10006 | 25.1 MiB | - |
| **FacetWP (MySQL Index Table)** | 266.19 | 2254 | 4.755 | 98356 | 18.0 MiB | 160.1 MiB |
| **WPXFacets Core (Local WP Query)** | 0 | 0 | 0 | 10000 | 0 B | - |
| **WPXFacets Managed (Gateway + ES 8.19)** | 84.488 | 7101.6 | 2.244 | 27772 | 37.2 MiB | - |

### Repeated price and stock changes on 100 simple products

Save times include plugin hooks. Explicit reindex time includes CLI launch for ElasticPress.

| Mode | WooCommerce saves by round (s) | Explicit reindex by round (s) |
| --- | ---: | ---: |
| elasticpress | 6.289, 2.931, 2.711 | 1.521, 1.236, 1.176 |
| facetwp | 5.864, 4.485, 4.396 | 1.325, 1.379, 1.262 |
| xfacets-local | 5.47, 3.704, 3.013 | - |
| xfacets-managed | 5.259, 3.2, 3.176 | 2.109, 2.037, 1.956 |

### Correctness before timing

Membership checks the rendered page, plus every page for S5. Order is unscored for search relevance. C2 requires the three disjunctive brand counts. A dash means unverified or inapplicable.

| Mode | Scenario | HTTP | Total / strict | Relation | Total | Membership | Order | Brand counts | S5 traps (page 1 / all) | Comparison |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| elasticpress | S1_shop_initial | 200 | 10000 / 10000 | eq | pass | pass | pass | pass | - | pass |
| elasticpress | S2_single_facet | 200 | 2090 / 2090 | eq | pass | pass | pass | pass | - | pass |
| elasticpress | S3_multi_facet_disjunctive | 200 | 0 / 199 | eq | fail | fail | fail | fail | - | fail |
| elasticpress | S4_search_plus_facets | 200 | 129 / 129 | eq | pass | pass | - | pass | - | pass |
| elasticpress | S5_variation_stock | 200 | 259 / 71 | eq | fail | fail | fail | fail | 0 / 150 | fail |
| elasticpress | S6_sort_paginate | 200 | 2136 / 2136 | eq | pass | pass | pass | pass | - | pass |
| facetwp | S1_shop_initial | 200 | 10000 / 10000 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S2_single_facet | 200 | 2090 / 2090 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S3_multi_facet_disjunctive | 200 | 199 / 199 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S4_search_plus_facets | 200 | 129 / 129 | unknown | pass | pass | - | pass | - | pass |
| facetwp | S5_variation_stock | 200 | 239 / 71 | unknown | fail | fail | fail | fail | 0 / 150 | fail |
| facetwp | S6_sort_paginate | 200 | 2136 / 2136 | unknown | pass | pass | pass | - | - | pass |
| xfacets-local | S1_shop_initial | 200 | 10000 / 10000 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S2_single_facet | 200 | 2090 / 2090 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S3_multi_facet_disjunctive | 200 | 199 / 199 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S4_search_plus_facets | 200 | 129 / 129 | eq | pass | pass | - | pass | - | pass |
| xfacets-local | S5_variation_stock | 200 | 71 / 71 | eq | pass | pass | pass | pass | 0 / 0 | pass |
| xfacets-local | S6_sort_paginate | 200 | 2136 / 2136 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S1_shop_initial | 200 | 10000 / 10000 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S2_single_facet | 200 | 2090 / 2090 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S3_multi_facet_disjunctive | 200 | 199 / 199 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S4_search_plus_facets | 200 | 129 / 129 | eq | pass | pass | - | pass | - | pass |
| xfacets-managed | S5_variation_stock | 200 | 71 / 71 | eq | pass | pass | pass | pass | 0 / 0 | pass |
| xfacets-managed | S6_sort_paginate | 200 | 2136 / 2136 | eq | pass | pass | pass | pass | - | pass |

ElasticPress widgets · pass. Match controls · pass.

### C5 Elasticsearch outages with Footwear selected

First response per outage. The JSON includes two follow-up requests under the same fault.

| Mode | Condition | HTTP | ms | Engine | Fallback reason | Total / expected | Cards | All IDs in Footwear |
| --- | --- | ---: | ---: | --- | --- | ---: | ---: | --- |
| elasticpress | C5a_es_stopped | 200 | 171.55 | wordpress | ep_es_unavailable | 10000 / 2090 | 12 | fail |
| elasticpress | C5b_es_paused | 200 | 5177.23 | wordpress | ep_es_unavailable | 10000 / 2090 | 12 | fail |
| xfacets-managed | C5a_es_stopped | 200 | 479.96 | wordpress | http_error | 2090 / 2090 | 12 | pass |
| xfacets-managed | C5b_es_paused | 200 | 1523.23 | wordpress | http_error | 2090 / 2090 | 12 | pass |

### First requests in sequence (ms)

| Mode | Reset method | S1 | S2 | S3 | S4 | S5 | S6 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| elasticpress | single_restart_sequential | 1312.46 (HTTP 200, none) | 206.54 (HTTP 200, none) | 179.23 (HTTP 200, none) | 242.97 (HTTP 200, none) | 177.27 (HTTP 200, none) | 188.14 (HTTP 200, none) |
| facetwp | single_restart_sequential | 1392.79 (HTTP 200, none) | 704.36 (HTTP 200, none) | 693.62 (HTTP 200, none) | 747.31 (HTTP 200, none) | 631.75 (HTTP 200, none) | 601.92 (HTTP 200, none) |
| xfacets-local | single_restart_sequential | 1486.19 (HTTP 200, filter_mode) | 420.91 (HTTP 200, filter_mode) | 473.48 (HTTP 200, filter_mode) | 339.78 (HTTP 200, filter_mode) | 1598.52 (HTTP 200, filter_mode) | 368.85 (HTTP 200, filter_mode) |
| xfacets-managed | single_restart_sequential | 1591.48 (HTTP 200, none) | 244.54 (HTTP 200, none) | 224.2 (HTTP 200, none) | 218.9 (HTTP 200, none) | 274.44 (HTTP 200, none) | 193.97 (HTTP 200, none) |

### Warm interactive latency (p50 / p95 / p99, errors and fallbacks)

Diagnostic timings are excluded from comparison charts.

| Scenario | ElasticPress (Direct ES 8.19) | FacetWP (MySQL Index Table) | WPXFacets Core (Local WP Query) | WPXFacets Managed (Gateway + ES 8.19) |
| --- | ---: | ---: | ---: | ---: |
| `S1_shop_initial` | 149.7 / 185.51 / 193.78 ms (0 err, 0 fb) | 520.21 / 554.89 / 587.65 ms (0 err, 0 fb) | 480.12 / 548.7 / 561.98 ms (0 err, 0 fb) | 186.85 / 241.76 / 281.48 ms (0 err, 0 fb) |
| `S2_single_facet` | 164.07 / 203.86 / 222.47 ms (0 err, 0 fb) | 731.67 / 795.65 / 829.43 ms (0 err, 0 fb) | 404.28 / 455.99 / 463.13 ms (0 err, 0 fb) | 209.76 / 258.83 / 265.19 ms (0 err, 0 fb) |
| `S3_multi_facet_disjunctive` | 134.3 / 179.96 / 183.84 ms (0 err, 0 fb) · diagnostic | 636.32 / 769.43 / 817.44 ms (0 err, 0 fb) | 451.88 / 490.25 / 496.12 ms (0 err, 0 fb) | 190.45 / 230.79 / 251.89 ms (0 err, 0 fb) |
| `S4_search_plus_facets` | 168.95 / 212.33 / 223.76 ms (0 err, 0 fb) | 640.94 / 693.85 / 717.29 ms (0 err, 0 fb) | 343.59 / 392.49 / 396.22 ms (0 err, 0 fb) | 199.05 / 236.79 / 246.29 ms (0 err, 0 fb) |
| `S5_variation_stock` | 158.66 / 205.95 / 222.95 ms (0 err, 0 fb) · diagnostic | 592.0 / 731.02 / 764.38 ms (0 err, 0 fb) · diagnostic | 1538.4 / 1600.66 / 1629.26 ms (0 err, 0 fb) | 174.87 / 238.98 / 253.44 ms (0 err, 0 fb) |
| `S6_sort_paginate` | 159.0 / 198.84 / 202.18 ms (0 err, 0 fb) | 493.82 / 542.44 / 550.25 ms (0 err, 0 fb) | 324.27 / 384.22 / 390.33 ms (0 err, 0 fb) | 187.05 / 244.02 / 253.58 ms (0 err, 0 fb) |

### Concurrency on the S2 + S4 mix

| Mode | c | n | p50 / p95 / p99 (ms) | Wall (s) | Valid RPS | Decoded bytes | Errors | Fallbacks | Comparison |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| elasticpress | 1 | 40 | 169.14 / 211.85 / 216.15 | 6.904 | 5.79 | 7.8 MiB | 0 | 0 | pass |
| elasticpress | 5 | 40 | 169.54 / 265.71 / 270.57 | 1.54 | 25.98 | 7.8 MiB | 0 | 0 | pass |
| elasticpress | 10 | 40 | 363.56 / 510.51 / 546.18 | 1.537 | 26.02 | 7.8 MiB | 0 | 0 | pass |
| facetwp | 1 | 40 | 679.71 / 775.77 / 811.47 | 26.726 | 1.5 | 5.5 MiB | 0 | 0 | pass |
| facetwp | 5 | 40 | 669.35 / 875.73 / 978.08 | 5.662 | 7.06 | 5.5 MiB | 0 | 0 | pass |
| facetwp | 10 | 40 | 1337.07 / 1596.53 / 1721.75 | 5.519 | 7.25 | 5.5 MiB | 0 | 0 | pass |
| xfacets-local | 1 | 40 | 368.99 / 439.34 / 465.53 | 15.264 | 2.62 | 1.9 MiB | 0 | 0 | pass |
| xfacets-local | 5 | 40 | 386.73 / 468.85 / 492.03 | 3.183 | 12.57 | 1.9 MiB | 0 | 0 | pass |
| xfacets-local | 10 | 40 | 803.96 / 1041.35 / 1114.28 | 3.395 | 11.78 | 1.9 MiB | 0 | 0 | pass |
| xfacets-managed | 1 | 40 | 186.59 / 235.78 / 243.73 | 7.624 | 5.25 | 1.9 MiB | 0 | 0 | pass |
| xfacets-managed | 5 | 40 | 162.55 / 206.99 / 216.16 | 1.385 | 28.88 | 1.9 MiB | 0 | 0 | pass |
| xfacets-managed | 10 | 40 | 307.75 / 373.29 / 392.2 | 1.309 | 30.55 | 1.9 MiB | 0 | 0 | pass |

### Chrome Footwear interactions (p50 / p95 ms)

| Mode | Chrome | Load | Apply | Reset | Overall |
| --- | --- | ---: | ---: | ---: | ---: |
| elasticpress | Chrome/159.0.8154.112 | 204.68 / 245.92 | 295.84 / 308.44 | 296.97 / 310.9 | 296.18 / 312.99 |
| facetwp | Chrome/159.0.8154.112 | 424.37 / 457.28 | 746.99 / 830.88 | 612.8 / 641.59 | 663.61 / 810.08 |
| xfacets-local | Chrome/159.0.8154.112 | 588.41 / 627.84 | 549.89 / 576.03 | 613.52 / 642.38 | 587.58 / 638.32 |
| xfacets-managed | Chrome/159.0.8154.112 | 261.06 / 317.55 | 262.28 / 343.44 | 329.93 / 373.93 | 329.6 / 370.38 |

## Profile: `50k`

### Indexing & Storage Footprint

| Mode | Full Index (s) | Products/min | Reindex 100 unchanged (s) | Indexed Docs/Rows | Index storage | Full index PHP peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 326.408 | 9191 | 1.712 | 50006 | 121.6 MiB | - |
| **FacetWP (MySQL Index Table)** | 1322.004 | 2269.3 | 4.624 | 491596 | 80.2 MiB | 257.6 MiB |
| **WPXFacets Core (Local WP Query)** | 0 | 0 | 0 | 50000 | 0 B | - |
| **WPXFacets Managed (Gateway + ES 8.19)** | 436.493 | 6873 | 2.792 | 138701 | 144.5 MiB | - |

### Repeated price and stock changes on 100 simple products

Save times include plugin hooks. Explicit reindex time includes CLI launch for ElasticPress.

| Mode | WooCommerce saves by round (s) | Explicit reindex by round (s) |
| --- | ---: | ---: |
| elasticpress | 6.654, 3.218, 3.086 | 1.474, 1.184, 1.112 |
| facetwp | 6.128, 4.81, 4.874 | 1.37, 1.358, 1.365 |
| xfacets-local | 5.36, 3.946, 3.816 | - |
| xfacets-managed | 6.423, 3.775, 3.682 | 1.993, 2.36, 1.468 |

### Correctness before timing

Membership checks the rendered page, plus every page for S5. Order is unscored for search relevance. C2 requires the three disjunctive brand counts. A dash means unverified or inapplicable.

| Mode | Scenario | HTTP | Total / strict | Relation | Total | Membership | Order | Brand counts | S5 traps (page 1 / all) | Comparison |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| elasticpress | S1_shop_initial | 200 | 10000 / 50000 | gte | pass | pass | pass | pass | - | pass |
| elasticpress | S2_single_facet | 200 | 9961 / 9961 | eq | pass | pass | pass | pass | - | pass |
| elasticpress | S3_multi_facet_disjunctive | 200 | 0 / 839 | eq | fail | fail | fail | fail | - | fail |
| elasticpress | S4_search_plus_facets | 200 | 635 / 635 | eq | pass | pass | - | pass | - | pass |
| elasticpress | S5_variation_stock | 200 | 1259 / 378 | eq | fail | fail | fail | fail | 0 / 750 | fail |
| elasticpress | S6_sort_paginate | 200 | 10000 / 10023 | gte | pass | pass | pass | pass | - | pass |
| facetwp | S1_shop_initial | 200 | 50000 / 50000 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S2_single_facet | 200 | 9961 / 9961 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S3_multi_facet_disjunctive | 200 | 839 / 839 | unknown | pass | pass | pass | pass | - | pass |
| facetwp | S4_search_plus_facets | 200 | 144 / 635 | unknown | fail | pass | - | fail | - | fail |
| facetwp | S5_variation_stock | 200 | 1193 / 378 | unknown | fail | fail | fail | fail | 0 / 750 | fail |
| facetwp | S6_sort_paginate | 200 | 10023 / 10023 | unknown | pass | pass | pass | - | - | pass |
| xfacets-local | S1_shop_initial | 200 | 50000 / 50000 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S2_single_facet | 200 | 9961 / 9961 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S3_multi_facet_disjunctive | 200 | 839 / 839 | eq | pass | pass | pass | pass | - | pass |
| xfacets-local | S4_search_plus_facets | 200 | 635 / 635 | eq | pass | pass | - | pass | - | pass |
| xfacets-local | S5_variation_stock | 200 | 378 / 378 | eq | pass | pass | pass | pass | 0 / 0 | pass |
| xfacets-local | S6_sort_paginate | 200 | 10023 / 10023 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S1_shop_initial | 200 | 10000 / 50000 | gte | pass | pass | pass | pass | - | pass |
| xfacets-managed | S2_single_facet | 200 | 9961 / 9961 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S3_multi_facet_disjunctive | 200 | 839 / 839 | eq | pass | pass | pass | pass | - | pass |
| xfacets-managed | S4_search_plus_facets | 200 | 635 / 635 | eq | pass | pass | - | pass | - | pass |
| xfacets-managed | S5_variation_stock | 200 | 378 / 378 | eq | pass | pass | pass | pass | 0 / 0 | pass |
| xfacets-managed | S6_sort_paginate | 200 | 10000 / 10023 | gte | pass | pass | pass | pass | - | pass |

ElasticPress widgets · pass. Match controls · pass.

### C5 Elasticsearch outages with Footwear selected

First response per outage. The JSON includes two follow-up requests under the same fault.

| Mode | Condition | HTTP | ms | Engine | Fallback reason | Total / expected | Cards | All IDs in Footwear |
| --- | --- | ---: | ---: | --- | --- | ---: | ---: | --- |
| elasticpress | C5a_es_stopped | 200 | 177.75 | wordpress | ep_es_unavailable | 50000 / 9961 | 12 | fail |
| elasticpress | C5b_es_paused | 200 | 5201.67 | wordpress | ep_es_unavailable | 50000 / 9961 | 12 | fail |
| xfacets-managed | C5a_es_stopped | 200 | 3557.37 | wordpress | http_error | 9961 / 9961 | 12 | pass |
| xfacets-managed | C5b_es_paused | 200 | 2516.65 | wordpress | http_error | 9961 / 9961 | 12 | pass |

### First requests in sequence (ms)

| Mode | Reset method | S1 | S2 | S3 | S4 | S5 | S6 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| elasticpress | single_restart_sequential | 1351.71 (HTTP 200, none) | 202.52 (HTTP 200, none) | 206.32 (HTTP 200, none) | 283.35 (HTTP 200, none) | 188.58 (HTTP 200, none) | 207.77 (HTTP 200, none) |
| facetwp | single_restart_sequential | 3838.42 (HTTP 200, none) | 3195.2 (HTTP 200, none) | 2801.97 (HTTP 200, none) | 2787.9 (HTTP 200, none) | 2775.15 (HTTP 200, none) | 2328.72 (HTTP 200, none) |
| xfacets-local | single_restart_sequential | 3713.3 (HTTP 200, filter_mode) | 1681.44 (HTTP 200, filter_mode) | 1731.41 (HTTP 200, filter_mode) | 1071.09 (HTTP 200, filter_mode) | 7337.3 (HTTP 200, filter_mode) | 1100.28 (HTTP 200, filter_mode) |
| xfacets-managed | single_restart_sequential | 1599.9 (HTTP 200, none) | 281.96 (HTTP 200, none) | 310.56 (HTTP 200, none) | 231.18 (HTTP 200, none) | 384.58 (HTTP 200, none) | 216.43 (HTTP 200, none) |

### Warm interactive latency (p50 / p95 / p99, errors and fallbacks)

Diagnostic timings are excluded from comparison charts.

| Scenario | ElasticPress (Direct ES 8.19) | FacetWP (MySQL Index Table) | WPXFacets Core (Local WP Query) | WPXFacets Managed (Gateway + ES 8.19) |
| --- | ---: | ---: | ---: | ---: |
| `S1_shop_initial` | 191.13 / 240.7 / 254.46 ms (0 err, 0 fb) | 2263.2 / 2370.95 / 2452.06 ms (0 err, 0 fb) | 1846.48 / 1928.43 / 1940.26 ms (0 err, 0 fb) | 230.32 / 294.94 / 311.23 ms (0 err, 0 fb) |
| `S2_single_facet` | 187.6 / 216.59 / 217.93 ms (0 err, 0 fb) | 3143.69 / 3232.74 / 3264.59 ms (0 err, 0 fb) | 1439.26 / 1482.67 / 1484.57 ms (0 err, 0 fb) | 239.22 / 277.11 / 293.39 ms (0 err, 0 fb) |
| `S3_multi_facet_disjunctive` | 163.11 / 180.33 / 184.62 ms (0 err, 0 fb) · diagnostic | 2730.24 / 2831.9 / 2861.35 ms (0 err, 0 fb) | 1684.64 / 1725.19 / 1728.35 ms (0 err, 0 fb) | 230.73 / 266.57 / 275.09 ms (0 err, 0 fb) |
| `S4_search_plus_facets` | 186.28 / 207.86 / 233.86 ms (0 err, 0 fb) | 2652.49 / 2743.34 / 2763.07 ms (0 err, 0 fb) · diagnostic | 1106.83 / 1142.45 / 1156.34 ms (0 err, 0 fb) | 228.5 / 271.92 / 273.67 ms (0 err, 0 fb) |
| `S5_variation_stock` | 181.01 / 212.36 / 214.26 ms (0 err, 0 fb) · diagnostic | 2612.16 / 2750.73 / 2793.03 ms (0 err, 0 fb) · diagnostic | 7351.59 / 7469.02 / 7513.71 ms (0 err, 0 fb) | 226.28 / 287.88 / 291.54 ms (0 err, 0 fb) |
| `S6_sort_paginate` | 159.99 / 208.15 / 212.92 ms (0 err, 0 fb) | 2054.57 / 2164.13 / 2214.05 ms (0 err, 0 fb) | 1008.6 / 1061.89 / 1084.16 ms (0 err, 0 fb) | 212.63 / 249.6 / 250.39 ms (0 err, 0 fb) |

### Concurrency on the S2 + S4 mix

| Mode | c | n | p50 / p95 / p99 (ms) | Wall (s) | Valid RPS | Decoded bytes | Errors | Fallbacks | Comparison |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| elasticpress | 1 | 40 | 180.67 / 221.33 / 243.9 | 7.466 | 5.36 | 11.7 MiB | 0 | 0 | pass |
| elasticpress | 5 | 40 | 193.28 / 237.76 / 252.05 | 1.636 | 24.45 | 11.7 MiB | 0 | 0 | pass |
| elasticpress | 10 | 40 | 356.75 / 499.43 / 507.05 | 1.504 | 26.6 | 11.7 MiB | 0 | 0 | pass |
| facetwp | 1 | 40 | 2882.13 / 3207.41 / 3237.73 | 115.898 | 0.35 | 7.5 MiB | 0 | 0 | fail |
| facetwp | 5 | 40 | 3215.17 / 4578.07 / 4666.78 | 28.569 | 1.4 | 7.5 MiB | 0 | 0 | fail |
| facetwp | 10 | 40 | 6051.42 / 9232.21 / 9541.99 | 29.14 | 1.37 | 7.5 MiB | 0 | 0 | fail |
| xfacets-local | 1 | 40 | 1297.12 / 1501.56 / 1516.12 | 51.23 | 0.78 | 2.5 MiB | 0 | 0 | pass |
| xfacets-local | 5 | 40 | 1493.96 / 2094.92 / 2182.14 | 12.837 | 3.12 | 2.5 MiB | 0 | 0 | pass |
| xfacets-local | 10 | 40 | 3010.78 / 4107.5 / 4501.43 | 13.041 | 3.07 | 2.5 MiB | 0 | 0 | pass |
| xfacets-managed | 1 | 40 | 225.69 / 260.2 / 280.01 | 8.893 | 4.5 | 2.5 MiB | 0 | 0 | pass |
| xfacets-managed | 5 | 40 | 170.07 / 217.28 / 233.54 | 1.448 | 27.62 | 2.5 MiB | 0 | 0 | pass |
| xfacets-managed | 10 | 40 | 341.31 / 453.84 / 467.78 | 1.407 | 28.43 | 2.5 MiB | 0 | 0 | pass |

### Chrome Footwear interactions (p50 / p95 ms)

| Mode | Chrome | Load | Apply | Reset | Overall |
| --- | --- | ---: | ---: | ---: | ---: |
| elasticpress | Chrome/159.0.8154.112 | 223.25 / 273.81 | 336.61 / 354.81 | 305.23 / 341.42 | 314.28 / 354.31 |
| facetwp | Chrome/159.0.8154.112 | 1312.17 / 1402.08 | 3164.03 / 3397.28 | 2380.61 / 2476.71 | 2814.34 / 3334.56 |
| xfacets-local | Chrome/159.0.8154.112 | 1947.49 / 2266.14 | 1611.86 / 1633.8 | 2034.58 / 2084.5 | 1815.34 / 2071.74 |
| xfacets-managed | Chrome/159.0.8154.112 | 304.3 / 337.63 | 345.86 / 402.09 | 395.45 / 438.74 | 378.92 / 430.39 |

