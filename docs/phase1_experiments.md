# Phase 1 Authenticity Experiments & Benchmarks

Date: 2026-12-29 · Repo: `hamsa-reviews` · Total Phase 1 spend: **~$0.6067 actual charged** (**~$0.6740 paid-equivalent**, ceiling: $1.80) + **146 Pangram Individual dashboard credits** ($0 API charge)

> **Status note:** `gemini_text` (157/157, 0 errors) and `gemini_mm` (31/31, 0 errors; 22 live images / 36 photos sent) completed cleanly using the newly filed `GEMINI_API_KEY` (`AQ.A…`, **Free Tier**, 50,000 input tokens/min, paced at 46,000 TPM). Actual Google billing was `$0.00`; paid-equivalent cost (`$0.10/1M` input tokens) is shown below for Phase 2 pricing. `pangram-sdk` (`1.2.0`) was verified and wired into `experiments/benchmark_models.py`, confirming the API-vs-dashboard wallet split (`GET /balance` showed `available_balance_usd: "0.00000"` and `POST /bulk` returned HTTP 402 `Insufficient credits`). All 88 queued long reviews were then checked on Pangram 4.2 through the web dashboard (`data/phase1/results/pangram_web.json`, 146/3,000 credits used) and evaluated paired with `jev-1.16.0` (`data/phase1/results/jev_plus_pangram.json`, 80/80 gold reviews `≥50w`, 0 errors).

---

## 1. Executive Summary & Phase 2 Decisions

1. **Pin `jev-1.16.0` explicitly — never use `jev-latest`.** Probing `POST https://api.typesafe.ai/v1/systemone` on 2026-12-29 confirmed `jev-1.16.0` runs model `jev-1.16.0`, whereas `jev-latest` still resolves to `jev-1.14.0`.
2. **Both System-1 models beat `grok-4.7` on accuracy, speed, and cost — with a clear Jev vs. Gemini trade-off:**
   - **`gemini-decision-2` (text + forensics):** Highest binary genuine-vs-noise accuracy (**93.6%**) and lowest noise leak (**6.8%**, **0/16** leaked on Nissan of Gilroy), **17/17** genuine photo 5★ reviews kept, `$0.127`/500 paid-equivalent (317 ms median single-req latency; Free Tier works at 50k TPM ≈ 8.5 min/157 reviews).
   - **`jev-1.16.0` (text + forensics):** Highest 7-class macro-F1 (**0.799** vs. Gemini 0.719, Grok 0.717), **91.1%** binary accuracy, **16.9%** noise leak, **2.3× cheaper** (**$0.055/500**) and fastest (~20s/500, no Free-Tier TPM throttle), **17/17** genuine photo 5★ reviews kept.
   - **Why `gemini_mm` (raw image pixels) stays opt-in:** Passing `photos_attached` metadata in text mode already kept **100% (17/17)** of genuine photo 5★ reviews; sending pixels (`resolution: "low"`, 256 tokens/image) dipped binary accuracy on the 22 live-image reviews (**86.4%** vs. **95.5%** text-only) because authentic-looking photos pulled 1 `staff_solicited` review into genuine and lowered one brief dental review (`pmv=0.268`).
   - **Cost vs. `grok-4.7`:** Grok judged at 88.5% binary accuracy / 25.9% noise leak for **$0.905/500** and ~15 min.
3. **Architecture locked:** Keep **System-1 decision model (every review, `gemini-decision-2` text or `jev-1.16.0`) → frontier LLM verdict (genuine-only reviews + aggregate counts + filtered Reddit context)**. Leave multimodal photo pixels and Pangram 4.2 as opt-in toggles (or drop Pangram if visitors rarely want to pay $0.04/100w bulk).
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

