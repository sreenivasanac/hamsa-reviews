# Hamsa Reviews (`hamsa-reviews`): notes for coding agents and reviewers

Search or paste a business across Google Maps + Yelp + Reddit (plus Tripadvisor/Trustpilot via smart category-based fetching or pasted URLs) using a recency + low-star blend. Reviews, photos, and smart-targeted reviewer histories are scored by a System-1 decision model (**`jev-1.16.0` default**, pinned — never `jev-latest` — or optional **`gemini-decision-2`** text, with opt-in low-res photo-pixel check and opt-in **`pangram-sdk`** Pangram 4.2 bulk). A verdict LLM (**`grok-4.7` default**, or Gemini / OpenAI / Claude) reads only genuine-tagged reviews to produce a **pre-visit Decision & Due-Diligence Brief** (headline recommendation, calibrated rating + quiet filter note, last 6–12mo red flags first, "Questions to ask" checklist, 4★/5★ caveats, genuine strengths & photo strip); audit charts, full reviews, and reviewer profiles live in an Evidence tab.

See `PRODUCT.md` for full product scope and `docs/phase1_experiments.md` for Phase 1 benchmark data.

## Stack & Commands

- Backend: `backend/` (FastAPI + SQLite, `uv`). Frontend: `frontend/` (React 19 + Vite + Tailwind CSS 4 + shadcn/ui sources on Base UI, `pnpm`). The backend serves `frontend/dist`.
- Backend checks: `cd backend && uv run pytest` (no network, no cost) and `uvx ruff check .`.
- Frontend checks: `cd frontend && pnpm test && pnpm typecheck && pnpm lint && pnpm build`.
- Run it free, over fake review sites and models: `cd frontend && pnpm build`, then `cd backend && uv run uvicorn tests.fake_app:app --port 18040`.
- Run the real server: `cd backend && uv run uvicorn hamsa_backend.app:app --port 8041`. Searches and fetches spend the server's treg and Places calls.
- Design: `DESIGN.md` for the rules, `frontend/src/styles/tokens.css` for the values, `docs/design/` for the approved mockups.
- Live site: `https://reviews.pragnyalabs.com` on Hetzner (service `real-reviews`, port 8040, `deploy.sh`). It runs v1 until the v2 cutover; do not disturb it before then.

## Rules to hold in review

- All judging is done by models. No regular expressions, keyword lists or hand-set heuristics decide whether a review is genuine; code only moves data, computes plain factual cross-review statistics/averages, and passes full API context (including photos where supported) to the models.
- Visitors' keys are used for one run, held in memory only, and never logged, cached or written to SQLite or `data/`.
- The server's own paid calls stay under daily caps (`TREG_DAILY_CALL_CAP`, `PLACES_DAILY_CALL_CAP`); every new paid server call counts against a cap.
- The cheap System-1 decision model filters before the verdict LLM: only genuine-tagged reviews (plus aggregate counts and Reddit/community context) are sent to the verdict model.
- Visitors see an accurate per-provider cost estimate before a run; any change to what a run fetches or calls updates the pricing table.
- Endpoints, model IDs, limits, pricing, and labels stay as clean constants/config rather than scattered magic values.
- `.env`, `data/`, and SQLite DB files are never committed.
