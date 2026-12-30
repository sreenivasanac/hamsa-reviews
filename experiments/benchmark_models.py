"""Phase 1C: Benchmark System-1 decision models, multimodal photos, Grok 4.7 LLM, Pangram 4.2 bulk, and BYOK smoke tests.

Runs against data/phase1/gold_eval.json. Never prints API keys. Tracks all USD spend in data/phase1/spend.json
with a strict budget guard ($1.80 total Phase 1 ceiling, and <= 15 Pangram bulk units / <= $0.60).
"""
from __future__ import annotations

import argparse
import base64
import collections
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
PHASE1 = ROOT / "data" / "phase1"
RESULTS_DIR = PHASE1 / "results"
SPEND_FILE = PHASE1 / "spend.json"

MAX_TOTAL_BUDGET_USD = 1.80
PANGRAM_MAX_UNITS = 15  # 15 * $0.04 bulk = $0.60 hard ceiling

JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_MODEL = "jev-1.16.0"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
GEMINI_MODEL = "gemini-decision-2"
GROK_URL = "https://api.x.ai/v1/chat/completions"
GROK_MODEL = "grok-4.7"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_SMOKE_MODEL = "gpt-5.4-mini"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_SMOKE_MODEL = "claude-sonnet-4-6"
PANGRAM_BASE = "https://text.external-api.pangram.com"
PANGRAM_MODEL = "pangram-4.2"

# Approximate pricing (USD per token / unit)
JEV_IN_USD = 0.042 / 1e6
GEMINI_IN_USD = 0.10 / 1e6
GROK_IN_USD = 2.00 / 1e6
GROK_OUT_USD = 6.00 / 1e6
OPENAI_MINI_IN_USD = 0.75 / 1e6
OPENAI_MINI_OUT_USD = 4.50 / 1e6
ANTHROPIC_SONNET_IN_USD = 3.00 / 1e6
ANTHROPIC_SONNET_OUT_USD = 15.00 / 1e6
PANGRAM_BULK_UNIT_USD = 0.04  # 20% off $0.05/100w realtime

VERDICT_CHOICES = {
    "genuine_detailed": (
        "A real customer's first-hand account with concrete details of their own visit (what was bought/done, "
        "specific incidents, prices, wait times, dishes, repairs), or meaningful attached photos from the visit. "
        "Includes careful, formal, or well-written human accounts as long as they describe a real personal visit."
    ),
    "genuine_brief": (
        "Plausibly a real customer; short, but mentions something concrete about the experience or gives an honest "
        "mixed/4-star opinion (e.g., naming a specific dish, service done, or minor caveat)."
    ),
    "ai_generated": (
        "Positive evidence the text itself was generated or heavily rewritten by an AI model: polished, formulaic, "
        "symmetric prose filled with generic marketing superlatives, abstract summaries, or essay-like structure "
        "lacking gritty, idiosyncratic personal details. Do NOT tag careful formal human prose that includes "
        "specific facts, dates, dollar amounts, or messy real-world complaints."
    ),
    "staff_solicited": (
        "Likely written because staff asked for a review at checkout or offered an incentive: upbeat 5-star praise "
        "centered on naming 1-3 employees ('ask for X', 'went above and beyond', 'stress-free') with little or no "
        "independent detail about the product, price, or wait, especially when posted during a burst/10-minute batch "
        "or from a minimal-history account."
    ),
    "generic": (
        "Has text, but nothing checkable or useful for a future customer: stock praise ('great place', 'awesome') "
        "or a vague complaint ('bad service', 'rude') with no visit specifics and no strong signs of AI authoring "
        "or employee name-drop solicitation."
    ),
    "empty": "Star rating only, or whitespace/emoji/punctuation with no substantive text to judge.",
    "suspicious": (
        "Positive evidence of fabrication, paid review-farm activity, competitor attack, or coordinated manipulation: "
        "10-minute posting cluster with matching traits, co-reviewed business ring, bot-like all-5-star single-category "
        "history, template text copied across businesses, or impossible/off-topic claims. "
        "Never doubt a review only because the product seems unusual for the business (e.g., a used Tesla sold at a Nissan dealer)."
    ),
}

GUIDANCE = (
    "Judge like an experienced local consumer deciding whether to trust this review. "
    "Four-star and mixed reviews naming both good and bad points are usually honest and high-signal. "
    "Specific or photo-backed five-star reviews count fully as genuine. "
    "Low-star reviews are genuine when they describe a concrete incident, less useful when purely vague. "
    "A single-review account by itself is NOT proof of fakery. "
    "Source matters: Yelp and Tripadvisor run automated review filters; Trustpilot marks verified/invited reviews; "
    "Google Maps does neither. Never doubt a review just because a dealership sells used cars of other brands. "
    "Use forensic timing/burst/10-minute-cluster/co-review-overlap facts carefully: they strengthen suspicion or "
    "solicitation hypotheses, rather than automatically condemning a detailed first-hand review."
)

WEIGHT_CRITERIA = [
    "Should not count (0): fabricated, coordinated manipulation, paid bot, or purely AI-generated filler",
    "Counts very little (1): empty/star-only rating or unverified generic filler",
    "Counts somewhat (2): plausible customer but generic or likely staff-solicited",
    "Counts well (3): real customer describing their own experience with concrete details",
    "Counts fully (4): detailed, specific first-hand account, balanced/4-star nuance, or photo-backed visit",
]