| Arm | Model | N | 7-Class Acc | Macro-F1 | Binary Acc | Genuine Drop | Noise Leak | Formal Long Dropped | 4★ Genuine Dropped | Cost | Est. $/500 | Wall |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `jev_raw` | `jev-1.16.0` (no forensics) | 157 | 76.4% | 0.722 | 87.9% | **3.1%** | 27.1% | 0/53 | 0/12 | $0.0160 | $0.0510 | 6.1s |
| `jev_forensic` | `jev-1.16.0` (+forensics) | 157 | **80.3%** | **0.799** | 91.1% | 4.1% | 16.9% | 1/53 | **0/12** | **$0.0174** | **$0.0553** | **6.5s** |
| **`gemini_text`** | **`gemini-decision-2` (+forensics)** | **157** | **80.3%** | 0.719 | **93.6%** | 6.1% | **6.8%** | 2/53 | **0/12** | $0.0398† | $0.1267† | 508.2s‡ |
| `gemini_mm` | `gemini-decision-2` (+photos, low-res) | 31 | 74.2% | 0.452 | 90.3% | 4.2% | 28.6% | 0/16 | 0/2 | $0.0092† | $0.1477† | 128.8s‡ |
| `grok_judge` | `grok-4.7` (+forensics) | 156* | 76.9% | 0.717 | 88.5% | **3.1%** | 25.9% | 1/53 | 0/12 | $0.2842 | $0.9052 | 290.9s |

*\*`grok_judge` omitted 1 verdict (`"Very welcoming, and always pleased withy cut every time I leave!"`, gold `generic`).*
*†Paid-equivalent cost at `$0.10/1M` input tokens; this benchmark key ran on Google Free Tier (`$0.00` billed).*
*‡Wall time reflects Free Tier 50,000 input TPM pacing (`46,000 TPM` rolling pacer). Single-request `gemini_text` latency was **317 ms median** (p95 59.9s during retry/load tail, vs. `jev_forensic` 258 ms median / 649 ms p95).*

### Per-Class F1 Breakdown (`jev_raw` → `jev_forensic` → `gemini_text` → `grok_judge`)

| Class (support) | `jev_raw` P / R / F1 | `jev_forensic` P / R / F1 | `gemini_text` P / R / F1 | `grok_judge` P / R / F1 |
|---|---|---|---|---|
| `genuine_detailed` (64) | 0.78 / 0.94 / 0.85 | 0.81 / 0.91 / 0.85 | **0.90 / 0.86 / 0.88** | 0.79 / 0.95 / 0.86 |
| `genuine_brief` (34) | 0.62 / 0.62 / 0.62 | 0.66 / 0.62 / 0.64 | **0.74 / 0.77 / 0.75** | 0.64 / 0.62 / 0.63 |
| `ai_generated` (7) | 1.00 / 0.43 / 0.60 | **1.00 / 0.71 / 0.83** | 1.00 / 0.14 / 0.25 | 1.00 / 0.57 / 0.73 |
| `staff_solicited` (16) | 0.70 / 0.44 / 0.54 | **0.72 / 0.81 / 0.77** | 0.52 / 0.94 / 0.67 | 0.67 / 0.62 / 0.65 |
| `generic` (24 / 23*) | 0.82 / 0.75 / 0.78 | **0.95 / 0.75 / 0.84** | 0.90 / 0.75 / 0.82 | 0.93 / 0.56 / 0.70 |
| `empty` (10) | 1.00 / 1.00 / 1.00 | **1.00 / 1.00 / 1.00** | **1.00 / 1.00 / 1.00** | 0.91 / 1.00 / 0.95 |
| `suspicious` (2) | 1.00 / 0.50 / 0.67 | 1.00 / 0.50 / 0.67 | 1.00 / 0.50 / 0.67 | 0.50 / 0.50 / 0.50 |

Notable edge-case wins:
- Both 0-word photo-backed reviews (Safelite 1★ with 9 photos; Hotel Valencia 5★ with 12 photos) stayed out of `empty`.
- 15 of `jev_forensic`'s 31 total errors were harmless `genuine_brief ↔ genuine_detailed` boundary differences inside the genuine pool.
- `gemini_text` routed most `ai_generated` reviews into `staff_solicited` (3) or `generic` (2) — lowering its `ai_generated` exact F1 (0.25), yet still dropping **100% (7/7)** of Nissan AI/suspicious reviews out of the genuine pool and cutting overall noise leak from **16.9% → 6.8%**.
- On the 1 formal long genuine review dropped by `jev_forensic` (Nissan Aug 7, 2024 Tesla Model Y review), the review fell in a 7.0× burst week and named the rep — an understandable solicitation lean.

