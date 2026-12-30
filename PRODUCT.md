# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

FastAPI + SQLite backend serving a locally built React + Vite + Tailwind CSS + shadcn/ui (Base UI) frontend; Python managed with `uv`, frontend managed with `pnpm`; deployed on Hetzner (`reviews.pragnyalabs.com`, port 8040 behind nginx + Cloudflare).

## Users

Primary users are everyday consumers evaluating local businesses and services (such as dental clinics, hospitals, barber shops, car dealerships, and restaurants) who face hundreds or thousands of online reviews diluted by generic, staff-solicited, paid, or AI-generated 5-star praise and want to know what real customers actually experienced and what risks to watch out for.

## Product Purpose

Hamsa Reviews (named after the mythical swan *hamsa*, famed for separating milk from water) gives everyday consumers a **pre-visit Decision & Due-Diligence Brief** for a local business or service — not a forensic review-auditing workspace. It ingests reviews across relevant platforms, uses calibrated System-1 decision models and a frontier LLM to strip out AI-generated, paid, staff-solicited, generic, and empty noise while keeping anecdote-rich and photo-backed 5-star reviews, and surfaces:

- A holistic **headline recommendation** and **calibrated rating** with a quiet noise-removed note (e.g., `"Proceed with precautions · 3.7★ calibrated (4.6★ listed · 323 generic/solicited reviews filtered)"`).
- **Recent red flags first** (last 6–12 months prioritized with recency badges; older recurring issues grouped separately).
- An actionable **"Questions to ask before you commit"** checklist (3–6 checks tied to dated complaints, check-off/copy buttons, one-click jump to supporting reviews).
- **Hidden caveats inside 4★ & 5★ reviews**, holistic genuine strengths, and a curated **real customer photo strip** (genuine visits only).

All review-audit depth (burst timeline chart, listed vs. genuine star distribution, interactive rating transparency breakdown, paginated review list with URL-synced filters/sort, hover authenticity tooltips, and reviewer profile drawers) lives cleanly inside a secondary **Evidence** tab rather than cluttering the default brief.

Success means a visitor can search or paste a business link, see an accurate upfront cost estimate, open a cached brief or run a fresh one, grasp real recent risks and what to ask the business in seconds, and click into the Evidence tab whenever they want proof.

## Positioning

Unlike single-platform heuristic checkers, black-box trust scores, or overwhelming forensic dashboards, Hamsa Reviews leads with practical pre-visit due diligence backed by multi-platform aggregation (smart category-based fetching across Google Maps, Yelp, Tripadvisor, Trustpilot, and Reddit), rich raw API context (including review photos and prioritized reviewer histories), objective cross-review forensic facts (bursts, 10-minute batches, 4-star absence, factual co-review overlap), model-only judging (`jev-1.16.0` default or `gemini-decision-2`, opt-in photo-pixel inspection & Pangram 4.2, and a verdict LLM), and one-click evidence traceability under a public BYOK model with upfront cost control.

## Operating Context

- Public web app at `https://reviews.pragnyalabs.com` (desktop and mobile browsers).
- Free to browse cached audits via a searchable public directory and shareable URLs.
- Running a fresh brief uses the server's `TREG_TOKEN` and `GOOGLE_PLACES_API_KEY` (with daily call caps) for search and fetching, and the visitor's own API keys (in-memory per run only, never stored or logged on the server) for model judging and verdict synthesis.
- Phase 1 calibration experiments across 10 real Bay Area businesses (3,058 reviews, 157 gold labels) are complete — see `docs/phase1_experiments.md`.

## Capabilities and Constraints

- **Search & inputs:** Autocomplete business search (Google Places Autocomplete + Place Details) plus direct pasting of Google Place IDs, Google Maps links, Yelp `/biz/` links/IDs, Tripadvisor links, and Trustpilot domains.
- **Smart category-based platform fetch & recency blend (v1):** Google Maps (`litescrape.google.maps.reviews` + smart targeted contributor histories) + Yelp (`litescrape.yelp.business.reviews` primary + `crawl4ai.yelp.business.reviews` fallback & `/biz/` URL resolver) + Reddit (exact quoted query via `crawl4ai.reddit.search.posts` + System-1 relevance filter) always; Tripadvisor (`num=20` hard cap) auto-added for hotels/restaurants/attractions and Trustpilot (`crawl4ai.trustpilot.business.reviews`) auto-added for national services/brands, or whenever pasted. For large businesses (1,000–5,000 reviews), fetch a **recency + low-star blend** (newest covering the last 6–12 months plus a slice of lowest-rated reviews) so recent problems lead with 6–12 month badges while older recurring failures stay visible separately.
- **Judging rule (hard constraint):** All authenticity judging is done by models; no regexes, keyword lists, or hand-set heuristic rules decide whether a review is genuine. Code only fetches full API context, computes plain factual cross-review statistics and averages (noting national vs. single-location volume and factual co-reviewed business names rather than hardcoded ring flags), and routes data.
- **Multi-provider BYOK & Phase 1 calibrated defaults:**
  - **Default System-1 decision model:** **`jev-1.16.0`** (explicitly pinned — never `jev-latest`) + cross-review forensic facts (`91.1%` binary acc, `0.799` macro-F1, `~$0.055/500`, `~20s/500`, no TPM throttling).
  - **Optional System-1 decision model:** **`gemini-decision-2`** text + forensics (`93.6%` binary acc, `6.8%` noise leak, `0/16` leaked on Nissan, `~$0.13/500` paid; Free Tier 50k TPM supported with upfront speed warning).
  - **Opt-in toggles:** Multimodal photo-pixel inspection (`gemini-decision-2` with `resolution: "low"`, 256 image tokens/photo) and **Pangram 4.2** bulk API via `pangram-sdk` (`>=50`-word reviews only, surfacing live `/balance` before spend; dashboard credits cannot be spent through the API).
  - **Verdict LLM:** **`grok-4.7`** default, or BYOK **Gemini**, **OpenAI** (`gpt-5.4-mini`+), or **Claude** (`claude-sonnet-4-6`, handling fenced JSON or tool-use structured output). Accurate upfront per-provider cost estimate shown before any spend.