NOUL_QUESTIONS = {
    "genuine": "Was this review written by a real customer about their own actual experience at this business?",
    "specifics": "Does the review give concrete, checkable details of the reviewer's own visit (what was bought or done, incidents, prices, dates, wait times)?",
    "balanced": "Does the review mention both positive and negative points?",
    "reviewer_credible": "Do the reviewer account's facts and other reviews look like an ordinary real person's (varied places and ratings)? Answer near 0.5 when unavailable.",
    "surge": "Using the timing facts (week burst ratio, 10-minute cluster count, same-day count), was this review posted during an unusual surge compared with typical activity?",
    "solicited": "Was this review most likely written because staff asked for it or offered something in return?",
    "ai_written": "Was the review text likely generated or heavily rewritten by an AI model?",
    "reports_problem": "Does this review mention a concrete problem, caveat, or disappointment a future customer should know about, even if the rating is 4 or 5 stars?",
}

GENUINE_LABELS = {"genuine_detailed", "genuine_brief"}


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in (ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v.strip('"').strip("'")
    return env


class SpendTracker:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data = json.loads(path.read_text()) if path.exists() else {"total_usd": 0.0, "calls": {}, "errors": {}, "entries": []}

    def ensure(self, est_usd: float) -> None:
        with self._lock:
            if self.data["total_usd"] + est_usd > MAX_TOTAL_BUDGET_USD:
                raise RuntimeError(
                    f"Budget ceiling hit: spent ${self.data['total_usd']:.4f} + est ${est_usd:.4f} > ${MAX_TOTAL_BUDGET_USD:.2f}"
                )

    def add(self, label: str, ok: bool, latency_ms: int, cost_usd: float, note: str = "") -> None:
        with self._lock:
            self.data["calls"][label] = self.data["calls"].get(label, 0) + 1
            if not ok:
                self.data["errors"][label] = self.data["errors"].get(label, 0) + 1
            self.data["total_usd"] = round(self.data["total_usd"] + (cost_usd if ok else 0.0), 6)
            self.data["entries"].append({
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "endpoint": label, "ok": ok, "latency_ms": latency_ms,
                "cost_usd": round(cost_usd if ok else 0.0, 6), "note": note[:120],
            })
            self.path.write_text(json.dumps(self.data, indent=2))


def build_state(r: dict[str, Any], include_forensics: bool, pangram: dict[str, Any] | None = None) -> dict[str, Any]:
    a = r.get("author") or {}
    f = r.get("forensics") or {}
    state: dict[str, Any] = {
        "business": {"name": r.get("place_name"), "category": r.get("place_category")},
        "source": r.get("source"),
        "review": {
            "stars": r.get("stars"),
            "title": r.get("title"),
            "text": r.get("text"),
            "date": r.get("date"),
            "photos_attached": len(r.get("photos") or []),
            "found_helpful_by": r.get("likes") or 0,
            "owner_replied": bool(r.get("owner_reply")),
            **(r.get("facts") or {}),
        },
        "reviewer": {
            "total_reviews": a.get("reviews"),
            "photos_posted": a.get("photos"),
            **(a.get("facts") or {}),
        },
    }
    if include_forensics:
        state["forensics"] = {
            "week_review_count": f.get("week_review_count"),
            "typical_week_count": f.get("typical_week_count"),
            "week_burst_ratio": f.get("week_burst_ratio"),
            "same_day_count": f.get("same_day_count"),
            "reviews_within_10min": f.get("reviews_within_10min"),
            "word_count": f.get("word_count"),
            "history_available": f.get("history_available"),
            "other_reviews_count": f.get("other_reviews_count"),
            "other_reviews_star_dist": f.get("other_reviews_star_dist"),
            "other_reviews_avg_stars": f.get("other_reviews_avg_stars"),
            "other_reviews_distinct_categories": f.get("other_reviews_distinct_categories"),
            "co_reviewed_business_overlap_peers": f.get("co_reviewed_business_overlap_peers"),
            "other_reviews_sample": f.get("other_reviews_sample") or "not available",
        }
    if pangram is not None:
        state["ai_text_detector"] = pangram
    return state


def jev_questions(include_photo_q: bool = False) -> dict[str, Any]:
    qs: dict[str, Any] = {
        "verdict": {
            "type": "choice",
            "instructions": {"guidance": GUIDANCE, "question": "Which label fits this review best?"},
            "criteria": VERDICT_CHOICES,
        },
        "weight": {
            "type": "score",
            "instructions": {"guidance": GUIDANCE, "question": "How much should this review count toward the business's true quality?"},
            "criteria": WEIGHT_CRITERIA,
        },
    }
    for k, inst in NOUL_QUESTIONS.items():
        qs[k] = {"type": "noul", "instructions": {"guidance": GUIDANCE, "question": inst} if k in ("genuine", "solicited", "ai_written", "surge") else inst}
    if include_photo_q:
        qs["photo_matches_visit"] = {
            "type": "noul",
            "instructions": "Do the attached customer photo(s) look like authentic first-hand photos from a real visit to this business, rather than stock, promotional, or unrelated images?",
        }
    return qs


def gemini_questions(include_photo_q: bool = False) -> dict[str, Any]:
    qs: dict[str, Any] = {
        "verdict": {
            "type": "choice",
            "instructions": f"{GUIDANCE}\nWhich label fits this review best?",
            "criteria": VERDICT_CHOICES,
        },
        "weight": {
            "type": "score",
            "instructions": f"{GUIDANCE}\nHow much should this review count toward the business's true quality?",
            "criteria": WEIGHT_CRITERIA,
        },
    }
    for k, inst in NOUL_QUESTIONS.items():
        qs[k] = {
            "type": "noul",
            "instructions": f"{GUIDANCE}\n{inst}" if k in ("genuine", "solicited", "ai_written", "surge") else inst,
        }
    if include_photo_q:
        qs["photo_matches_visit"] = {
            "type": "noul",
            "instructions": "Do the attached customer photo(s) look like authentic first-hand photos from a real visit to this business, rather than stock, promotional, or unrelated images?",
        }
    return qs


def call_jev_arm(
    arm_name: str,
    items: list[dict[str, Any]],
    key: str,
    spend: SpendTracker,
    include_forensics: bool,
    pangram_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    t_start = time.monotonic()
    qs = jev_questions()
    total_tokens = 0
    total_usd = 0.0
    preds: dict[str, Any] = {}
    errors = 0

    def one(r: dict[str, Any]) -> tuple[str, dict[str, Any] | None, int, int, str]:
        pg = pangram_map.get(r["id"]) if pangram_map else None
        state = build_state(r, include_forensics=include_forensics, pangram=pg)
        t0 = time.monotonic()
        toks = 0
        try:
            with httpx.Client(timeout=60.0) as c:
                resp = c.post(
                    JEV_URL,
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": JEV_MODEL, "state": state, "questions": qs},
                )
            ms = int((time.monotonic() - t0) * 1000)
            if resp.status_code != 200:
                return r["id"], None, ms, 0, f"HTTP {resp.status_code}: {resp.text[:100]}"
            j = resp.json()
            toks = int((j.get("usage") or {}).get("input_tokens") or 0)
            ans = j["answers"]
            parsed = {
                "verdict": ans["verdict"]["choice"],
                "confidence": ans["verdict"].get("confidence"),
                "weight": round(float(ans["weight"]["score"]) / 4.0, 3),
                "model": j.get("model"),
                "latency_ms": ms,
                "input_tokens": toks,
                **{k: round(float(ans[k]["noul"]), 3) for k in NOUL_QUESTIONS},
            }
            return r["id"], parsed, ms, toks, ""
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            return r["id"], None, ms, toks, f"{type(exc).__name__}: {str(exc)[:100]}"

    spend.ensure(len(items) * 2000 * JEV_IN_USD + 0.01)
    with ThreadPoolExecutor(max_workers=8) as ex:
        for rid, parsed, ms, toks, err in ex.map(one, items):
            if parsed is not None:
                preds[rid] = parsed
                total_tokens += toks
                total_usd += toks * JEV_IN_USD
                spend.add(f"jev:{arm_name}", True, ms, toks * JEV_IN_USD, f"tok={toks}")
            else:
                errors += 1
                if toks > 0:
                    total_tokens += toks
                    total_usd += toks * JEV_IN_USD
                spend.add(f"jev:{arm_name}", toks > 0, ms, toks * JEV_IN_USD, err)

    wall_s = round(time.monotonic() - t_start, 2)
    out = {
        "arm": arm_name,
        "model": JEV_MODEL,
        "count": len(preds),
        "errors": errors,
        "wall_seconds": wall_s,
        "input_tokens": total_tokens,
        "cost_usd": round(total_usd, 6),
        "predictions": preds,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{arm_name}.json").write_text(json.dumps(out, indent=2))
    print(f"[{arm_name}] n={len(preds)} err={errors} toks={total_tokens} cost=${total_usd:.5f} wall={wall_s}s")
    return out


def call_gemini_arm(
    arm_name: str,
    items: list[dict[str, Any]],
    key: str,
    spend: SpendTracker,
    multimodal: bool = False,
    pangram_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    import re as _re

    t_start = time.monotonic()
    qs = gemini_questions(include_photo_q=multimodal)
    out_path = RESULTS_DIR / f"{arm_name}.json"
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    preds: dict[str, Any] = {}
    if out_path.exists():
        try:
            preds = json.loads(out_path.read_text()).get("predictions") or {}
        except Exception:
            preds = {}
    pending = [r for r in items if r["id"] not in preds]
    total_tokens = sum(int(p.get("input_tokens") or 0) for p in preds.values())
    total_usd = total_tokens * GEMINI_IN_USD
    errors = 0
    with_imgs = sum(1 for p in preds.values() if int(p.get("images_sent") or 0) > 0)
    imgs_total = sum(int(p.get("images_sent") or 0) for p in preds.values())

    def fetch_img_b64(url: str) -> tuple[str, str] | None:
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as c:
                r = c.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*"})
                if r.status_code == 200 and len(r.content) <= 4_000_000:
                    ct = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
                    if ct.startswith("image/"):
                        return base64.b64encode(r.content).decode(), ct
        except Exception:
            pass
        return None

    # Gentle rolling TPM pacer (Free Tier allows 50,000 input tokens/min; pace at 46,000/min).
    win_lock = threading.Lock()
    win_events: list[tuple[float, int]] = []
    TPM_BUDGET = 46_000

    def wait_for_budget(est_tokens: int) -> None:
        while True:
            with win_lock:
                now = time.monotonic()
                win_events[:] = [(ts, tk) for ts, tk in win_events if now - ts < 62.0]
                used = sum(tk for _, tk in win_events)
                if used + est_tokens <= TPM_BUDGET:
                    win_events.append((now, est_tokens))
                    return
                wait_s = max(0.5, 62.0 - (now - win_events[0][0]) + 0.5)
            time.sleep(min(wait_s, 10.0))

    def record_actual_tokens(est_tokens: int, actual_tokens: int) -> None:
        diff = actual_tokens - est_tokens
        if diff > 0:
            with win_lock:
                win_events.append((time.monotonic(), diff))

    def one(r: dict[str, Any]) -> tuple[str, dict[str, Any] | None, int, int, str]:
        pg = pangram_map.get(r["id"]) if pangram_map else None
        state_txt = json.dumps(build_state(r, include_forensics=True, pangram=pg), ensure_ascii=False)
        inp: Any = state_txt
        imgs_sent = 0
        if multimodal:
            parts: list[dict[str, Any]] = [{"type": "text", "text": state_txt}]
            for url in (r.get("photos") or [])[:2]:
                got = fetch_img_b64(url)
                if got:
                    b64, mime = got
                    parts.append({"type": "image", "mime_type": mime, "data": b64, "resolution": "low"})
                    imgs_sent += 1
            inp = parts
        est_tok = max(800, int(len(state_txt) / 4) + 1850 + imgs_sent * 260)
        t0 = time.monotonic()
        last_err = ""
        resp: httpx.Response | None = None
        for attempt in range(10):
            wait_for_budget(est_tok)
            try:
                with httpx.Client(timeout=90.0) as c:
                    resp = c.post(
                        GEMINI_URL,
                        headers={"x-goog-api-key": key},
                        json={"model": GEMINI_MODEL, "input": inp, "questions": qs},
                    )
                if resp.status_code == 200:
                    break
                last_err = f"HTTP {resp.status_code}: {resp.text[:160]}"
                if resp.status_code not in (429, 500, 502, 503, 504) or attempt == 9:
                    ms = int((time.monotonic() - t0) * 1000)
                    return r["id"], None, ms, 0, last_err
                ra = resp.headers.get("retry-after", "")
                if ra.replace(".", "", 1).isdigit():
                    sleep_s = min(70.0, float(ra) + 1.5)
                else:
                    m = _re.search(r"retry in (\d+(?:\.\d+)?)s", resp.text, _re.I)
                    sleep_s = min(70.0, float(m.group(1)) + 2.0) if m else min(30.0, 2.0 * (attempt + 1))
                time.sleep(sleep_s)
                continue
            except httpx.TransportError as exc:
                last_err = f"{type(exc).__name__}: {str(exc)[:100]}"
                if attempt == 9:
                    ms = int((time.monotonic() - t0) * 1000)
                    return r["id"], None, ms, 0, last_err
                time.sleep(min(20.0, 1.5 * (2 ** min(attempt, 4))))
        ms = int((time.monotonic() - t0) * 1000)
        if resp is None or resp.status_code != 200:
            return r["id"], None, ms, 0, last_err or "empty response"
        j = resp.json()
        ans = j["answers"]
        usage = j.get("usage") or {}
        toks = int(usage.get("input_tokens") or usage.get("total_input_tokens") or 0)
        record_actual_tokens(est_tok, toks)
        parsed = {
            "verdict": ans["verdict"]["choice"],
            "confidence": ans["verdict"].get("confidence"),
            "weight": round(float(ans["weight"].get("expected_level", ans["weight"]["score"])) / 4.0, 3),
            "model": GEMINI_MODEL,
            "images_sent": imgs_sent,
            "latency_ms": ms,
            "input_tokens": toks,
            **{k: round(float(ans[k].get("noul", ans[k].get("probability", 0.0))), 3) for k in NOUL_QUESTIONS},
        }
        if multimodal and "photo_matches_visit" in ans:
            parsed["photo_matches_visit"] = round(float(ans["photo_matches_visit"].get("noul", ans["photo_matches_visit"].get("probability", 0.0))), 3)
        return r["id"], parsed, ms, toks, ""

    def save_progress() -> dict[str, Any]:
        wall_s = round(time.monotonic() - t_start, 2)
        out = {
            "arm": arm_name, "model": GEMINI_MODEL, "multimodal": multimodal,
            "count": len(preds), "errors": errors, "wall_seconds": wall_s,
            "items_with_images": with_imgs, "total_images_sent": imgs_total,
            "input_tokens": total_tokens, "cost_usd": round(total_usd, 6), "predictions": preds,
        }
        out_path.write_text(json.dumps(out, indent=2))
        return out

    spend.ensure(len(pending) * 2800 * GEMINI_IN_USD + 0.01)
    if pending:
        print(f"[{arm_name}] scoring {len(pending)} items (resumed {len(preds)} already saved), TPM paced at {TPM_BUDGET}/min...", flush=True)
        with ThreadPoolExecutor(max_workers=2) as ex:
            for idx, (rid, parsed, ms, toks, err) in enumerate(ex.map(one, pending), 1):
                if parsed is not None:
                    preds[rid] = parsed
                    total_tokens += toks
                    total_usd += toks * GEMINI_IN_USD
                    if parsed["images_sent"] > 0:
                        with_imgs += 1
                        imgs_total += parsed["images_sent"]
                    spend.add(f"gemini:{arm_name}", True, ms, toks * GEMINI_IN_USD, f"tok={toks} imgs={parsed['images_sent']}")
                else:
                    errors += 1
                    print(f"    [{arm_name}] ERR {rid[:24]}: {err}", flush=True)
                    spend.add(f"gemini:{arm_name}", False, ms, 0.0, err)
                if idx % 10 == 0 or idx == len(pending):
                    save_progress()
                    print(f"    [{arm_name}] progress {len(preds)}/{len(items)} err={errors} toks={total_tokens} est=${total_usd:.4f}", flush=True)

    out = save_progress()
    print(f"[{arm_name}] n={len(preds)} err={errors} with_imgs={with_imgs} imgs={imgs_total} toks={total_tokens} cost=${total_usd:.5f} wall={out['wall_seconds']}s", flush=True)
    return out


def call_grok_judge(items: list[dict[str, Any]], key: str, spend: SpendTracker, batch_size: int = 12) -> dict[str, Any]:
    t_start = time.monotonic()
    preds: dict[str, Any] = {}
    in_toks = 0
    out_toks = 0
    errors = 0

    label_desc = "\n".join(f'- "{k}": {v}' for k, v in VERDICT_CHOICES.items())
    sys_prompt = (
        f"You are auditing online reviews using ONLY the provided facts.\n{GUIDANCE}\n\n"
        f"Valid verdict labels:\n{label_desc}\n\n"
        'Return ONLY a JSON object: {"results": [{"id": "<review id>", "verdict": "<one label>", '
        '"weight": <0.0..1.0>, "ai_written": <0.0..1.0>, "solicited": <0.0..1.0>, "reason": "<short factual sentence>"}]}'
    )

    batches = [(bi, items[i : i + batch_size]) for bi, i in enumerate(range(0, len(items), batch_size))]
    spend.ensure(0.55)

    def run_batch(pair: tuple[int, list[dict[str, Any]]]) -> tuple[dict[str, Any], int, int, int]:
        bi, batch = pair
        payload_items = [{"id": r["id"], **build_state(r, include_forensics=True)} for r in batch]
        user_msg = "Classify every review in this JSON list:\n" + json.dumps(payload_items, ensure_ascii=False)
        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=300.0) as c:
                resp = c.post(
                    GROK_URL,
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": GROK_MODEL,
                        "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
                        "response_format": {"type": "json_object"},
                    },
                )
            ms = int((time.monotonic() - t0) * 1000)
            if resp.status_code != 200:
                spend.add("grok:judge", False, ms, 0.0, f"batch {bi} HTTP {resp.status_code}: {resp.text[:100]}")
                print(f"    grok batch {bi + 1}/{len(batches)} HTTP {resp.status_code}", flush=True)
                return {}, 0, 0, len(batch)
            j = resp.json()
            u = j.get("usage") or {}
            pt = int(u.get("prompt_tokens") or 0)
            ct = int(u.get("completion_tokens") or 0)
            cost = pt * GROK_IN_USD + ct * GROK_OUT_USD
            spend.add("grok:judge", True, ms, cost, f"batch={bi} pt={pt} ct={ct}")
            parsed = json.loads(j["choices"][0]["message"]["content"])
            local_preds: dict[str, Any] = {}
            for row in parsed.get("results") or []:
                rid = row.get("id")
                if rid:
                    local_preds[rid] = {
                        "verdict": row.get("verdict"),
                        "weight": row.get("weight"),
                        "ai_written": row.get("ai_written"),
                        "solicited": row.get("solicited"),
                        "reason": row.get("reason"),
                    }
            print(f"    grok batch {bi + 1}/{len(batches)}: got {len(local_preds)}/{len(batch)} in {ms}ms (${cost:.4f})", flush=True)
            return local_preds, pt, ct, 0
        except Exception as e:
            spend.add("grok:judge", False, int((time.monotonic() - t0) * 1000), 0.0, f"batch {bi} {type(e).__name__}: {str(e)[:80]}")
            print(f"    grok batch {bi + 1}/{len(batches)} error: {e}", flush=True)
            return {}, 0, 0, len(batch)

    with ThreadPoolExecutor(max_workers=7) as ex:
        for local_preds, pt, ct, err_n in ex.map(run_batch, batches):
            preds.update(local_preds)
            in_toks += pt
            out_toks += ct
            errors += err_n

    wall_s = round(time.monotonic() - t_start, 2)
    cost_usd = round(in_toks * GROK_IN_USD + out_toks * GROK_OUT_USD, 6)
    out = {
        "arm": "grok_judge", "model": GROK_MODEL, "count": len(preds), "errors": errors,
        "wall_seconds": wall_s, "prompt_tokens": in_toks, "completion_tokens": out_toks,
        "cost_usd": cost_usd, "predictions": preds,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "grok_judge.json").write_text(json.dumps(out, indent=2))
    print(f"[grok_judge] n={len(preds)} err={errors} pt={in_toks} ct={out_toks} cost=${cost_usd:.5f} wall={wall_s}s")
    return out


def call_byok_smoke(items: list[dict[str, Any]], env: dict[str, str], spend: SpendTracker) -> dict[str, Any]:
    """Tiny 5-review JSON verdict smoke test on OpenAI & Anthropic keys to prove BYOK plumbing."""
    sample = items[:5]
    prompt = (
        "Return ONLY JSON {\"results\": [{\"id\": ..., \"verdict\": \"genuine_detailed|genuine_brief|ai_generated|staff_solicited|generic|empty|suspicious\"}]} "
        "for these 5 business reviews:\n"
        + json.dumps([{"id": r["id"], "stars": r["stars"], "text": (r.get("text") or "")[:300]} for r in sample])
    )
    out: dict[str, Any] = {}

    if env.get("OPENAI_API_KEY"):
        t0 = time.monotonic()
        with httpx.Client(timeout=45.0) as c:
            r = c.post(
                OPENAI_URL,
                headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}"},
                json={"model": OPENAI_SMOKE_MODEL, "messages": [{"role": "user", "content": prompt}],
                      "response_format": {"type": "json_object"}},
            )
        ms = int((time.monotonic() - t0) * 1000)
        if r.status_code == 200:
            j = r.json()
            u = j.get("usage") or {}
            cost = int(u.get("prompt_tokens") or 0) * OPENAI_MINI_IN_USD + int(u.get("completion_tokens") or 0) * OPENAI_MINI_OUT_USD
            spend.add("byok_smoke:openai", True, ms, cost, f"model={OPENAI_SMOKE_MODEL}")
            out["openai"] = {"ok": True, "model": j.get("model"), "latency_ms": ms, "cost_usd": round(cost, 6),
                             "parsed": json.loads(j["choices"][0]["message"]["content"])}
        else:
            spend.add("byok_smoke:openai", False, ms, 0.0, f"HTTP {r.status_code}: {r.text[:100]}")
            out["openai"] = {"ok": False, "status": r.status_code, "error": r.text[:140]}

    if env.get("ANTHROPIC_API_KEY"):
        t0 = time.monotonic()
        with httpx.Client(timeout=45.0) as c:
            r = c.post(
                ANTHROPIC_URL,
                headers={"x-api-key": env["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                json={"model": ANTHROPIC_SMOKE_MODEL, "max_tokens": 512,
                      "messages": [{"role": "user", "content": prompt}]},
            )
        ms = int((time.monotonic() - t0) * 1000)
        if r.status_code == 200:
            j = r.json()
            u = j.get("usage") or {}
            cost = int(u.get("input_tokens") or 0) * ANTHROPIC_SONNET_IN_USD + int(u.get("output_tokens") or 0) * ANTHROPIC_SONNET_OUT_USD
            spend.add("byok_smoke:anthropic", True, ms, cost, f"model={ANTHROPIC_SMOKE_MODEL}")
            txt = "".join(b.get("text", "") for b in j.get("content") or [])
            out["anthropic"] = {"ok": True, "model": j.get("model"), "latency_ms": ms, "cost_usd": round(cost, 6), "raw": txt[:500]}
        else:
            spend.add("byok_smoke:anthropic", False, ms, 0.0, f"HTTP {r.status_code}: {r.text[:100]}")
            out["anthropic"] = {"ok": False, "status": r.status_code, "error": r.text[:140]}

    (RESULTS_DIR / "byok_smoke.json").write_text(json.dumps(out, indent=2))
    print(f"[byok_smoke] openai={out.get('openai',{}).get('ok')} anthropic={out.get('anthropic',{}).get('ok')}")
    return out


def call_pangram_bulk(items: list[dict[str, Any]], key: str, spend: SpendTracker) -> dict[str, Any]:
    """Run ONE Pangram 4.2 bulk job via pangram-sdk strictly capped at <= 15 billable 100-word units (<= $0.60)."""
    from pangram import Pangram

    long_items = [r for r in items if len((r.get("text") or "").split()) >= 50]
    # Balance across gold classes: prioritize ai_generated, suspicious, staff_solicited, formal/long genuine_detailed, low-star/4-star genuine
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in long_items:
        buckets[r["gold_label"]].append(r)
    for b in buckets.values():
        # Prefer compact 50-130 word reviews so we cover MORE diverse examples per unit within 15 units!
        b.sort(key=lambda r: (math.ceil(len(r["text"].split()) / 100), len(r["text"].split())))

    selected: list[dict[str, Any]] = []
    units = 0
    order = ["ai_generated", "suspicious", "staff_solicited", "genuine_detailed", "generic", "genuine_brief"]
    while True:
        added_any = False
        for lbl in order:
            while buckets[lbl]:
                cand = buckets[lbl].pop(0)
                u = max(1, math.ceil(len(cand["text"].split()) / 100))
                if units + u <= PANGRAM_MAX_UNITS:
                    selected.append(cand)
                    units += u
                    added_any = True
                    break
        if not added_any or len(selected) >= 14:
            break

    est_cost = units * PANGRAM_BULK_UNIT_USD
    spend.ensure(est_cost)

    client = Pangram(api_key=key)
    available = client.list_models()
    selected_model = (
        PANGRAM_MODEL if PANGRAM_MODEL in available
        else "pangram-4" if "pangram-4" in available
        else available[0] if available else "default"
    )
    print(f"[pangram_bulk] model={selected_model} (available={available}) submitting {len(selected)} reviews, {units} billable units (est ${est_cost:.2f}), labels={dict(collections.Counter(r['gold_label'] for r in selected))}")

    t0 = time.monotonic()
    try:
        bulk = client.submit_bulk(
            items=[{"id": r["id"], "text": r["text"]} for r in selected],
            model=selected_model,
        )
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc)[:200]}"
        spend.add("pangram:bulk", False, int((time.monotonic() - t0) * 1000), 0.0, err)
        raise RuntimeError(f"Pangram bulk create failed: {err}") from exc

    bulk_id = bulk["bulk_id"]
    print(f"    bulk_id={bulk_id} status={bulk.get('status')} accepted={len(bulk.get('accepted_items') or [])} failed={len(bulk.get('failed_items') or [])}")
    status = client.wait_for_bulk(bulk_id, poll_interval=2)
    results = client.get_bulk_results(bulk_id)
    ms = int((time.monotonic() - t0) * 1000)
    spend.add("pangram:bulk", True, ms, est_cost, f"n={len(selected)} units={units} status={status.get('status')}")
    out = {
        "arm": "pangram_bulk", "model": selected_model, "bulk_id": bulk_id,
        "selected_count": len(selected), "units": units, "cost_usd": round(est_cost, 4),
        "wall_seconds": round(ms / 1000, 2),
        "selected_meta": [{"id": r["id"], "gold_label": r["gold_label"], "stars": r["stars"], "words": len(r["text"].split()), "slug": r["slug"]} for r in selected],
        "status": status,
        "results": results,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "pangram_bulk.json").write_text(json.dumps(out, indent=2))
    print(f"[pangram_bulk] done in {out['wall_seconds']}s status={status.get('status')} items={len(results.get('items') or [])} failed={len(results.get('failed_items') or [])}")
    return out