### Multimodal Photo Inspection (`gemini_text` vs. `gemini_mm` vs. `jev_forensic`, 31 Photo Reviews)

Passing `"resolution": "low"` to `/v1beta/decisions` used **256 image tokens/photo** vs. **1,089** at default resolution (4.25× cheaper). Out of 31 photo-bearing gold items, **22** had live downloadable photos (**36 total images sent**); 8 older Nov-17 cached Google URLs returned HTTP 403 and 1 Tripadvisor URL returned HTTP 400.

| Subset | Arm | N | 7-Class Acc | Binary Acc | Genuine Drop | Noise Leak | 5★ Kept (Genuine) |
|---|---|---:|---:|---:|---:|---:|---:|
| All photo items | `jev_forensic` | 31 | 77.4% | 93.5% | **0.0%** | 28.6% | 19/24 (**17/17**) |
| All photo items | **`gemini_text`** | **31** | **80.6%** | **96.8%** | **0.0%** | **14.3%** | 18/24 (**17/17**) |
| All photo items | `gemini_mm` | 31 | 74.2% | 90.3% | 4.2% | 28.6% | 18/24 (16/17) |
| Live images sent | `jev_forensic` | 22 | 72.7% | **95.5%** | **0.0%** | **33.3%** | 16/18 (**15/15**) |
| Live images sent | **`gemini_text`** | **22** | **77.3%** | **95.5%** | **0.0%** | **33.3%** | 16/18 (**15/15**) |
| Live images sent | `gemini_mm` | 22 | 68.2% | 86.4% | 5.3% | 66.7% | 16/18 (14/15) |

- **`photo_matches_visit` mean (22 live images):** `genuine_detailed` (n=14) **0.954** (0.699–0.987) · `genuine_brief` (n=5) **0.832** (0.268–0.982) · `staff_solicited` (n=3) **0.871** (0.663–0.977).
- **Exact 3 changes (`gemini_text` → `gemini_mm`):** `dental-clinic` 5★ (`genuine_brief`) flipped `genuine_detailed → staff_solicited` (`pmv=0.268`), `hotel-tripadvisor` 5★ (`staff_solicited`) leaked `staff_solicited → genuine_detailed` (`pmv=0.972`), and `original-joes-san-jose` 5★ (`genuine_brief`) moved `genuine_brief → genuine_detailed` (`pmv=0.955`).
- **Key takeaways:** (1) Text + `photos_attached` count metadata already keeps **100% (17/17)** of genuine photo-backed 5★ reviews without paying extra image tokens or getting fooled by attractive staff-solicited photos. (2) **Google `lh3.googleusercontent.com/grass-cs/` photo URLs expire** (12/12 freshly fetched = HTTP 200; 8/8 from Nov-17 cached audits = HTTP 403), whereas Yelp CDN URLs persisted (10/10 HTTP 200) — Phase 2 must proxy or cache thumbnails on fetch if displaying photos in cached audits.

### Legacy v1 vs. v2 on 22 Nissan of Gilroy Gold Reviews

| Pipeline | N | Binary Acc | Genuine Drop | Noise Leak | AI/Suspicious Exact | AI/Suspicious Dropped |
|---|---:|---:|---:|---:|---:|---:|
| v1 `jev-1.14.0` (5-class) | 22 | 90.9% | 0.0% | 12.5% | 2/7 | 6/7 |
| v2 `jev-1.16.0` (raw) | 22 | 86.4% | 0.0% | 18.8% | 3/7 | 6/7 |
| v2 `jev-1.16.0` (+forensics) | 22 | 90.9% | 16.7% | 6.2% | **5/7** | **7/7 (100%)** |
| **v2 `gemini-decision-2` (text + forensics)** | **22** | **95.5%** | 16.7% | **0.0% (0/16)** | 1/7 | **7/7 (100%)** |

