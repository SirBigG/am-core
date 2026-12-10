# Category page performance evidence

The branch point was `339d841355f810cf2c282ac04bdf273b5700930b`. GitHub master was independently measured at `124492514ecb32684929a714670546ff54358c3c`, whose additional changes are limited to homepage presentation. Both revisions had the same SQL counts across all 46 real-data routes. The measured application candidate was `e761c3adcf1dd541e53a84041ccda44660eb213c`.

## Findings and changes

| Priority | Observed bottleneck | Change |
| --- | --- | --- |
| High | Apple category facets ran ten SELECT-choice aggregations and read field definitions twice. | Group facets by field and type, compute range endpoints in PostgreSQL, and reuse one set of field definitions. |
| High | Potato's sectioned market ranking was driven by the post table. Its baseline plan visited 3,271 posts and used 43,877 shared buffer hits for an empty result. | Rank by eligible seller offers and hydrate only the ranked publications, rechecking their visibility. Reuse section scope and batch knowledge counts. |
| High | Parent and Guide Hub templates repeated localized publication lookup for visible cards and JSON-LD. | Prepare cards once and use them throughout the response. |
| Medium | SEO loaded the current category and ancestry again. Root landings hydrated the entire taxonomy. | Share request-local category ancestry and translations. Load only the rendered tree levels and the requested root subtree. Resolve indexing through the existing common evaluator. |
| Medium | Localized alphabetic catalogs loaded body fields and article model instances. | Query the title, canonical path and country flag directly from eligible publications. Reduce SEO publication evidence to distinct category/locale pairs. |

## Measurement

A logical copy of the development database contained 149 categories, 3,274 posts, four category translations, six site publication rows, eleven Guide Hub placements, and no category SEO approvals before synthetic datasets were added. It ran on PostgreSQL 15.1 with the existing Core Docker image, Python 3.14.10, Django's locmem cache, and Site 2. Apple, legacy Potato and sectioned Potato use existing data. The large Tomato catalog has 402 published entries; approved growth fixtures populate additional languages.

Each main latency cell contains 25 full Django Client requests per cache state. C/W means application-cold and application-warm. PostgreSQL buffers were warm in both states. SQL and template timings, query fingerprints, Python allocation peaks and cache hits were recorded in separate passes. Loopback HTTP timing measures through response headers. The local report retained under `var/agents-work/reports/2026-12-10-category-performance/` includes the commands, raw sample summaries, fingerprints and PostgreSQL JSON plans.

The three proposed category budgets are met for UK, EN and ES. Warm English Apple catalog SQL time fell from 39.4 to 15.7 ms at the median. Full request p50 fell from 68.7 to 36.3 ms, while its sampled p95 rose from 79.0 to 122.7 ms. The loopback pass likewise measured a lower median (87.9 to 54.9 ms) and a higher p95 (104.3 to 130.9 ms) for that English route. The Spanish Apple catalog and sectioned Potato improved at both percentiles. Homepage, article and search kept their SQL counts. Their elapsed times varied between the two baselines, which also illustrates the sensitivity of the local latency samples. The main sitemap retained its real-data SQL count and returned a 301 from both localized paths.

## Full HTTP request results by locale

