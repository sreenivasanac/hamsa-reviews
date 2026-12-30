"""System-1 decision models: they judge every review and every Reddit hit, on the visitor's key.

The prompts are the Phase 1 calibrated ones (docs/phase1_experiments.md) plus the later sentences on `ai_text_detector`, which
only bear on runs with Pangram. Changing anything else invalidates those numbers.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx

from . import config as c
from .errors import ProviderError
from .net import HttpFailure, request_json

Image = tuple[bytes, str]  # (content, mime type)
Progress = Callable[[int, int], None]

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
    "solicitation hypotheses, rather than automatically condemning a detailed first-hand review. "
    "Clusters are expected where `volume_scope` is national_brand, and shared places are often everyday local hubs. "
    "Real customers sometimes polish an authentic first-hand visit or a 1-star complaint with AI, so an AI result in `ai_text_detector` "
    "alone never disqualifies a review that tells a concrete first-hand experience; it counts for less still when `short_text_caveat` "
    "is present or `window_confidences` are not High."
)
WEIGHT_CRITERIA = [
    "Should not count (0): fabricated, coordinated manipulation, paid bot, or purely AI-generated filler",
    "Counts very little (1): empty/star-only rating or unverified generic filler",
    "Counts somewhat (2): plausible customer but generic or likely staff-solicited",
    "Counts well (3): real customer describing their own experience with concrete details",
    "Counts fully (4): detailed, specific first-hand account, balanced/4-star nuance, or photo-backed visit",
]
SIGNALS = {
    "genuine": "Was this review written by a real customer about their own actual experience at this business?",
    "specifics": "Does the review give concrete, checkable details of the reviewer's own visit (what was bought or done, incidents, prices, dates, wait times)?",
    "balanced": "Does the review mention both positive and negative points?",
    "reviewer_credible": "Do the reviewer account's facts and other reviews look like an ordinary real person's (varied places and ratings)? Answer near 0.5 when unavailable.",
    "surge": "Using the timing facts (week burst ratio, 10-minute cluster count, same-day count), was this review posted during an unusual surge compared with typical activity?",
    "solicited": "Was this review most likely written because staff asked for it or offered something in return?",
    "ai_written": "Was the review text likely generated or heavily rewritten by an AI model?",
    "reports_problem": "Does this review mention a concrete problem, caveat, or disappointment a future customer should know about, even if the rating is 4 or 5 stars?",
}
GUIDED_SIGNALS = ("genuine", "solicited", "ai_written", "surge")
PHOTO_QUESTION = (
    "Do the attached customer photo(s) look like authentic first-hand photos from a real visit to this business, "
    "rather than stock, promotional, or unrelated images?"
)
RELEVANCE_QUESTIONS = {
    "is_about_this_business": {
        "type": "noul",
        "instructions": "Is this Reddit post about this exact business (same name and same area), rather than another place, "
                        "a similarly named one, or an unrelated topic?",
    }
}


def questions(provider: str, with_photos: bool = False) -> dict[str, Any]:
    """Jev takes guidance and question as separate fields; Gemini takes one string."""

    def guided(question: str) -> Any:
        return {"guidance": GUIDANCE, "question": question} if provider == "jev" else f"{GUIDANCE}\n{question}"

    asked: dict[str, Any] = {
        "verdict": {"type": "choice", "instructions": guided("Which label fits this review best?"), "criteria": VERDICT_CHOICES},
        "weight": {"type": "score", "instructions": guided("How much should this review count toward the business's true quality?"), "criteria": WEIGHT_CRITERIA},
    }
    for name, question in SIGNALS.items():
        asked[name] = {"type": "noul", "instructions": guided(question) if name in GUIDED_SIGNALS else question}
    if with_photos:
        asked["photo_matches_visit"] = {"type": "noul", "instructions": PHOTO_QUESTION}
    return asked


def build_state(place: dict[str, Any], r: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """Everything a model may see about one review: plain facts only."""
    a = r["author"]
    state = {
        "business": {"name": place.get("name"), "category": place.get("category")},
        "source": r["source"],
        "review": {
            "stars": r["stars"], "title": r.get("title"), "text": r.get("text"), "date": r["date"], "photos_attached": len(r["photos"]),
            "found_helpful_by": r["likes"], "owner_reply": r["owner_reply"], **r["facts"],
        },
        "reviewer": {"total_reviews": a.get("reviews"), "photos_posted": a.get("photos"), **a.get("facts", {})},
        "forensics": facts,
    }
    if r.get("pangram"):
        state["ai_text_detector"] = r["pangram"]
    return state


def _noul(answer: dict[str, Any]) -> float:
    return round(float(answer["noul"] if "noul" in answer else answer["probability"]), 3)


def parse_scores(answers: dict[str, Any]) -> dict[str, Any]:
    verdict, weight = answers["verdict"], answers["weight"]
    if verdict["choice"] not in VERDICT_CHOICES:
        raise ValueError("unknown verdict label")
    scores = {
        "verdict": verdict["choice"], "confidence": verdict.get("confidence"),
        "weight": round(float(weight.get("expected_level", weight.get("score"))) / (len(WEIGHT_CRITERIA) - 1), 3),
        **{name: _noul(answers[name]) for name in SIGNALS},
    }
    if "photo_matches_visit" in answers:
        scores["photo_matches_visit"] = _noul(answers["photo_matches_visit"])
    return scores


class TokenPacer:
    """Keeps one run under a rolling tokens-a-minute budget. One per run, because each visitor has their own quota."""

    def __init__(self, budget: int = c.GEMINI_FREE_TPM_BUDGET, window: float = c.GEMINI_FREE_WINDOW_SECONDS,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self.budget, self.window, self.clock, self.sleep = budget, window, clock, sleep
        self.spent: list[list[float]] = []  # [time, tokens]

    async def reserve(self, tokens: int) -> list[float]:
        """Wait until `tokens` fit. Returns the entry, so the caller can correct it to what was really billed."""
        while True:
            now = self.clock()
            self.spent = [e for e in self.spent if now - e[0] < self.window]
            if not self.spent or sum(e[1] for e in self.spent) + tokens <= self.budget:
                entry = [now, tokens]
                self.spent.append(entry)
                return entry
            await self.sleep(max(0.05, self.window - (now - self.spent[0][0])))


class System1:
    """One run's judge. Holds the visitor's key in memory for as long as the run lasts."""

    def __init__(self, client: httpx.AsyncClient, provider: str, key: str, *, tier: str = "free", with_photos: bool = False,
                 retry_base: float = 1.0, pacer: TokenPacer | None = None) -> None:
        self.client, self.provider, self._key = client, provider, key
        self.with_photos = with_photos and provider == "gemini"
        self.retry_base = retry_base
        self.pacer = (pacer or TokenPacer()) if provider == "gemini" and tier == "free" else None
        self.workers = c.JEV_WORKERS if provider == "jev" else c.GEMINI_FREE_WORKERS if self.pacer else c.GEMINI_PAID_WORKERS
        self.model = c.JEV_MODEL if provider == "jev" else c.GEMINI_DECISION_MODEL

    async def ask(self, state: dict[str, Any], asked: dict[str, Any], images: Sequence[Image] = ()) -> dict[str, Any]:
        if self.provider == "jev":
            url, headers = f"{c.JEV_BASE}/systemone", {"Authorization": f"Bearer {self._key}"}
            body: dict[str, Any] = {"model": self.model, "state": state, "questions": asked}
        else:
            url, headers = f"{c.GEMINI_BASE}/decisions", {"x-goog-api-key": self._key}
            text = json.dumps(state, ensure_ascii=False)
            parts = [{"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode(), "resolution": "low"} for data, mime in images]
            body = {"model": self.model, "input": [{"type": "text", "text": text}, *parts] if parts else text, "questions": asked}
        entry: list[float] = []

        async def pace() -> None:
            size = len(json.dumps(state, ensure_ascii=False)) + len(json.dumps(asked))
            entry[:] = [await self.pacer.reserve(size // 4 + len(images) * c.GEMINI_TOKENS_PER_IMAGE)]

        answer = await request_json(self.client, "POST", url, headers=headers, json=body, tries=c.SCORING_TRIES,
                                    base=self.retry_base, before_try=pace if self.pacer else None)
        usage = answer.get("usage") or {}
        if entry and (billed := usage.get("input_tokens") or usage.get("total_input_tokens")):
            entry[0][1] = max(entry[0][1], int(billed))
        return answer["answers"]

    async def score_reviews(self, items: list[tuple[dict[str, Any], Sequence[Image]]], progress: Progress) -> list[dict[str, Any] | None]:
        """Scores in input order; None for a review the model could not judge. Raises when the key fails or too many do."""
        gate, done, failed, stopped = asyncio.Semaphore(self.workers), 0, 0, False
        allowed = max(1, int(len(items) * c.MAX_UNSCORED_SHARE))

        async def one(state: dict[str, Any], images: Sequence[Image]) -> dict[str, Any] | None:
            nonlocal done, failed, stopped
            async with gate:
                if stopped:
                    return None  # the run is ending: no more billed calls
                try:
                    scores = parse_scores(await self.ask(state, questions(self.provider, bool(images)), images))
                except (HttpFailure, KeyError, TypeError, ValueError, AttributeError) as e:
                    failed += 1
                    status = getattr(e, "status", None)
                    if status in (401, 402, 403) or failed > allowed:
                        stopped = True
                        raise ProviderError(provider_message(self.provider, status)) from None
                    scores = None
                done += 1
                progress(done, len(items))
                return scores

        return await gather_or_cancel([one(state, images) for state, images in items])

    async def relevance(self, place: dict[str, Any], posts: list[dict[str, Any]]) -> list[float | None]:
        """Probability that each Reddit post is about this business; None for a post that could not be judged."""
        gate = asyncio.Semaphore(self.workers)
        business = {k: place.get(k) for k in ("name", "category", "address", "city")}

        async def one(post: dict[str, Any]) -> float | None:
            async with gate:
                try:
                    return _noul((await self.ask({"business": business, "reddit_post": post}, RELEVANCE_QUESTIONS))["is_about_this_business"])
                except (HttpFailure, KeyError, TypeError, ValueError, AttributeError):
                    return None

        return await gather_or_cancel([one(p) for p in posts])


async def gather_or_cancel(jobs: list[Awaitable[Any]]) -> list[Any]:
    """asyncio.gather, but the first failure stops the rest: no further paid calls after a run has failed."""
    tasks = [asyncio.ensure_future(j) for j in jobs]
    try:
        return await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def provider_message(provider: str, status: int | None) -> str:
    label = c.PROVIDER_LABELS[provider]
    if status in (401, 403):
        return f"The {label} key was not accepted. Check it and try again."
    if status == 402:
        return f"Your {label} account has no credit left. Top it up and try again."
    if status == 429:
        return f"{label} is rate limiting this key. Wait a minute and try again."
    return f"{label} failed to answer ({f'HTTP {status}' if status else 'no usable reply'}). Reviews already read are reused when you try again."