def extract_pangram_map(pg_out: dict[str, Any]) -> dict[str, Any]:
    """Parse Pangram bulk results into {review_id: result_dict}."""
    resp = pg_out.get("results") or pg_out.get("response") or {}
    rows = resp.get("results") or resp.get("items") or resp.get("outputs") or resp.get("data") or []
    out: dict[str, Any] = {}
    if isinstance(rows, list):
        for x in rows:
            if not isinstance(x, dict):
                continue
            rid = x.get("id")
            if rid:
                res = x.get("result") if isinstance(x.get("result"), dict) else x
                out[rid] = {
                    k: res.get(k)
                    for k in (
                        "prediction_short", "prediction", "headline", "version",
                        "fraction_ai", "fraction_ai_assisted", "fraction_human",
                        "num_ai_segments", "num_ai_assisted_segments", "ai_likelihood",
                    )
                    if res.get(k) is not None
                }
    elif isinstance(rows, dict):
        for rid, res in rows.items():
            if isinstance(res, dict):
                out[rid] = {
                    k: res.get(k)
                    for k in (
                        "prediction_short", "prediction", "headline", "version",
                        "fraction_ai", "fraction_ai_assisted", "fraction_human",
                        "num_ai_segments", "num_ai_assisted_segments", "ai_likelihood",
                    )
                    if res.get(k) is not None
                }
    return out