| Scenario | Baseline queries C/W | Final queries C/W | Reduction C/W | Baseline p50/p95 ms C · W | Final p50/p95 ms C · W | HTTP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| homepage/uk | 12/9 | 12/9 | 0%/0% | 19.9/24.1 · 16.9/18.8 | 24.8/57.1 · 20.5/37.8 | 200 |
| homepage/en | 17/14 | 17/14 | 0%/0% | 36.2/40.3 · 33.1/38.6 | 51.1/79.4 · 47.7/62.9 | 200 |
| homepage/es | 17/14 | 17/14 | 0%/0% | 36.4/61.7 · 36.4/44.3 | 46.8/85.1 · 41.7/85.2 | 200 |
| category-index/uk | 2/1 | 2/1 | 0%/0% | 10.9/12.4 · 10.5/11.8 | 12.5/14.5 · 11.5/16.2 | 200 |
| category-index/en | 5/4 | 5/4 | 0%/0% | 17.8/32.2 · 15.8/18.6 | 14.3/16.1 · 13.5/18.9 | 200 |
| category-index/es | 5/4 | 5/4 | 0%/0% | 16.1/26.4 · 15.5/18.0 | 14.9/19.2 · 14.8/18.7 | 200 |
| root/uk | 9/7 | 7/5 | 22%/29% | 11.7/14.1 · 11.3/13.3 | 10.3/11.1 · 8.4/9.7 | 200 |
| root/en | 11/10 | 9/8 | 18%/20% | 15.9/19.0 · 15.6/18.7 | 12.4/15.3 · 11.6/14.1 | 200 |
| root/es | 11/10 | 9/8 | 18%/20% | 15.7/19.5 · 16.1/18.9 | 12.1/15.4 · 11.7/12.5 | 200 |
| parent-apple/uk | 15/12 | 13/10 | 13%/17% | 14.2/17.0 · 13.4/17.0 | 17.1/18.2 · 12.5/14.0 | 200 |
| parent-apple/en | 20/19 | 15/14 | 25%/26% | 29.7/34.5 · 29.1/36.4 | 29.2/52.2 · 30.0/39.5 | 200 |
| parent-apple/es | 20/19 | 15/14 | 25%/26% | 28.4/31.5 · 29.6/35.1 | 27.8/37.7 · 28.9/33.7 | 200 |
| parent-potato-legacy/uk | 15/12 | 13/10 | 13%/17% | 14.0/15.6 · 12.6/16.0 | 16.0/17.8 · 15.5/18.1 | 200 |
| parent-potato-legacy/en | 17/16 | 13/12 | 24%/25% | 20.8/27.2 · 19.9/25.0 | 24.0/27.0 · 23.6/26.3 | 200 |
| parent-potato-legacy/es | 17/16 | 13/12 | 24%/25% | 20.4/24.0 · 20.4/23.1 | 23.6/26.9 · 23.3/25.4 | 200 |
| catalog-apple/uk | 29/25 | 15/11 | 48%/56% | 24.4/31.0 · 22.2/30.6 | 19.3/22.5 · 14.7/17.2 | 200 |
| catalog-apple/en | 33/32 | 16/15 | 52%/53% | 68.8/75.8 · 68.7/79.0 | 36.9/43.2 · 36.3/122.7 | 200 |
| catalog-apple/es | 33/32 | 16/15 | 52%/53% | 83.5/158.7 · 69.9/74.5 | 37.2/43.8 · 36.3/39.9 | 200 |
| catalog-small/uk | 17/14 | 14/11 | 18%/21% | 13.8/15.5 · 12.2/13.3 | 14.9/17.0 · 12.3/15.0 | 200 |
| catalog-small/en | 20/19 | 15/14 | 25%/26% | 23.9/26.5 · 24.9/28.8 | 31.5/48.9 · 30.6/34.7 | 200 |
| catalog-small/es | 20/19 | 15/14 | 25%/26% | 22.6/25.4 · 22.8/27.7 | 28.1/37.9 · 28.4/55.1 | 200 |
| catalog-large/uk | 17/13 | 14/10 | 18%/23% | 16.2/18.8 · 13.9/16.4 | 18.2/24.7 · 15.6/18.2 | 200 |
| catalog-large/en | 20/19 | 15/14 | 25%/26% | 23.3/29.4 · 22.9/25.9 | 29.0/32.0 · 28.1/31.2 | 200 |
| catalog-large/es | 20/19 | 15/14 | 25%/26% | 22.7/24.6 · 22.9/23.8 | 27.5/31.1 · 27.4/31.6 | 200 |
| catalog-potato/uk | 17/13 | 14/10 | 18%/23% | 15.3/18.6 · 13.5/15.6 | 16.3/20.3 · 13.5/15.2 | 200 |
| catalog-potato/en | 20/19 | 15/14 | 25%/26% | 22.7/24.9 · 23.0/28.4 | 34.8/42.6 · 35.3/64.7 | 200 |
| catalog-potato/es | 20/19 | 15/14 | 25%/26% | 24.4/27.7 · 22.7/25.7 | 27.7/33.6 · 29.8/34.7 | 200 |
| guide/uk | 16/14 | 14/12 | 12%/14% | 15.3/23.3 · 14.8/17.7 | 18.3/22.3 · 15.4/18.1 | 200 |
| guide/en | 20/19 | 15/14 | 25%/26% | 26.2/28.7 · 25.7/33.0 | 28.3/33.1 · 27.2/29.9 | 200 |
| guide/es | 20/19 | 15/14 | 25%/26% | 25.8/27.7 · 26.5/31.4 | 27.7/34.8 · 26.8/28.8 | 200 |
| sectioned-crop-potato/uk | 54/39 | 44/33 | 19%/15% | 280.3/317.4 · 251.6/296.4 | 88.4/108.9 · 61.5/69.5 | 200 |
| paginated/uk | 15/12 | 13/10 | 13%/17% | 23.6/27.7 · 22.6/27.8 | 22.9/35.6 · 20.1/22.1 | 200 |
| paginated/en | 19/18 | 15/14 | 21%/22% | 26.6/33.7 · 26.4/32.0 | 25.0/28.7 · 26.0/29.2 | 200 |
| paginated/es | 19/18 | 15/14 | 21%/22% | 26.9/30.4 · 27.9/31.6 | 29.2/34.9 · 27.7/33.2 | 200 |
| filtered/uk | 29/25 | 15/11 | 48%/56% | 23.2/30.6 · 21.7/29.8 | 14.8/17.2 · 11.5/13.9 | 200 |
| filtered/en | 32/31 | 16/15 | 50%/52% | 66.5/76.1 · 72.2/78.4 | 31.6/38.0 · 30.8/44.1 | 200 |
| filtered/es | 32/31 | 16/15 | 50%/52% | 69.0/78.0 · 71.1/77.8 | 29.5/33.3 · 30.3/37.3 | 200 |
| article/uk | 19/15 | 19/15 | 0%/0% | 28.8/46.7 · 29.7/43.1 | 21.6/27.1 · 17.2/18.5 | 200 |
| article/en | 23/19 | 23/19 | 0%/0% | 41.1/63.7 · 33.8/39.1 | 33.7/39.2 · 29.0/31.8 | 200 |
| article/es | 23/19 | 23/19 | 0%/0% | 37.2/43.2 · 26.7/31.0 | 33.8/39.6 · 26.7/31.2 | 200 |
| search/uk | 6/5 | 6/5 | 0%/0% | 48.9/74.5 · 53.7/61.7 | 48.6/103.8 · 50.2/56.9 | 200 |
| search/en | 9/8 | 9/8 | 0%/0% | 50.2/55.3 · 44.2/48.6 | 42.7/50.0 · 45.0/59.0 | 200 |
| search/es | 9/8 | 9/8 | 0%/0% | 47.0/54.3 · 46.0/54.5 | 41.4/48.2 · 45.4/63.8 | 200 |
| sitemap/uk | 13/11 | 13/11 | 0%/0% | 117.0/137.8 · 103.1/114.5 | 105.2/131.2 · 114.5/166.1 | 200 |
| sitemap/en | 0/0 | 0/0 | —/— | 0.1/0.6 · 0.1/0.3 | 0.2/0.5 · 0.1/0.4 | 301 |
| sitemap/es | 0/0 | 0/0 | —/— | 0.2/0.7 · 0.2/0.3 | 0.2/0.5 · 0.2/0.5 | 301 |

