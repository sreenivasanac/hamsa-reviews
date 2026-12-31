import base64
import json

import httpx
import pytest

from hamsa_backend import config as c
from hamsa_backend.errors import ProviderError
from hamsa_backend.system1 import System1, TokenPacer, build_state, parse_scores, questions

from .fakes import HOTEL, PNG
from .helpers import review

STATE = {"review": {"text": "The elevator broke"}}


def quiet(done, total):
    pass


async def judge(world, provider="jev", key="k", items=1, **options):
    async with httpx.AsyncClient(transport=world.transport()) as client:
        return await System1(client, provider, key, retry_base=0, **options).score_reviews([(STATE, ())] * items, quiet)


def sent(world):
    return [json.loads(r.content) for r in world.requests if r.method == "POST"]


async def test_jev_is_pinned(world):
    assert c.JEV_MODEL == "jev-1.16.0"
    scores = (await judge(world))[0]
    body = sent(world)[0]
    assert body["model"] == "jev-1.16.0" and body["state"] == STATE
    assert (scores["verdict"], scores["weight"], scores["reports_problem"]) == ("genuine_detailed", 0.75, 0.9)


async def test_gemini_gets_text_or_text_with_low_resolution_photos(world):
    async with httpx.AsyncClient(transport=world.transport()) as client:
        scores = await System1(client, "gemini", "k", tier="paid", with_photos=True).score_reviews([(STATE, ()), (STATE, [(PNG, "image/png")])], quiet)
    plain, pixels = sent(world)
    assert plain["model"] == "gemini-decision-2" and json.loads(plain["input"]) == STATE and "photo_matches_visit" not in plain["questions"]
    assert pixels["input"][1] == {"type": "image", "mime_type": "image/png", "data": base64.b64encode(PNG).decode(), "resolution": "low"}
    assert "photo_matches_visit" not in scores[0] and "photo_matches_visit" in scores[1]
    assert isinstance(plain["questions"]["genuine"]["instructions"], str)


def test_the_free_tier_is_paced_and_the_paid_tier_is_not():
    free, paid, jev = System1(None, "gemini", "k"), System1(None, "gemini", "k", tier="paid"), System1(None, "jev", "k")
    assert free.pacer and (free.pacer.budget, free.workers) == (46_000, 2)
    assert paid.pacer is None and jev.pacer is None and paid.workers == jev.workers == 8
    assert System1(None, "gemini", "k").pacer is not free.pacer  # every visitor has their own quota


async def test_the_pacer_never_passes_its_budget_in_any_window():
    clock, log = [0.0], []

    async def sleep(s):
        clock[0] += s

    pacer = TokenPacer(clock=lambda: clock[0], sleep=sleep)
    for _ in range(60):
        await pacer.reserve(2_540)
        log.append(clock[0])
        clock[0] += 0.5
    for t in log:
        assert sum(2_540 for x in log if t <= x < t + 60) <= 50_000
    assert 3 * 60 < log[-1] < 4 * 62  # 60 reviews x 2,540 tokens at 46,000 a minute


async def test_a_rate_limit_is_retried(world):
    answers = iter([429, 503, None])
    world.judge_status = lambda s: next(answers)
    assert (await judge(world))[0]["verdict"] == "genuine_detailed"


async def test_a_few_failures_are_left_out_and_many_stop_the_run(world):
    n = [0]

    def every(k):
        def status(_):
            n[0] += 1
            return 422 if n[0] % k == 0 else None
        return status

    world.judge_status = every(20)
    assert (await judge(world, items=40)).count(None) == 2
    world.judge_status = every(2)
    with pytest.raises(ProviderError):
        await judge(world, items=40)


async def test_a_refused_key_stops_at_once_without_quoting_it(world):
    with pytest.raises(ProviderError) as e:
        await judge(world, key="wrong-SECRET", items=100)
    assert "not accepted" in str(e.value) and "SECRET" not in str(e.value)
    assert len(world.requests) < 20


def test_an_unknown_label_is_not_guessed():
    with pytest.raises(ValueError):
        parse_scores({"verdict": {"choice": "probably_fine"}, "weight": {"score": 1}})


def test_the_model_sees_the_owner_reply_the_facts_and_the_detector():
    r = review(1, owner_reply={"text": "Call us", "date": "2026-12-01"}, pangram={"prediction_short": "Human"})
    state = build_state({"name": "H", "category": "Hotel"}, r, {"week_burst_ratio": 2.0})
    assert state["review"]["owner_reply"] == {"text": "Call us", "date": "2026-12-01"}
    assert state["forensics"] == {"week_burst_ratio": 2.0} and state["ai_text_detector"] == {"prediction_short": "Human"}


async def test_photo_check_end_to_end(api, world):
    done = await api.run(await api.ready(pick={"id": HOTEL}), system1_provider="gemini", gemini_tier="paid", photo_pixel_check=True)
    assert done["stage"] == "done"
    rows = (await api.get(f"/api/result/{HOTEL}/reviews", has_photos=True, page_size=100)).json()["results"]
    assert rows and all("photo_matches_visit" in r["scores"] for r in rows)


async def test_malformed_null_weight_counts_as_unscored(world):
    calls = [0]

    def handler(req):
        calls[0] += 1
        if calls[0] == 1:
            return httpx.Response(200, json={"answers": {"verdict": {"choice": "genuine_detailed"}, "weight": None}})
        return httpx.Response(200, json={"answers": {
            "verdict": {"choice": "genuine_detailed", "confidence": 0.9},
            "weight": {"score": 3},
            **{k: {"noul": 0.5} for k in ("genuine", "specifics", "balanced", "reviewer_credible", "surge", "solicited", "ai_written", "reports_problem")},
        }})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        scores = await System1(client, "jev", "k", retry_base=0).score_reviews([(STATE, ()), (STATE, ())], quiet)
    assert scores[0] is None and scores[1]["verdict"] == "genuine_detailed"


def test_an_ai_flag_alone_is_never_reason_enough():
    """Asked of both providers in every question that could drop a review."""
    for provider in ("jev", "gemini"):
        asked = questions(provider)
        for name in ("verdict", "weight", "genuine", "ai_written"):
            told = json.dumps(asked[name]["instructions"])
            assert "ai_text_detector" in told and "polish" in told and "never" in told
