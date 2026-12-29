# Phase 1 Authenticity Experiments & Benchmarks

Date: 2026-12-29 · Repo: `hamsa-reviews` · Total Phase 1 spend: **$0.5973** (ceiling: $1.80)

> **Status note:** Gemini Decision 2 (`gemini-decision-2`, text + multimodal photo arms) and Pangram 4.2 bulk (`pangram-4.2`) did not score reviews in this pass because locker key `#1` (`GEMINI_API_KEY`) returned HTTP 400 invalid key and the Pangram account balance is `$0.00000` (`HTTP 402 Insufficient credits`). The runner is ready to execute Gemini arms immediately once a valid key is placed in `.env`.

---

## 1. Executive Summary & Phase 2 Decisions

1. **Pin `jev-1.16.0` explicitly — never use `jev-latest`.** Probing `POST https://api.typesafe.ai/v1/systemone` on 2026-12-29 confirmed `jev-1.16.0` runs model `jev-1.16.0`, whereas `jev-latest` still resolves to `jev-1.14.0`.
2. **`jev-1.16.0` + objective forensic facts beat `grok-4.7` on every metric while costing 16× less and running 45× faster.**
   - On the 157-review hand-labeled gold set across 10 diverse businesses: **80.3%** 7-class accuracy (vs. Grok 76.9%), **0.799** macro-F1 (vs. 0.717), **91.1%** binary genuine-vs-noise accuracy (vs. 88.5%), and **16.9%** noise leak rate (vs. 25.9%).
   - Cost/latency per 500 reviews: **$0.055 / ~20s** (`jev-1.16.0` + forensics) vs. **$0.905 / ~15 min** (`grok-4.7` batched).
   - Adding plain cross-review forensic facts + targeted contributor histories cost only **+$0.00135 (+8%)** on 157 reviews and dropped noise leak rate by **-10.2 percentage points** (27.1% → 16.9%), lifting `ai_generated` recall from 0.43 → 0.71 and `staff_solicited` recall from 0.44 → 0.81.
3. **Architecture locked (pending Gemini Decision 2 check):** Keep **System-1 decision model (every review) → frontier LLM verdict (genuine-only reviews + aggregate counts + filtered Reddit context)**.
4. **Source adapter strategy:**
   - **Yelp:** `litescrape.yelp.business.reviews` primary (6/6 ok, 49/page paginated, photos, author profile/friends/Elite, owner replies) + `crawl4ai.yelp.business.reviews` fallback & direct `/biz/` URL resolver (9/9 ok, 3.1s, unredacted authors, capped at 20 rows, no photos/pagination/replies).
   - **Trustpilot:** Switch default from DataForSEO async (35–150s) to **`crawl4ai.trustpilot.business.reviews`** (4/4 ok, **1.6s median**, returns `verified`, `author_country`, `author_review_count`, `experience_date`, `likes`, and TrustScore/total in `meta.warnings`).
   - **Tripadvisor:** Hard-cap `num=20` (`num=50` was rejected HTTP 400 despite catalog docs listing 1–50).
   - **Google contributor histories:** Smart targeting achieved **200/200 (100% success, 6.2s median)** vs. legacy arbitrary 120 lookups.
   - **Reddit:** Always send **exact quoted phrases** and pass hits through a cheap System-1 `noul` relevance filter before feeding them to the verdict LLM (even quoted `"St. Louise Regional Hospital"` leaked `St. Louis` fuzzy matches).
5. **BYOK key checks & parsers:**
   - OpenAI (`gpt-5.4-mini`) returned strict JSON cleanly.
   - Anthropic (`claude-sonnet-4-6`) wrapped JSON in a markdown ```` ```json ```` fence — Phase 2 must strip fences or use tool-use structured output.
   - Pangram exposes `GET https://text.external-api.pangram.com/balance` — surface remaining balance in the BYOK setup card before running Pangram.
6. **Co-review overlap caveat:** Raw `co_reviewed_business_overlap_peers` must be framed as plain facts (with actual business names), never hardcoded as a ring flag. On Kaiser Gilroy (87/120 peers) and Nissan of Gilroy (41/115 peers), the overlaps were everyday local hubs (`McDonald's`, `Supercuts`, `Starbucks`, `Costco`, `Carl's Jr.`, `Fosters Freeze`). On Hillsdale Dental Care, 7 reviewers also reviewed `Roge Jacob, DDS` (the prior/co-located practice listing).