- **Label taxonomy & forensics:** Separate labels for Genuine (detailed / brief), AI-generated, Staff-solicited, Generic/thin, Empty, and Suspicious/coordinated; smart targeting of Google contributor profile lookups toward burst/solicited/thin-vs-repeat accounts; cross-review factual signals fed to the decision model. Preserve anecdote-rich and photo-backed 5-star reviews.
- **Decision-brief UI (default view):** Headline recommendation + calibrated rating + quiet noise-removed note; recency-prioritized "Watch out for" red flags (6–12 month badges, older patterns grouped separately); **"Questions to ask before you commit"** checklist (3–6 grounded checks, check-off/copy, jump to supporting reviews); optional **visit-purpose filter** (e.g., "buying a used car" vs. "oil change"); **hidden caveats inside 4★ & 5★ reviews**; holistic genuine strengths; and curated **real customer photo strip** (genuine visits only — proxy/cache thumbnails on fetch because Google `lh3.googleusercontent.com/grass-cs/` URLs expire).
- **Evidence tab & home page:** Secondary **Evidence** tab houses SSE live progress, visual audit charts (review timeline with burst spikes + listed vs. genuine star distribution), interactive rating transparency breakdown (with/without 4-stars, photo-backed reviews, per-platform), paginated reviews with URL-synced filters/sort/page state, hover/click authenticity explanation popovers, attached photos with lightbox, and reviewer profile drawer. Home page offers a searchable public directory of cached briefs (by name, city, category, verdict, or rating-inflation gap) plus recent places.
- **Privacy & safety:** Visitor API keys travel over HTTPS, live only in memory for one run, and are never persisted to SQLite, logs, or `data/`. `.env` and `data/` are never committed. Server paid calls obey daily caps (`TREG_DAILY_CALL_CAP`, `PLACES_DAILY_CALL_CAP`).
- **Deferred (not v1):** Owner-response grading, Apple Maps reviews, standalone public REST API auth/docs, re-audit history diffs, and side-by-side multi-business comparison.

## Brand Commitments

- **Name:** Hamsa Reviews (repo/folder: `hamsa-reviews`).
- **Live URL:** `https://reviews.pragnyalabs.com` (kept on cutover).
- **Voice:** Direct, transparent, evidence-first, non-accusatory (reports model judgments and public patterns, never claims legal proof of fraud).

## Evidence on Hand

- **Phase 1 experiment report (`docs/phase1_experiments.md`):** 10 Bay Area businesses, 3,058 enriched reviews, 157 hand-labeled gold reviews comparing `jev-1.16.0` (raw vs. forensic), `gemini-decision-2` (text vs. multimodal photos), and `grok-4.7`.
- Existing cached audits and raw Nissan of Gilroy datasets in `data/` (4 saved v2 audits including Nissan of Gilroy, CarMax, Original Joe's, Kaiser Permanente Gilroy Medical Offices; 7 saved audits on Hetzner).
- Existing screenshots in `docs/screenshots/` (`search.jpg`, `setup.jpg`, `result.jpg`) serve as anti-reference for the discarded v1 UI.
- Real-world anchor case: Nissan of Gilroy (`https://maps.app.goo.gl/tdcaAs9WunXLpYy38`, 619 Google reviews + Yelp) plus 7–9 additional diverse local businesses to be fetched during Phase 1 experiments.

## Product Principles

1. **Evidence over black boxes:** Every rating adjustment, problem summary, and review tag traces directly to inspectable model signals, reviewer history, and real customer text/photos.
2. **Model-only judgment, rich factual context:** Feed models every factual detail the APIs expose (full metadata, photos, reviewer history, cross-review timing/ring statistics), never brittle keyword heuristics.
3. **Cheap filter first, frontier reader second:** Run calibrated System-1 decision models across all reviews and send only genuine-tagged reviews (plus aggregate counts and community warnings) to the verdict LLM.
4. **No surprise spend:** Show accurate per-provider cost estimates before any paid visitor call runs, and make cached audits instant and free to browse.
5. **Respect 4-star and mixed nuance:** Four-star and mixed reviews carry the highest signal for hidden caveats; specific or photo-backed 5-star reviews count fully.

## Accessibility & Inclusion

- Desktop (1440px), tablet (768px), and mobile (390px) responsive layouts with 44px touch targets.
- Full keyboard navigation across search combobox, filters, popovers, drawers, and photo lightbox with visible focus indicators.
- WCAG AA contrast, `prefers-reduced-motion` support, and clean empty/loading/error/offline states.