Specific fixes confirmed on Nissan: `"From the initial consultation... Nissan of Gilroy, Ca... workspace clean"` moved from `genuine_detailed` → **`ai_generated`**; `"Competent, efficient, effective..."` and `"cozy ambience... elegant building"` moved from `generic` → **`ai_generated`**; the Tesla Model 3 review naming 3 reps in a 3.5× burst moved from `suspicious` → **`staff_solicited`**.

### Multi-Provider BYOK Smoke Tests (`byok_smoke.json`)

| Provider | Model | OK | Latency | Cost (5 revs) | Parsing Note |
|---|---|---|---:|---:|---|
| OpenAI | `gpt-5.4-mini-2026-03-17` | Yes | 3,256 ms | $0.00187 | Returned clean raw JSON via `response_format` |
| Anthropic | `claude-sonnet-4-6` | Yes | 4,073 ms | $0.00845 | Wrapped JSON in ```` ```json ```` markdown fence — strip fences or use tool-use in Phase 2 |

### Pangram 4.2 API Wallet Split & Dashboard Benchmark (`pangram_web` + `jev_plus_pangram`)
- **API wallet split:** Integrated `pangram-sdk` (`1.2.0`) using `list_models()`, `submit_bulk()`, `wait_for_bulk()`, and `get_bulk_results()`; live `list_models()` returned `["default", "pangram-4", "pangram-4.1", "pangram-4.2"]`. Both the 15-unit batch and a 1-item diagnostic probe returned `HTTP 402 {"detail":"Insufficient credits"}`. `client.get_balance()` confirmed `purchased_balance_usd: "0.00000"`, `subscription_included_balance_usd: "0.00000"`, `available_balance_usd: "0.00000"` (`total_requests: 0` in Dec 2026) — web dashboard credits cannot be spent through the API.
- **Web dashboard run (`data/phase1/results/pangram_web.json`, Pangram Individual):** Multi-file upload checked **88/88** queued reviews, moving credits from `3,000 → 2,854` (**146 credits used**, ~95% remaining):
  - **Tier 1 (25 checked):** 8 AI, 1 Mixed, 16 Human (39 credits)
  - **Tier 2 (55 checked):** 0 AI, 1 Mixed, 54 Human (94 credits)
  - **Tier 3 (8 extra Nissan non-gold):** 4 AI (`#81`, `#83`, `#88` at 100%; `#85` at 83%), 2 Mixed (`#82` 1★ complaint 71% AI / 29% AI-assisted; `#84` 41% AI / 59% human), 2 Human (`#86`, `#87`) (13 credits)
- **80 gold reviews (`≥50` words) by gold label:**
  - `ai_generated`: **3/5** flagged (missed `#3` Nissan and `#4` CarMax; Gemini also did not call either AI, and Jev put `#4` at `0.28`).
  - `staff_solicited`: **2/5** flagged (`#8` Nissan, `#9` barber shop).
  - `suspicious`: **0/2** · `generic`: **0/2** · `genuine_brief`: **0/8**.
  - `genuine_detailed`: **5/58** flagged (**5/66 = 7.6%** of genuine reviews flagged): `#22` hotel 5★ (487w, 100% AI), `#23` Original Joe's 1★ (247w, 100% AI), `#24` CarMax 5★ (302w, 77% AI / 23% AI-assisted), `#31` Safelite Trustpilot 1★ (332w, 50% AI / 50% AI-assisted), and `#20` barber shop 4★ (62w, `"Possibly AI"`, Jev `ai_written=0.14` — likeliest true false positive).
- **Operational takeaways:** **68/88 (77.3%)** local business reviews triggered Pangram's `"too short to classify with certainty"` caveat (`"Possibly AI"`: 9, `"Possibly human"`: 59). Fractions measure classified text share, not confidence. Four of the five flagged genuine reviews (plus Tier 3 Nissan 1★ `#82`) describe concrete first-hand visits or complaints polished with AI — **never auto-drop a review on a Pangram AI flag alone**, and always pass Pangram's short-text caveat alongside fractions when enabled.

