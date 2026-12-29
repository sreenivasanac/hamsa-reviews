# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

FastAPI + SQLite backend serving a locally built React + Vite + Tailwind CSS + shadcn/ui (Base UI) frontend; Python managed with `uv`, frontend managed with `pnpm`; deployed on Hetzner (`reviews.pragnyalabs.com`, port 8040 behind nginx + Cloudflare).

## Users

Primary users are everyday consumers evaluating local businesses and services (such as dental clinics, hospitals, barber shops, car dealerships, and restaurants) who face hundreds or thousands of online reviews diluted by generic, staff-solicited, paid, or AI-generated 5-star praise and want to know what real customers actually experienced and what risks to watch out for.

## Product Purpose

Hamsa Reviews (named after the mythical swan *hamsa*, famed for separating milk from water) ingests a business's reviews across major platforms, uses System-1 decision models and frontier LLMs to separate authentic first-hand reviews from AI-generated, paid, staff-solicited, generic, or empty noise, and surfaces a calibrated fair rating, concrete problems to watch out for, transparent per-review authenticity explanations, and community warnings.

Success means a visitor can search or paste a business link, see an accurate upfront cost estimate, run or open an audit, immediately grasp whether the listed star rating is inflated and why, jump from any reported problem straight to supporting reviews, and inspect any review's signals, photos, and reviewer history.

## Positioning

Unlike single-platform heuristic checkers or black-box trust scores, Hamsa Reviews combines multi-platform review aggregation (Google Maps, Yelp, Tripadvisor, Trustpilot, plus Reddit/local web mentions), rich raw API context (including review photos and prioritized reviewer histories), objective cross-review forensic facts (bursts, 10-minute batches, 4-star absence, co-review rings), model-only judging (Gemini Decision 2 with multimodal photo reading or Jev 1.16, optional Pangram 4.2, and a verdict LLM), and full per-review transparency under a public BYOK model with upfront cost control.

## Operating Context

- Public web app at `https://reviews.pragnyalabs.com` (desktop and mobile browsers).
- Free to browse cached audits via a searchable public directory and shareable URLs.
- Running a fresh audit uses the server's `TREG_TOKEN` and `GOOGLE_PLACES_API_KEY` (with daily call caps) for search and fetching, and the visitor's own API keys (in-memory per run only, never stored or logged on the server) for model judging and verdict synthesis.
- Calibration and model-selection experiments across 8–10 real local businesses (including Nissan of Gilroy, a dentist, hospital, barber, and restaurant) precede locking the production scoring pipeline.

## Capabilities and Constraints

- **Search & inputs:** Autocomplete business search (Google Places Autocomplete + Place Details) plus direct pasting of Google Place IDs, Google Maps links, Yelp `/biz/` links/IDs, Tripadvisor links, and Trustpilot domains.
- **Review sources (v1):** Hardened Core 4 (Google Maps, Yelp via Crawl4AI + Litescrape, Tripadvisor, Trustpilot) plus Reddit/local web discussion lookup.
- **Judging rule (hard constraint):** All authenticity judging is done by models; no regexes, keyword lists, or hand-set heuristic rules decide whether a review is genuine. Code only fetches full API context, computes plain factual cross-review statistics and averages, and routes data.
- **Multi-provider BYOK:** Visitor selects a System-1 decision model (**Gemini Decision 2** with optional multimodal photo verification, or **Jev 1.16**), a verdict LLM (**Grok 4.7** default, or **Gemini**, **OpenAI**, or **Claude**), and optional **Pangram 4.2** AI-text detection (with bulk discount where applicable). Upfront cost estimate shown before any spend.
- **Label taxonomy & forensics:** Separate labels for Genuine (detailed / brief), AI-generated, Staff-solicited, Generic/thin, Empty, and Suspicious/coordinated; smart targeting of Google contributor profile lookups toward burst/suspicious/thin-vs-repeat accounts; cross-review factual signals fed to the decision model.
- **Core & v1 UX:** Paginated reviews with URL-synced filters/sort/page state; attached review photos with lightbox; hover/click authenticity explanation popovers showing exact model signals; reviewer profile drawer with other reviews; SSE live progress streaming; visual audit charts (review timeline with burst spikes + listed vs. genuine star distribution); one-click evidence jump from "Watch out for" problems to supporting reviews; interactive rating transparency breakdown (with/without 4-stars, photo-backed reviews, per-platform); searchable public directory of cached audits (by name, city, category, or rating-inflation gap) plus recent places.
- **Privacy & safety:** Visitor API keys travel over HTTPS, live only in memory for one run, and are never persisted to SQLite, logs, or `data/`. `.env` and `data/` are never committed. Server paid calls obey daily caps.
- **Deferred (not v1):** Apple Maps reviews, standalone public REST API auth/docs, re-audit history diffs, and side-by-side multi-business comparison.

## Brand Commitments

- **Name:** Hamsa Reviews (repo/folder: `hamsa-reviews`).
- **Live URL:** `https://reviews.pragnyalabs.com` (kept on cutover).
- **Voice:** Direct, transparent, evidence-first, non-accusatory (reports model judgments and public patterns, never claims legal proof of fraud).

## Evidence on Hand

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