## Growth cohorts and standard Crop Hub

| Scenario | Queries C/W baseline → final | Warm SQL p50 ms baseline → final | Warm response p50/p95 ms baseline → final | Warm Python peak KiB baseline → final |
| --- | ---: | ---: | ---: | ---: |
| root/10-posts-1-children | 11/10 → 9/8 | 3.53 → 1.82 | 17.2/27.9 → 7.9/9.7 | 1088 → 310 |
| parent/10-posts-1-children | 20/19 → 15/14 | 12.54 → 12.45 | 29.2/37.9 → 27.3/31.7 | 473 → 477 |
| catalog-uk/10-posts-1-children | 18/15 → 15/12 | 5.60 → 4.39 | 15.2/18.6 → 14.3/16.8 | 369 → 367 |
| catalog-en/10-posts-1-children | 21/20 → 15/14 | 11.64 → 10.82 | 29.5/32.9 → 25.9/26.9 | 379 → 369 |
| sitemap/10-posts-1-children | 14/12 → 14/12 | 10.85 → 14.48 | 107.8/150.3 → 114.1/205.2 | 3726 → 3752 |
| root/100-posts-10-children | 11/10 → 9/8 | 3.94 → 2.83 | 17.8/67.6 → 8.7/13.7 | 1232 → 371 |
| parent/100-posts-10-children | 20/19 → 15/14 | 38.20 → 45.02 | 59.7/71.7 → 61.8/77.8 | 510 → 510 |
| catalog-uk/100-posts-10-children | 18/15 → 15/12 | 7.43 → 7.65 | 19.2/21.9 → 19.9/22.1 | 648 → 655 |
| catalog-en/100-posts-10-children | 21/20 → 15/14 | 69.22 → 38.48 | 88.5/95.1 → 57.1/62.6 | 1213 → 651 |
| sitemap/100-posts-10-children | 14/12 → 14/12 | 50.24 → 59.06 | 161.7/205.8 → 163.6/214.2 | 4010 → 4046 |
| root/500-posts-50-children | 11/10 → 9/8 | 5.75 → 2.54 | 25.2/102.7 → 10.5/11.3 | 1858 → 640 |
| parent/500-posts-50-children | 20/19 → 15/14 | 342.05 → 346.49 | 363.9/371.9 → 358.6/434.4 | 657 → 663 |
| catalog-uk/500-posts-50-children | 18/15 → 15/12 | 28.82 → 25.73 | 46.1/61.9 → 40.5/44.0 | 1897 → 1903 |
| catalog-en/500-posts-50-children | 21/20 → 15/14 | 547.97 → 227.29 | 634.4/835.6 → 250.4/256.4 | 5600 → 1926 |
| sitemap/500-posts-50-children | 14/12 → 14/12 | 658.39 → 793.35 | 827.6/902.9 → 892.1/1060.7 | 5336 → 5337 |
| root/1000-posts-100-children | 11/10 → 9/8 | 6.40 → 2.57 | 30.1/111.0 → 12.8/16.0 | 2661 → 993 |
| parent/1000-posts-100-children | 20/19 → 15/14 | 2545.09 → 2629.92 | 2649.9/3227.6 → 2574.9/2839.2 | 844 → 852 |
| catalog-uk/1000-posts-100-children | 18/15 → 15/12 | 70.99 → 109.74 | 86.0/95.5 → 124.7/135.8 | 3480 → 3476 |
| catalog-en/1000-posts-100-children | 21/20 → 15/14 | 1791.06 → 803.56 | 1890.2/1975.8 → 828.5/885.4 | 11097 → 3518 |
| sitemap/1000-posts-100-children | 14/12 → 14/12 | 2294.78 → 2463.33 | 2473.6/2711.8 → 2655.9/2724.2 | 7078 → 6911 |
| sitemap/1-language | 13/11 → 13/11 | 13.29 → 16.36 | 129.0/196.3 → 128.0/184.5 | 4889 → 4868 |
| sitemap/5-languages | 14/12 → 14/12 | 884.09 → 5126.54 | 1150.8/1293.0 → 5362.5/5472.9 | 9151 → 8937 |
| catalog-fr/5-languages | 21/20 → 15/14 | 553.87 → 393.66 | 624.4/661.8 → 427.7/437.5 | 11266 → 3528 |
| standard-crop/uk | 42/27 → 37/25 | 17.06 → 16.73 | 32.4/41.0 → 30.5/35.9 | 448 → 442 |
| sectioned-crop/10-raw-offers | 57/40 → 48/35 | 1280.50 → 32.36 | 1345.5/1381.7 → 65.5/76.6 | 702 → 701 |
| sectioned-crop/100-raw-offers | 57/40 → 48/35 | 1299.14 → 36.66 | 1353.6/1480.1 → 69.4/114.1 | 700 → 703 |
| sectioned-crop/500-raw-offers | 57/40 → 48/35 | 1396.35 → 46.78 | 1399.6/1421.0 → 80.0/89.4 | 703 → 703 |
| sectioned-crop/1000-raw-offers | 57/40 → 48/35 | 1341.84 → 58.30 | 1388.3/1412.8 → 93.0/105.4 | 702 → 703 |

