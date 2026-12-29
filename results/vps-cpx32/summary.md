# XFT-77 Benchmark Summary — `vps-cpx32`

## Profile: `10k`

### Indexing & Storage Footprint

| Mode | Full Index (s) | Products/min | Incremental 100 (s) | Indexed Docs/Rows | Storage |
| --- | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 56.873 | 10549.8 | 1.653 | 10006 | 23.2 MiB |
| **FacetWP (MySQL Index Table)** | 206.066 | 2911.7 | 3.284 | 86852 | 16.0 MiB |
| **WPXFacets Core (Local WP Query)** | 0 | 0 | 0 | 10000 | 0 B |
| **WPXFacets Managed (Gateway + ES 8.19)** | 77.529 | 7739 | 1.582 | 27772 | 37.4 MiB |

### Correctness Gate (before timing)

| Mode | All HTTP 200 | S5 Strict Variation Stock | S5 Parent-Only Match | C5 Outage Fallback |
| --- | --- | --- | --- | --- |
| **ElasticPress (Direct ES 8.19)** | True | False | True | HTTP 200 (wordpress, fb=ep_es_unavailable, items=12) |
| **FacetWP (MySQL Index Table)** | True | True | False | N/A (local) |
| **WPXFacets Core (Local WP Query)** | True | True | False | N/A (local) |
| **WPXFacets Managed (Gateway + ES 8.19)** | True | True | False | HTTP 200 (wordpress, fb=http_error, items=12) |

### Warm Interactive Latency (p50 / p95 ms)

| Scenario | ElasticPress (Direct ES 8.19) | FacetWP (MySQL Index Table) | WPXFacets Core (Local WP Query) | WPXFacets Managed (Gateway + ES 8.19) |
| --- | ---: | ---: | ---: | ---: |
| `S1_shop_initial` | 144.95 / 188.12 ms | 567.35 / 643.08 ms | 425.46 / 453.52 ms | 149.57 / 195.39 ms |
| `S2_single_facet` | 131.05 / 153.85 ms | 657.38 / 705.8 ms | 429.99 / 455.34 ms | 138.49 / 160.37 ms |
| `S3_multi_facet_disjunctive` | 115.28 / 136.53 ms | 551.8 / 629.98 ms | 710.16 / 753.33 ms | 135.21 / 153.24 ms |
| `S4_search_plus_facets` | 145.94 / 165.35 ms | 529.93 / 570.35 ms | 239.31 / 267.68 ms | 131.66 / 152.65 ms |
| `S5_variation_stock` | 127.61 / 138.05 ms | 510.24 / 589.6 ms | 1636.51 / 1692.21 ms | 140.3 / 158.64 ms |
| `S6_sort_paginate` | 117.75 / 132.99 ms | 596.67 / 657.99 ms | 438.13 / 483.4 ms | 126.68 / 139.56 ms |

### Concurrency (S3+S4 Mix p95 / RPS) & Browser Interaction

| Mode | c=1 p95 (RPS) | c=5 p95 (RPS) | c=10 p95 (RPS) | Browser Load p50 | Browser Click p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 162.47ms (7.43) | 334.52ms (19.71) | 627.33ms (21.4) | 256.85ms | 237.62 / 264.61ms |
| **FacetWP (MySQL Index Table)** | 616.49ms (1.79) | 906.34ms (6.92) | 1716.71ms (6.62) | 457.66ms | 621.8 / 661.94ms |
| **WPXFacets Core (Local WP Query)** | 758.64ms (2.04) | 1118.3ms (7.18) | 2601.17ms (6.52) | 566.76ms | 480.6 / 595.62ms |
| **WPXFacets Managed (Gateway + ES 8.19)** | 147.73ms (7.27) | 250.89ms (22.94) | 498.04ms (24.0) | 248.41ms | 180.5 / 212.24ms |

## Profile: `50k`

### Indexing & Storage Footprint

| Mode | Full Index (s) | Products/min | Incremental 100 (s) | Indexed Docs/Rows | Storage |
| --- | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 261.885 | 11455.4 | 1.638 | 50006 | 126.0 MiB |
| **FacetWP (MySQL Index Table)** | 1003.446 | 2989.7 | 3.3 | 433534 | 72.2 MiB |
| **WPXFacets Core (Local WP Query)** | 0 | 0 | 0 | 50000 | 0 B |
| **WPXFacets Managed (Gateway + ES 8.19)** | 395.312 | 7588.9 | 1.671 | 138701 | 135.6 MiB |

### Correctness Gate (before timing)

| Mode | All HTTP 200 | S5 Strict Variation Stock | S5 Parent-Only Match | C5 Outage Fallback |
| --- | --- | --- | --- | --- |
| **ElasticPress (Direct ES 8.19)** | True | False | True | HTTP 200 (wordpress, fb=ep_es_unavailable, items=12) |
| **FacetWP (MySQL Index Table)** | True | True | False | N/A (local) |
| **WPXFacets Core (Local WP Query)** | True | True | False | N/A (local) |
| **WPXFacets Managed (Gateway + ES 8.19)** | True | True | False | HTTP 200 (wordpress, fb=http_error, items=12) |

### Warm Interactive Latency (p50 / p95 ms)

| Scenario | ElasticPress (Direct ES 8.19) | FacetWP (MySQL Index Table) | WPXFacets Core (Local WP Query) | WPXFacets Managed (Gateway + ES 8.19) |
| --- | ---: | ---: | ---: | ---: |
| `S1_shop_initial` | 166.92 / 206.95 ms | 2897.97 / 3102.34 ms | 1768.89 / 1880.3 ms | 171.61 / 212.2 ms |
| `S2_single_facet` | 155.6 / 173.75 ms | 3181.76 / 3409.0 ms | 937.65 / 1042.95 ms | 150.7 / 184.4 ms |
| `S3_multi_facet_disjunctive` | 136.78 / 152.49 ms | 2661.15 / 2842.72 ms | 1604.21 / 1719.43 ms | 155.03 / 178.99 ms |
| `S4_search_plus_facets` | 174.5 / 198.01 ms | 2595.38 / 2678.78 ms | 1025.58 / 1072.32 ms | 151.18 / 176.09 ms |
| `S5_variation_stock` | 152.68 / 170.93 ms | 2473.02 / 2617.96 ms | 8064.34 / 8318.49 ms | 195.71 / 219.46 ms |
| `S6_sort_paginate` | 145.19 / 162.53 ms | 2844.44 / 3020.21 ms | 984.13 / 1088.23 ms | 133.46 / 145.88 ms |

### Concurrency (S3+S4 Mix p95 / RPS) & Browser Interaction

| Mode | c=1 p95 (RPS) | c=5 p95 (RPS) | c=10 p95 (RPS) | Browser Load p50 | Browser Click p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **ElasticPress (Direct ES 8.19)** | 182.22ms (6.37) | 330.07ms (17.51) | 591.99ms (19.37) | 329.8ms | 295.49 / 338.29ms |
| **FacetWP (MySQL Index Table)** | 2694.09ms (0.38) | 3663.67ms (1.45) | 7660.21ms (1.39) | 1899.82ms | 3005.8 / 3447.53ms |
| **WPXFacets Core (Local WP Query)** | 1679.51ms (0.74) | 3182.65ms (2.25) | 4803.75ms (2.69) | 1984.7ms | 1444.8 / 1867.35ms |
| **WPXFacets Managed (Gateway + ES 8.19)** | 149.77ms (6.94) | 253.79ms (22.62) | 526.15ms (22.59) | 288.33ms | 202.9 / 229.74ms |