def run_nissan_full_verdict(env: dict[str, str], spend: SpendTracker) -> None:
    """Run Jev 1.16 + Forensic Facts on all 579 Nissan of Gilroy reviews, then Grok 4.7 verdict WITH Reddit mentions."""
    all_revs = json.loads((PHASE1 / "reviews_with_forensics.json").read_text())
    nissan_revs = [r for r in all_revs if r["slug"] == "nissan-of-gilroy"]
    doc = json.loads((PHASE1 / "places" / "nissan-of-gilroy.json").read_text())
    reddit_posts = [
        {"title": p.get("title"), "subreddit": p.get("subreddit"), "date": str(p.get("created_at") or p.get("date") or "")[:10],
         "snippet": (p.get("text") or p.get("body") or p.get("selftext") or "")[:280], "url": p.get("url")}
        for p in (doc.get("reddit_posts") or [])[:15]
    ]
    print(f"[nissan_full] scoring {len(nissan_revs)} reviews with jev-1.16.0 + forensics...")
    jev_out = call_jev_arm("nissan_full_jev", nissan_revs, env["TYPESAFE_API_KEY"], spend, include_forensics=True)
    preds = jev_out["predictions"]

    genuine_rows = []
    verdict_counts = collections.Counter()
    for r in nissan_revs:
        p = preds.get(r["id"])
        if not p:
            continue
        verdict_counts[p["verdict"]] += 1
        if p["verdict"] in GENUINE_LABELS:
            genuine_rows.append(json.dumps({
                "source": r["source"], "date": r["date"], "stars": r["stars"],
                "verdict": p["verdict"], "weight": p["weight"], "problem": p["reports_problem"],
                "photos": len(r.get("photos") or []), "text": r.get("text"),
            }, ensure_ascii=False))

    numbers = {
        "reviews_read": len(nissan_revs),
        "raw_mean": round(sum(r["stars"] for r in nissan_revs) / len(nissan_revs), 2),
        "genuine_only_mean": round(
            sum(r["stars"] for r in nissan_revs if preds.get(r["id"], {}).get("verdict") in GENUINE_LABELS)
            / max(1, sum(1 for r in nissan_revs if preds.get(r["id"], {}).get("verdict") in GENUINE_LABELS)),
            2,
        ),
        "verdicts": dict(verdict_counts),
        "reddit_posts_count": len(reddit_posts),
    }

    prompt = (
        "You are auditing Nissan of Gilroy for a prospective buyer. You are given ONLY genuine-tagged reviews "
        "from Google Maps and Yelp, aggregate verdict counts, and public Reddit posts found for this business.\n"
        'Return ONLY JSON with keys: "verdict", "fair_rating", "fair_rating_reason", "problems_to_watch" '
        '(list of {"problem","how_often","recent","example_dates","sources"}), "strengths", '
        '"manipulation_patterns", "reddit_findings" (1-3 sentences summarizing relevant community warnings or null), '
        '"source_comparison".\n\n'
        f"NUMBERS: {json.dumps(numbers)}\n"
        f"REDDIT_POSTS: {json.dumps(reddit_posts, ensure_ascii=False)}\n"
        f"GENUINE_REVIEWS:\n" + "\n".join(genuine_rows)
    )
    spend.ensure(0.25)
    t0 = time.monotonic()
    with httpx.Client(timeout=300.0) as c:
        resp = c.post(
            GROK_URL,
            headers={"Authorization": f"Bearer {env['XAI_API_KEY']}"},
            json={"model": GROK_MODEL, "messages": [{"role": "user", "content": prompt}],
                  "response_format": {"type": "json_object"}},
        )
    ms = int((time.monotonic() - t0) * 1000)
    if resp.status_code != 200:
        spend.add("nissan_full:grok_verdict", False, ms, 0.0, f"HTTP {resp.status_code}: {resp.text[:120]}")
        raise RuntimeError(f"Grok verdict failed: {resp.status_code} {resp.text[:200]}")
    j = resp.json()
    u = j.get("usage") or {}
    cost = int(u.get("prompt_tokens") or 0) * GROK_IN_USD + int(u.get("completion_tokens") or 0) * GROK_OUT_USD
    spend.add("nissan_full:grok_verdict", True, ms, cost, f"pt={u.get('prompt_tokens')} ct={u.get('completion_tokens')}")
    verdict = json.loads(j["choices"][0]["message"]["content"])
    out = {
        "numbers": numbers,
        "jev_cost_usd": jev_out["cost_usd"],
        "grok_cost_usd": round(cost, 6),
        "grok_latency_ms": ms,
        "grok_usage": u,
        "verdict": verdict,
    }
    (RESULTS_DIR / "nissan_full_verdict.json").write_text(json.dumps(out, indent=2))
    print(f"[nissan_full] fair_rating={verdict.get('fair_rating')} verdicts={dict(verdict_counts)} grok_cost=${cost:.4f} ({ms}ms)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--arms",
        default="jev_raw,jev_forensic,grok_judge,byok_smoke,pangram_bulk,nissan_full,gemini_text,gemini_mm",
        help="Comma-separated arms to run",
    )
    args = parser.parse_args()
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]

    env = load_env()
    spend = SpendTracker(SPEND_FILE)
    gold_path = PHASE1 / "gold_eval.json"
    if not gold_path.exists():
        raise SystemExit(f"Missing {gold_path}")
    items = json.loads(gold_path.read_text())
    print(f"Loaded {len(items)} gold eval items | current spend=${spend.data['total_usd']:.4f} | arms={arms}")

    if "jev_raw" in arms:
        call_jev_arm("jev_raw", items, env["TYPESAFE_API_KEY"], spend, include_forensics=False)
    if "jev_forensic" in arms:
        call_jev_arm("jev_forensic", items, env["TYPESAFE_API_KEY"], spend, include_forensics=True)
    if "gemini_text" in arms:
        if env.get("GEMINI_API_KEY"):
            call_gemini_arm("gemini_text", items, env["GEMINI_API_KEY"], spend, multimodal=False)
        else:
            print("[gemini_text] SKIPPED: GEMINI_API_KEY not set in .env")
    if "gemini_mm" in arms:
        if env.get("GEMINI_API_KEY"):
            photo_items = [r for r in items if r.get("photos")]
            call_gemini_arm("gemini_mm", photo_items, env["GEMINI_API_KEY"], spend, multimodal=True)
        else:
            print("[gemini_mm] SKIPPED: GEMINI_API_KEY not set in .env")
    if "grok_judge" in arms:
        call_grok_judge(items, env["XAI_API_KEY"], spend)
    if "byok_smoke" in arms:
        call_byok_smoke(items, env, spend)
    if "pangram_bulk" in arms:
        pg_out = call_pangram_bulk(items, env["PANGRAM_API_KEY"], spend)
        pg_map = extract_pangram_map(pg_out)
        if pg_map:
            sub = [r for r in items if r["id"] in pg_map]
            call_jev_arm("jev_plus_pangram", sub, env["TYPESAFE_API_KEY"], spend, include_forensics=True, pangram_map=pg_map)
            if env.get("GEMINI_API_KEY"):
                call_gemini_arm("gemini_plus_pangram", sub, env["GEMINI_API_KEY"], spend, multimodal=False, pangram_map=pg_map)
    if "nissan_full" in arms:
        run_nissan_full_verdict(env, spend)

    print(f"DONE! Cumulative Phase 1 spend: ${spend.data['total_usd']:.4f} (ceiling ${MAX_TOTAL_BUDGET_USD:.2f})")


if __name__ == "__main__":
    main()