## Query plans, scaling and remaining bottlenecks

The local PostgreSQL plan for the real, empty-market Potato ranking dropped from 225.513 ms and 43,877 shared buffer hits to 0.204 ms and 19 hits. The old plan drove offer checks from the posts table. The new ranking groups only eligible observations after the latest seller observation is chosen. It then loads the top-ranked public cards. The 1,000-row cohort retained 35 warm queries as raw offers increased from 10 to 1,000. Its warm median increased from 65.5 to 93.0 ms across those cohort sizes. The baseline used 40 warm queries at each size and took 1,388.3 ms at the 1,000-row warm median.

The English alphabetic catalog stayed at 14 warm queries from 10 to 1,000 publications. Its 1,000-publication warm median was 828.5 ms, down from 1,890.2 ms. The localized parent also held at 14 warm queries but still took 2,574.9 ms at the 1,000-publication warm median. Its top-four card query used a nested-loop plan with over 3 million shared buffer hits in the large cohort. A viable follow-up is to compare alternate eligibility joins against the existing rules and representative statistics before choosing an index. The sampled plans support an ORM query-shape change for the market ranking and provide insufficient evidence to justify a schema index.

The sitemap stayed at 12 warm queries across the 10–1,000 publication cohorts with growing category and approval counts. With 1,000 posts, the sitemap used 11 warm queries for one configured language and 12 for either three or five. Response sizes and peak allocations rise with the number of serialized URLs.

