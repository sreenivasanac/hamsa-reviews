"""What a run will cost each key and how long it takes, worked out before anything is spent."""
from __future__ import annotations

import math
from typing import Any

from . import config as c
from .errors import UserError

PAGE_SECONDS = 3.8
PAGE_SIZES = {"google": c.GOOGLE_NEXT_PAGE, "yelp": c.YELP_PAGE_SIZE, "tripadvisor": c.TRIPADVISOR_PAGE_SIZE, "trustpilot": c.TRUSTPILOT_PAGE_SIZE}


def words(r: dict[str, Any]) -> int:
    return len((r.get("text") or "").split())


def pangram_units(r: dict[str, Any]) -> int:
    """Billed units of one review: started 100 words, and nothing under Pangram's 50-word floor."""
    return math.ceil(words(r) / 100) if words(r) >= c.PANGRAM_MIN_WORDS else 0


def sample_of(reviews: list[dict[str, Any]]) -> dict[str, float]:
    n = max(1, len(reviews))
    return {
        "pangram_units_per_review": round(sum(map(pangram_units, reviews)) / n, 4),
        "long_share": round(sum(words(r) >= c.PANGRAM_MIN_WORDS for r in reviews) / n, 4),
        "images_per_review": round(sum(min(c.IMAGES_PER_REVIEW, len(r["photos"])) for r in reviews) / n, 4),
    }


