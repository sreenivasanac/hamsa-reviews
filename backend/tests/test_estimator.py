"""Expected prices are worked out by hand from docs/phase1_experiments.md and the providers' price pages."""
import pytest

from hamsa_backend.errors import UserError
from hamsa_backend.estimator import estimate, pangram_units
from hamsa_backend.schemas import RunOptions

from .fakes import HOTEL

SAMPLE = {"pangram_units_per_review": 0.8, "long_share": 0.45, "images_per_review": 0.2}


def price(sources=(("google", 5000),), **options):
    return estimate([{"source": s, "reviews": n} for s, n in sources], RunOptions(**options), SAMPLE)


def usd(got, provider):
    return next(p["usd"] for p in got["providers"] if p["provider"] == provider)


def test_the_default_run():
    got = price()
    assert got["reviews"] == 500
    assert usd(got, "jev") == pytest.approx((500 * 2640 + 20 * 700) * 0.042 / 1e6, abs=1e-4) == pytest.approx(0.056, abs=1e-4)
    # 275 genuine reviews x 175 tokens + 8,000 in, 7,000 out, at $2 and $6 per million
    assert usd(got, "grok") == pytest.approx(0.1543, abs=1e-4)
    assert got["total_usd"] == pytest.approx(0.2103, abs=1e-4)
    assert 0.004 < got["paid_by_server_usd"] < 0.04 and got["warnings"] == []


def test_gemini_free_costs_nothing_and_is_slow_while_paid_is_the_opposite():
    free, paid = (price(system1_provider="gemini", verdict_provider="gemini", gemini_tier=t) for t in ("free", "paid"))
    assert free["total_usd"] == 0 and any("minutes" in w for w in free["warnings"])
    assert usd(paid, "gemini") == pytest.approx(0.128, abs=1e-3)  # (500 x 2,540 + 14,000) tokens at $0.10
    assert paid["providers"][1]["usd"] == pytest.approx(56_125 * 1.5e-6 + 7_000 * 7.5e-6, abs=1e-4)
    assert 26 * 60 < free["seconds"] - paid["seconds"] < 29 * 60


def test_photo_pixels_cost_tokens_on_gemini_only():
    plain, pixels = (price(system1_provider="gemini", gemini_tier="paid", photo_pixel_check=p) for p in (False, True))
    assert usd(pixels, "gemini") - usd(plain, "gemini") == pytest.approx(500 * 0.2 * 256 * 0.1e-6, abs=1e-4)
    assert "needs Gemini" in price(photo_pixel_check=True)["warnings"][0]


def test_pangram_is_the_expensive_option():
    line = next(p for p in price(use_pangram=True)["providers"] if p["provider"] == "pangram")
    assert (line["usd"], line["max_usd"], line["reviews"]) == (16.0, 20.0, 225)  # 400 units at $0.04, stopping at 125%


@pytest.mark.parametrize("words,units", [(49, 0), (50, 1), (100, 1), (101, 2), (250, 3)])
def test_pangram_bills_started_hundreds_from_fifty_words(words, units):
    assert pangram_units({"text": "w " * words}) == units


def test_sites_share_the_run_and_short_listings_cost_less():
    assert price((("google", 9000), ("yelp", 9000), ("trustpilot", 9000)), per_site=1500)["reviews_per_source"] == {"google": 500, "yelp": 500, "trustpilot": 200}
    assert price((("google", 30), ("yelp", 0)))["reviews"] == 30
    assert price((("google", None),))["reviews"] == 500


@pytest.mark.parametrize("provider,model,expected", [("claude", None, 0.2734), ("openai", None, 0.0736), ("gemini", "gemini-3.5-flash-lite", 0.0343)])
def test_each_verdict_provider_has_its_own_price(provider, model, expected):
    assert price(verdict_provider=provider, verdict_model=model, gemini_tier="paid")["providers"][1]["usd"] == pytest.approx(expected, abs=1e-4)