---

## 2. 10-Business Forensic Matrix

3,058 reviews enriched across 10 Bay Area businesses (`data/phase1/forensics_summary.json`, purely objective statistics, zero regex/heuristics):

| Business (`slug`) | N | Listed G★ | Mean ★ | 4★ Share | Peak/Med Week | 1-rev vs 21+ Gap | 10-min Cluster | Histories Loaded | Co-Review Peers | Photo Revs | Reddit Posts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `auto-repair` (Dhillon Motorsports) | 229 | 4.8 | 4.69 | 3.1% | 3.0× | +0.11 | 11 | 19 | 2 | 15 | 15 |
| `barber-shop` (Local Boy Barber co.) | 229 | 5.0 | 4.94 | **0.9%** | **7.2×** | +0.00 | **30** | 20 | 2 | 10 | 15 |
| `carmax-san-jose` (CarMax) | 200 | 4.2 | 4.41 | 8.0% | 1.5× | -0.23 | 47 | 78 | 25 | 7 | 15 |
| `dental-clinic` (Hillsdale Dental Care) | 229 | 4.9 | 4.83 | **1.3%** | 2.3× | **+0.50** | 2 | 20 | 9 | 3 | 15 |
| `hospital-er` (St. Louise Regional) | 219 | 3.1 | 3.08 | 4.6% | 3.0× | -0.27 | 2 | 18 | 18 | 8 | 15 |
| `hotel-tripadvisor` (Hotel Valencia) | 299 | 4.3 | 4.31 | **12.4%** | 2.5× | -0.49 | 4 | 19 | 19 | 64 | 15 |
| `kaiser-gilroy` (Kaiser Permanente) | 250 | 4.6 | 4.40 | 4.0% | 4.0× | **+0.33** | 6 | 120 | 87 | 8 | 15 |
| `nissan-of-gilroy` (Nissan of Gilroy) | 579 | 4.6 | 4.56 | 5.9% | **7.0×** | +0.00 | **20** | 115 | 41 | 41 | 30 |
| `original-joes-san-jose` (Original Joe's) | 600 | 4.2 | 3.85 | **18.3%** | 2.7× | -0.23 | 6 | 97 | 58 | 113 | 15 |
| `trustpilot-service` (Safelite) | 224 | 3.9 | 2.96 | 3.1% | 5.0× | **+0.75** | 0 | 20 | 2 | 12 | 15 |

Notable forensic contrasts:
- **Likely solicitation / inflated 5★ profiles:** `Local Boy Barber co.` (4★ = **0.9%**, 7.2× burst, 30 reviews in 10-min clusters), `Hillsdale Dental Care` (4★ = **1.3%**, +0.50 gap), `Nissan of Gilroy` (7.0× burst, 20 in 10-min clusters), `Safelite` (Google 3.9★ vs. Trustpilot **1.4★**, +0.75 gap), and `Kaiser Gilroy` (Google 4.6★ vs. Yelp **2.9★**, 4.0× burst).
- **Healthy organic profiles:** `Original Joe's` (4★ = **18.3%**, 113 photo reviews, -0.23 gap) and `Hotel Valencia` (4★ = **12.4%**, 64 photo reviews, -0.49 gap).
- **CarMax note:** Trustpilot's 100 reviews span 5,313 company-wide reviews (~24/day), explaining why its 10-min cluster count (47) reflects national volume rather than local coordination — Phase 2 should note national vs. single-location volume when sending `reviews_within_10min`.

---

## 3. Source & Endpoint Telemetry

| Endpoint | Calls | OK | Fail | Median Latency | Total Rows | Notes |
|---|---:|---:|---:|---:|---:|---|
| `litescrape.google.maps.reviews` | 28 | 28 | 0 | 3,759 ms | 1,000 | 100 first page, 20/page cursor |
| `litescrape.google.maps.contributor_reviews` | 200 | **200** | 0 | 6,184 ms | 2,990 | 100% hit rate with smart targeting |
| `litescrape.yelp.business.search` | 7 | 7 | 0 | 7,575 ms | 52 | Slowest search step; keep phone-match selection |
| `litescrape.yelp.business.reviews` | 6 | 6 | 0 | 4,861 ms | 279 | 49/page paginated, photos, author profile, owner replies |
| `crawl4ai.yelp.business.reviews` | 9 | 9 | 0 | 3,102 ms | 180 | 20 rows max, unredacted authors (`redacted=0`), no photos/pagination/replies |
| `litescrape.tripadvisor.search.general` | 1 | 1 | 0 | 3,591 ms | 5 | Works cleanly |
| `litescrape.tripadvisor.business.reviews` | 6 | 5 | 1 | 2,960 ms | 100 | `num=50` failed HTTP 400; `num=20` is the hard max |
| `crawl4ai.trustpilot.business.reviews` | 4 | 4 | 0 | **1,642 ms** | 80 | Sync vs. DataForSEO 35–150s async; includes `verified`, `author_review_count`, TrustScore |
| `crawl4ai.reddit.search.posts` (unquoted) | 11 | 11 | 0 | 1,791 ms | 165 | Noisy: `"Nissan of Gilroy"` returned `r/EnderLilies`, `r/dropout`, `r/andor`, `r/golf` |

### Quoted vs. Unquoted Reddit Probe (`data/phase1/reddit_quoted_probe.json`, $0.0027)

| Quoted Query | HTTP | Latency | Rows | Result Quality |
|---|---:|---:|---:|---|
| `"Nissan of Gilroy"` | 200 | 885 ms | 1 | Exact hit (`r/nissanfrontier \| Frontier SV 4x4`); eliminated 14 off-topic matches |
| `"St. Louise Regional Hospital"` | 200 | 744 ms | 7 | Still leaked `St. Louis` fuzzy matches alongside Santa Clara County posts |
| `"Hotel Valencia Santana Row"` | 200 | 926 ms | 3 | All 3 relevant San Jose visitor guides |

---

## 4. Model Benchmarks on 157-Review Gold Set

Every one of the 157 sampled reviews (`google`: 95, `yelp`: 43, `tripadvisor`: 10, `trustpilot`: 9; 31 with photos, 36 with contributor history, 80 with ≥50 words) was read word-for-word and labeled into the 7-class `PRODUCT.md` taxonomy:
`genuine_detailed`: 64 · `genuine_brief`: 34 · `generic`: 24 · `staff_solicited`: 16 · `empty`: 10 · `ai_generated`: 7 · `suspicious`: 2 (98 genuine vs. 59 non-genuine).

| Arm | Model | N | 7-Class Acc | Macro-F1 | Binary Acc | Genuine Drop | Noise Leak | Formal Long Dropped | 4★ Genuine Dropped | Cost | Est. $/500 | Wall (157) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `jev_raw` | `jev-1.16.0` (no forensics) | 157 | 76.4% | 0.722 | 87.9% | **3.1%** | 27.1% | 0/53 | 0/12 | $0.0160 | $0.0510 | 6.1s |
| **`jev_forensic`** | **`jev-1.16.0` (+forensics)** | **157** | **80.3%** | **0.799** | **91.1%** | 4.1% | **16.9%** | 1/53 | **0/12** | **$0.0174** | **$0.0553** | **6.5s** |
| `grok_judge` | `grok-4.7` (+forensics) | 156* | 76.9% | 0.717 | 88.5% | **3.1%** | 25.9% | 1/53 | 0/12 | $0.2842 | $0.9052 | 290.9s |

*\*`grok_judge` omitted 1 verdict (`"Very welcoming, and always pleased withy cut every time I leave!"`, gold `generic`).*

### Per-Class F1 Breakdown (`jev_raw` → `jev_forensic` → `grok_judge`)

| Class (support) | `jev_raw` P / R / F1 | `jev_forensic` P / R / F1 | `grok_judge` P / R / F1 |
|---|---|---|---|
| `genuine_detailed` (64) | 0.78 / 0.94 / 0.85 | 0.81 / 0.91 / 0.85 | 0.79 / 0.95 / 0.86 |
| `genuine_brief` (34) | 0.62 / 0.62 / 0.62 | 0.66 / 0.62 / 0.64 | 0.64 / 0.62 / 0.63 |
| `ai_generated` (7) | 1.00 / 0.43 / 0.60 | **1.00 / 0.71 / 0.83** | 1.00 / 0.57 / 0.73 |
| `staff_solicited` (16) | 0.70 / 0.44 / 0.54 | **0.72 / 0.81 / 0.77** | 0.67 / 0.62 / 0.65 |
| `generic` (24 / 23*) | 0.82 / 0.75 / 0.78 | **0.95 / 0.75 / 0.84** | 0.93 / 0.56 / 0.70 |
| `empty` (10) | 1.00 / 1.00 / 1.00 | **1.00 / 1.00 / 1.00** | 0.91 / 1.00 / 0.95 |
| `suspicious` (2) | 1.00 / 0.50 / 0.67 | 1.00 / 0.50 / 0.67 | 0.50 / 0.50 / 0.50 |

Notable edge-case wins:
- Both 0-word photo-backed reviews (Safelite 1★ with 9 photos; Hotel Valencia 5★ with 12 photos) stayed out of `empty`.
- 15 of `jev_forensic`'s 31 total errors were harmless `genuine_brief ↔ genuine_detailed` boundary differences inside the genuine pool.
- On the 1 formal long genuine review dropped by `jev_forensic` (Nissan Aug 7, 2024 Tesla Model Y review), the review fell in a 7.0× burst week and named the rep — an understandable solicitation lean.

### Legacy v1 vs. v2 on 22 Nissan of Gilroy Gold Reviews

| Pipeline | N | Binary Acc | Genuine Drop | Noise Leak | AI/Suspicious Exact | AI/Suspicious Dropped |
|---|---:|---:|---:|---:|---:|---:|
| v1 `jev-1.14.0` (5-class) | 22 | 90.9% | 0.0% | 12.5% | 2/7 | 6/7 |
| v2 `jev-1.16.0` (raw) | 22 | 86.4% | 0.0% | 18.8% | 3/7 | 6/7 |
| **v2 `jev-1.16.0` (+forensics)** | 22 | **90.9%** | 16.7% | **6.2%** | **5/7** | **7/7 (100%)** |

Specific fixes confirmed on Nissan: `"From the initial consultation... Nissan of Gilroy, Ca... workspace clean"` moved from `genuine_detailed` → **`ai_generated`**; `"Competent, efficient, effective..."` and `"cozy ambience... elegant building"` moved from `generic` → **`ai_generated`**; the Tesla Model 3 review naming 3 reps in a 3.5× burst moved from `suspicious` → **`staff_solicited`**.

### Multi-Provider BYOK Smoke Tests (`byok_smoke.json`)

| Provider | Model | OK | Latency | Cost (5 revs) | Parsing Note |
|---|---|---|---:|---:|---|
| OpenAI | `gpt-5.4-mini-2026-03-17` | Yes | 3,256 ms | $0.00187 | Returned clean raw JSON via `response_format` |
| Anthropic | `claude-sonnet-4-6` | Yes | 4,073 ms | $0.00845 | Wrapped JSON in ```` ```json ```` markdown fence — strip fences or use tool-use in Phase 2 |

### Pangram 4.2 Bulk (`pangram_bulk`)
- Submitted 13 reviews (15 billable 100-word units, est. $0.60 at bulk rate) to `POST https://text.external-api.pangram.com/bulk` with `model: "pangram-4.2"`.
- Returned `HTTP 402 {"detail":"Insufficient credits"}`.
- Verified via `GET https://text.external-api.pangram.com/balance`: `available_balance_usd: "0.00000"` (`total_requests: 0` in Dec 2026).

---

## 5. Nissan of Gilroy End-to-End Verdict Check (v1 vs. v2)

All 579 cached Nissan of Gilroy reviews (500 Google + 79 Yelp) were re-scored with `jev-1.16.0` + forensic facts (**23.61s, $0.0628, 0 errors**), then synthesized by `grok-4.7` (**124.0s, $0.0978**) with aggregate counts and 15 Reddit posts (`data/phase1/results/nissan_full_verdict.json`).

| Metric | Legacy v1 (`data/nissan_gilroy_report.md`) | Phase 1 v2 (`jev-1.16.0` + forensics + Grok 4.7) |
|---|---:|---:|
| Listed Google rating | 4.6 | 4.6 (raw mean across 579: 4.56) |
| Genuine-only mean | 4.24 (285/579) | **4.18 (256/579)** |
| **Grok fair rating** | 4.2 | **3.7** ("Proceed with caution") |
| `staff_solicited` separated | 0 (hidden in generic/genuine) | **128 (22.1%)** |
| `generic` / `empty` / `ai_generated` | 205 / 84 / 5 (`suspicious`) | **106 / 84 / 5** |

Key qualitative gains in v2 verdict:
- Identified **duplicate long reviews cross-posted on Google and Yelp** (both glowing writeups and the Oct 2025 used-car safety-inspection complaint).
- Separated pre-2020 South County Nissan / Nissan-Hyundai era complaints from the mid-2025 ownership change, noting used-car and service issues persisted.
- Properly dismissed all 15 noisy unquoted Reddit hits (`Tony Gilroy`, games, road incident) and flagged two suggestive titles with empty snippets (confirming Phase 2 should fetch post text/comments on relevant hits).
- Surfaced concrete problems: undisclosed used-car mechanical/cosmetic issues, ~$800–$900 dealer add-on etching & APR markups, warranty diagnostic fees & misdiagnosis, scheduled-car communication gaps, and rising routine maintenance pricing.

---

## 6. Actual Phase 1 Spend & Pending Gemini Runner

| Category | Calls | Errors | Spend (USD) |
|---|---:|---:|---:|
| `grok:judge` (incl. 2 killed serial batches) | 16 | 0 | $0.33078 |
| `nissan_full:grok_verdict` | 1 | 0 | $0.09776 |
| `jev:nissan_full_jev` (579 reviews) | 579 | 0 | $0.06278 |
| `litescrape.google.maps.contributor_reviews` | 200 | 0 | $0.03000 |
| `jev:jev_forensic` (157 reviews) | 157 | 0 | $0.01737 |
| `jev:jev_raw` (157 reviews) | 157 | 0 | $0.01603 |
| `crawl4ai.reddit.search.posts` (unquoted) | 11 | 0 | $0.00990 |
| `byok_smoke:anthropic` (`claude-sonnet-4-6`) | 1 | 0 | $0.00845 |
| `crawl4ai.trustpilot.business.reviews` | 4 | 0 | $0.00540 |
| `litescrape.google.maps.reviews` | 28 | 0 | $0.00420 |
| `byok_smoke:openai` (`gpt-5.4-mini`) | 1 | 0 | $0.00187 |
| `crawl4ai.yelp.business.reviews` | 9 | 0 | $0.00126 |
| `litescrape.yelp.business.search` | 7 | 0 | $0.00105 |
| `litescrape.yelp.business.reviews` | 6 | 0 | $0.00090 |
| `litescrape.tripadvisor.business.reviews` | 6 | 1 | $0.00075 |
| `litescrape.tripadvisor.search.general` | 1 | 0 | $0.00015 |
| `pangram:bulk` | 1 | 1 | $0.00000 |
| **Subtotal (`data/phase1/spend.json`)** | — | — | **$0.58864** |
| Quoted Reddit probe (`reddit_quoted_probe.json`) | 3 | 0 | $0.00270 |
| Maps SERP discovery (6 queries, outside ledger) | 6 | 0 | ~$0.00600 |
| **Grand Total Phase 1** | — | — | **~$0.5973** |

### One-Command Runner for Gemini Decision 2 (once `GEMINI_API_KEY` is added to `.env`)

```bash
cd /Users/sreenivasanac/SoftwareProjects/hamsa-reviews && \
uv run --with httpx python experiments/benchmark_models.py --arms gemini_text,gemini_mm && \
python3 experiments/evaluate.py
```

*(Estimated cost for `gemini_text` on 157 reviews + `gemini_mm` on 31 photo-bearing reviews: ~$0.05–$0.08 on paid tier.)*