#### Paired `jev_forensic` vs. `jev_plus_pangram` (80 Gold Reviews `≥50w`)

`data/phase1/results/jev_plus_pangram.json` (`jev-1.16.0`, **3.58s wall**, `222,367` input tokens, **$0.00934**, 0 errors):

| Arm | N | 7-Class Acc | Macro-F1 | Binary Acc | Genuine Drop | Noise Leak |
|---|---:|---:|---:|---:|---:|---:|
| `jev_forensic` (80 long) | 80 | 85.0% | 0.681 | 92.5% | 3/66 (4.5%) | 3/14 (21.4%) |
| **`jev_plus_pangram` (80 long)** | **80** | **86.3%** | **0.690** | **92.5%** | 3/66 (4.5%) | 3/14 (21.4%) |

Only **1/80** verdict shifted (`yelp:nMPuMKuYdbiJDISlIe7SCg` auto-repair: `genuine_brief → genuine_detailed`); **0/80** binary shifts occurred, and Jev kept all 5 Pangram-flagged genuine reviews (`#20`, `#22`, `#23`, `#24`, `#31`) as `genuine_detailed`. This confirms Pangram 4.2 stays strictly opt-in.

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

## 6. Actual Phase 1 Spend

| Category | Calls | Errors | Spend (USD) |
|---|---:|---:|---:|
| `grok:judge` (incl. 2 killed serial batches) | 16 | 0 | $0.33078 |
| `nissan_full:grok_verdict` | 1 | 0 | $0.09776 |
| `jev:nissan_full_jev` (579 reviews) | 579 | 0 | $0.06278 |
| `gemini:gemini_text` (incl. cancelled run†) | 284 | 55 | $0.05816† |
| `litescrape.google.maps.contributor_reviews` | 200 | 0 | $0.03000 |
| `jev:jev_forensic` (157 reviews) | 157 | 0 | $0.01737 |
| `jev:jev_raw` (157 reviews) | 157 | 0 | $0.01603 |
| `crawl4ai.reddit.search.posts` (unquoted) | 11 | 0 | $0.00990 |
| `gemini:gemini_mm` (31 items, 36 images†) | 31 | 0 | $0.00916† |
| `byok_smoke:anthropic` (`claude-sonnet-4-6`) | 1 | 0 | $0.00845 |
| `crawl4ai.trustpilot.business.reviews` | 4 | 0 | $0.00540 |
| `litescrape.google.maps.reviews` | 28 | 0 | $0.00420 |
| `byok_smoke:openai` (`gpt-5.4-mini`) | 1 | 0 | $0.00187 |
| `crawl4ai.yelp.business.reviews` | 9 | 0 | $0.00126 |
| `litescrape.yelp.business.search` | 7 | 0 | $0.00105 |
| `litescrape.yelp.business.reviews` | 6 | 0 | $0.00090 |
| `jev:jev_plus_pangram` (80 reviews) | 80 | 0 | $0.00934 |
| `litescrape.tripadvisor.business.reviews` | 6 | 1 | $0.00075 |
| `litescrape.tripadvisor.search.general` | 1 | 0 | $0.00015 |
| `pangram:bulk` | 1 | 1 | $0.00000 |
| **Subtotal (`data/phase1/spend.json`)** | — | — | **$0.66529** paid-equiv ($0.59797 billed†) |
| Quoted Reddit probe (`reddit_quoted_probe.json`) | 3 | 0 | $0.00270 |
| Maps SERP discovery (6 queries, outside ledger) | 6 | 0 | ~$0.00600 |
| **Grand Total Phase 1** | — | — | **~$0.6740** paid-equiv (**~$0.6067** actual charged) + 146 Pangram credits |

*†Gemini calls ran on Google Free Tier (`$0.00` billed); paid-equivalent amounts at `$0.10/1M` input tokens are logged for budgeting. The completed `gemini_text` 157-item run itself was `$0.03980` paid-equiv (`$0.01836` was from the cancelled unpaced run before the 46k TPM pacer was added).*