def test_a_model_without_a_price_is_refused():
    with pytest.raises(UserError):
        price(verdict_model="grok-99")


async def test_the_endpoint_needs_no_job_and_no_network(api, world):
    r = await api.post("/api/estimate", {"sources": [{"source": "google", "id": "x", "reviews": 900}]})
    assert r.status_code == 200 and r.json()["reviews"] == 500
    assert world.requests == []
    assert (await api.post("/api/estimate", {})).status_code == 400
    assert (await api.post("/api/estimate", {"job": "nope"})).status_code == 404


async def test_with_a_job_it_uses_the_listing_counts(api):
    job = await api.ready(pick={"id": "ChIJhotelValencia01"})
    got = (await api.post("/api/estimate", {"job": job["job_id"], "per_site": 100})).json()
    assert got["reviews_per_source"] == {"google": 100, "yelp": 90, "tripadvisor": 45}


def test_the_second_verdict_a_bad_answer_would_buy_is_in_the_price():
    got = price()
    line = got["providers"][1]
    longest = line["usd"] + (16_000 - 7_000) * 6e-6  # the limit every request carries, not the typical length
    assert line["max_usd"] == pytest.approx(2 * longest, abs=2e-4) and "once more" in line["note"] and "cannot be limited" in line["note"]
    assert got["max_total_usd"] == pytest.approx(got["total_usd"] - line["usd"] + line["max_usd"], abs=2e-4)
    assert price(use_pangram=True)["max_total_usd"] == pytest.approx(got["max_total_usd"] + 20, abs=2e-4)


async def test_refocusing_a_stored_brief_has_its_own_price(api, world):
    job = await api.ready(pick={"id": HOTEL})
    done = await api.run(job, sources=[{"source": "google", "id": HOTEL}])
    before = len(world.requests)
    r = await api.post("/api/estimate", {"place_key": HOTEL, "visit_purpose": "a wedding", "verdict_provider": "claude"})
    got = r.json()
    assert r.status_code == 200 and [p["provider"] for p in got["providers"]] == ["claude"]
    genuine = (await api.get(f"/api/result/{HOTEL}/reviews", verdict="genuine")).json()["total"]
    assert got["reviews"] == genuine >= done["result"]["numbers"]["genuine_count"]
    assert got["total_usd"] == pytest.approx(((8000 + genuine * 175) * 3 + 7000 * 15) / 1e6, abs=1e-4)
    assert got["paid_by_server_usd"] == 0 and len(world.requests) == before
    assert (await api.post("/api/estimate", {"place_key": "nowhere"})).status_code == 404


async def test_one_quote_never_prices_a_run_as_a_refocus(api):
    await api.run(await api.ready(pick={"id": HOTEL}))
    job = await api.ready(pick={"id": HOTEL})
    run = {"sources": [{"source": "google", "id": HOTEL}], "per_site": 100, "use_pangram": True}
    r = await api.post("/api/estimate", {"job": job["job_id"], "place_key": HOTEL, **run})
    assert r.status_code == 400 and "use_pangram" in r.json()["error"]
    assert (await api.post("/api/estimate", {"job": job["job_id"], "place_key": HOTEL})).status_code == 404  # not a finished run
    refused = await api.start(job, place_key=HOTEL)
    assert refused.status_code == 422 and refused.json()["fields"] == ["place_key"]


async def test_run_never_reads_more_reviews_than_quoted_count(api, app, world):
    job = await api.ready(pick={"id": HOTEL})
    world.google_total = 1200
    live = app.state.jobs.get(job["job_id"])
    for s in live.row["sources"]:
        if s["source"] == "google":
            s["reviews"] = 40
    app.state.store.save_job(live.row)
    done = await api.run(job, sources=[{"source": "google", "id": HOTEL}], per_site=500)
    assert done["result"]["numbers"]["reviews_total"] <= 40