In the initial five-language run, sitemap warm p50 rose from 1,150.8 to 5,362.5 ms. An identical translated sitemap query contributed about half of the SQL time on each revision, rising from 434 to 2,555 ms in the sampled traces. A follow-up loaded the 1,000-post and four-translation fixture once into a separate disposable database and analyzed it before measuring both revisions. This controls the fixture state and planner statistics, and the timing differences narrowed in the paired run. The stabilized sitemap comparison was 280.1/321.1 → 278.3/315.8 ms warm p50/p95, with 12 warm queries on both revisions. The French catalog was 119.4/165.5 → 63.2/68.9 ms and 20 → 14 warm queries on the same fixture. These paired results qualify the initial wall-clock comparison. The raw traces and both datasets' measurements remain in the local report.

## Cache and database impact

Category objects, display translations, ancestry and localized cards are reused within the request. Site approval, category visibility and publication rules still read authoritative data on each request. The public market keeps its existing cache namespace, expiry, site and language scope and configuration-based key. The branch uses the existing database schema for deployment and rollback.

## Verification

- Full PostgreSQL Core/API run discovered 892 tests. It passed with two optional Firefox cases skipped.
- The standalone API run passed all 172 tests.
- The exact baseline had the reported failure at 16 cold Crop Hub queries. The unchanged assertion passed on the candidate at 12 cold and 2 warm queries, and the cold count stayed 12 after adding offers.
- The Ruff, Black, djLint, Django migration, and diff checks passed. Repository-wide Flake8 reported two baseline findings in `core/catalog/admin.py` and `core/companies/admin.py`.
- Independent review confirmed the ranked-card visibility check at hydration and the preservation of the original advert-test setup. The one-sided numeric facet bounds were separately reviewed and covered by the final suite.