def site_cap(per_site: int, sites: int) -> int:
    return min(per_site, c.TOTAL_REVIEW_CAP // max(1, sites))


def verdict_model(provider: str, model: str | None) -> str:
    """The model to use; only models with a known price are accepted, or the estimate would be a guess."""
    model = model or c.VERDICT_DEFAULTS[provider]
    if model not in c.VERDICT_PRICES[provider]:
        raise UserError(f"{c.PROVIDER_LABELS[provider]} verdicts run on: {', '.join(c.VERDICT_PRICES[provider])}.")
    return model


def verdict_usd(provider: str, model: str, genuine_reviews: float, gemini_tier: str, output_tokens: int = c.VERDICT_OUTPUT_TOKENS) -> float:
    if provider == "gemini" and gemini_tier == "free":
        return 0.0
    price_in, price_out = c.VERDICT_PRICES[provider][model]
    return ((c.VERDICT_BASE_TOKENS + genuine_reviews * c.VERDICT_TOKENS_PER_REVIEW) * price_in + output_tokens * price_out) / 1e6


def verdict_line(provider: str, model: str, genuine_reviews: float, gemini_tier: str) -> dict[str, Any]:
    usd = verdict_usd(provider, model, genuine_reviews, gemini_tier)
    longest = verdict_usd(provider, model, genuine_reviews, gemini_tier, c.VERDICT_MAX_OUTPUT_TOKENS)
    reasoning = (f" {c.PROVIDER_LABELS[provider]}'s own reasoning is billed too and cannot be limited, so a rare long one may pass it."
                 if provider in c.VERDICT_UNCAPPED_REASONING else "")
    return {"provider": provider, "model": model, "for": "writing the brief", "usd": usd, "max_usd": round(longest * c.VERDICT_ATTEMPTS, 4),
            "note": "An estimate from typical brief lengths. If the first answer is lost or cannot be used, it is asked for once more on your key; "
                    f"the maximum covers both requests at the longest answer allowed, and no more are sent.{reasoning}"}


def _priced(providers: list[dict[str, Any]], **rest: Any) -> dict[str, Any]:
    for p in providers:
        p["usd"] = round(p["usd"], 4)
    return {"providers": providers, "total_usd": round(sum(p["usd"] for p in providers), 4),
            "max_total_usd": round(sum(p.get("max_usd", p["usd"]) for p in providers), 4), **rest}


def _free_gemini_warnings(options: Any) -> list[str]:
    if options.verdict_provider != "gemini" or options.gemini_tier != "free":
        return []
    return ["On Gemini's free tier a long brief may be refused for size. Choose another provider if it fails."]


def estimate_refocus(genuine_reviews: int, options: Any) -> dict[str, Any]:
    """The price of one more brief from stored reviews: only the verdict model is paid."""
    model = verdict_model(options.verdict_provider, options.verdict_model)
    return _priced([verdict_line(options.verdict_provider, model, genuine_reviews, options.gemini_tier)], reviews=genuine_reviews,
                   paid_by_server_usd=0.0, seconds=c.VERDICT_SECONDS, warnings=_free_gemini_warnings(options))


def estimate(sources: list[dict[str, Any]], options: Any, sample: dict[str, float]) -> dict[str, Any]:
    """Per-provider USD, seconds and warnings. `sources` are {source, reviews}; an unknown count is taken as the full cap."""
    if not sources:
        raise UserError("Choose at least one review site to read.")
    cap = site_cap(options.per_site, len(sources))
    reads = {s["source"]: min(cap, c.SOURCE_MAX_REVIEWS.get(s["source"], cap), s["reviews"] if s.get("reviews") is not None else cap) for s in sources}
    n = sum(reads.values())
    free_gemini = options.gemini_tier == "free"
    warnings = []

    if options.system1_provider == "jev":
        tokens = n * c.JEV_TOKENS_PER_REVIEW + (c.REDDIT_SEARCH_LIMIT + c.REDDIT_DETAIL_CAP) * c.RELEVANCE_TOKENS_PER_POST
        judge = {"provider": "jev", "model": c.JEV_MODEL, "usd": tokens * c.JEV_USD_PER_MTOK / 1e6}
        judge_seconds = n * c.JEV_SECONDS_PER_REVIEW
        if options.photo_pixel_check:
            warnings.append("The photo check needs Gemini as the review judge; it is off for this run.")
    else:
        images = n * sample["images_per_review"] if options.photo_pixel_check else 0
        tokens = n * c.GEMINI_TOKENS_PER_REVIEW + images * c.GEMINI_TOKENS_PER_IMAGE
        tokens += (c.REDDIT_SEARCH_LIMIT + c.REDDIT_DETAIL_CAP) * c.RELEVANCE_TOKENS_PER_POST
        judge = {"provider": "gemini", "model": c.GEMINI_DECISION_MODEL, "usd": 0.0 if free_gemini else tokens * c.GEMINI_DECISION_USD_PER_MTOK / 1e6}
        judge_seconds = tokens / c.GEMINI_FREE_TPM_BUDGET * 60 if free_gemini else n * c.GEMINI_PAID_SECONDS_PER_REVIEW
        if free_gemini:
            warnings.append(f"Gemini's free tier allows 50,000 tokens a minute, so judging {n} reviews takes about {max(1, round(judge_seconds / 60))} minutes.")

    model = verdict_model(options.verdict_provider, options.verdict_model)
    providers = [{**judge, "for": "judging each review"}, verdict_line(options.verdict_provider, model, n * c.GENUINE_SHARE_ESTIMATE, options.gemini_tier)]
    warnings += _free_gemini_warnings(options)
    pangram_seconds = 0.0
    if options.use_pangram:
        units = n * sample["pangram_units_per_review"]
        providers.append({"provider": "pangram", "model": c.PANGRAM_MODEL, "for": "checking long reviews for AI text", "usd": units * c.PANGRAM_USD_PER_UNIT,
                          "max_usd": round(units * c.PANGRAM_USD_PER_UNIT * c.PANGRAM_BUDGET_MARGIN, 4), "reviews": round(n * sample["long_share"])})
        pangram_seconds = 60.0
        warnings.append("Pangram's API spends API credit only; credits bought for its website do not count.")

    fetch_seconds = max(PAGE_SECONDS * (1 + math.ceil(k / PAGE_SIZES[s])) for s, k in reads.items())
    history_seconds = c.HISTORY_PER_PLACE / c.HISTORY_WORKERS * 6.2 if "google" in reads else 0
    server_calls = sum((1 + math.ceil(k / PAGE_SIZES[s])) * c.TREG_PRICES[f"{s}_reviews"] for s, k in reads.items())
    server_calls += c.HISTORY_PER_PLACE * c.TREG_PRICES["google_reviewer"] * ("google" in reads)
    server_calls += c.TREG_PRICES["reddit_search"] + c.REDDIT_DETAIL_CAP * (c.TREG_PRICES["reddit_post"] + c.TREG_PRICES["reddit_comments"])
    return _priced(
        providers, reviews=n, reviews_per_source=reads, paid_by_server_usd=round(server_calls, 4),
        seconds=round(fetch_seconds + history_seconds + judge_seconds + pangram_seconds + c.VERDICT_SECONDS), warnings=warnings)
