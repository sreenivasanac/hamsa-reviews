import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from hamsa_backend.db import Store
from hamsa_backend.errors import DailyCapExceeded

from .fakes import HOTEL


def test_twenty_concurrent_calls_stop_exactly_at_a_cap_of_five(settings):
    stores = [Store(settings.database), Store(settings.database)]  # two connections, as two server processes would have

    def call(n):
        try:
            return stores[n % 2].consume_call("treg", 5)
        except DailyCapExceeded:
            return None

    with ThreadPoolExecutor(20) as pool:
        counts = list(pool.map(call, range(20)))
    assert sorted(n for n in counts if n) == [1, 2, 3, 4, 5]
    assert counts.count(None) == 15
    assert stores[0].calls_today("treg") == 5
    assert stores[0].calls_today("places") == 0
    for s in stores:
        s.close()


async def test_every_attempt_counts_and_a_capped_server_sends_nothing(up, world, store):
    world.fail["litescrape.google.maps.reviews"] = 503
    up.settings = replace(up.settings, treg_daily_cap=3)
    results = await asyncio.gather(*(up.treg("google_reviews", place_id=HOTEL, num=10) for _ in range(4)), return_exceptions=True)
    assert len(world.used("litescrape.google.maps.reviews")) == store.calls_today("treg") == 3  # retries included
    assert any(isinstance(r, DailyCapExceeded) for r in results)


async def test_places_past_its_cap_falls_back_to_the_other_search(up, finder, world, store):
    up.settings = replace(up.settings, places_daily_cap=0)
    found = await finder.suggest("Hotel Valencia")
    assert [f["id"] for f in found][0] == HOTEL
    assert store.calls_today("places") == 0
    assert len(world.used("crawl4ai.google.serp.maps")) == 1


async def test_a_capped_run_tells_the_visitor(api, app, world):
    job = await api.ready(pick={"id": HOTEL})
    app.state.reader.up.settings = replace(app.state.settings, treg_daily_cap=0)
    done = await api.run(job)
    assert done["stage"] == "error" and "daily limit" in done["error"]


async def test_a_zero_review_listing_does_not_hide_a_capped_site(api, app):
    job = await api.ready(pick={"id": HOTEL})
    live = app.state.jobs.get(job["job_id"])
    for s in live.row["sources"]:
        if s["source"] == "yelp":
            s["reviews"] = 0
    app.state.store.save_job(live.row)
    app.state.reader.up.settings = replace(app.state.settings, treg_daily_cap=0)
    done = await api.run(job, sources=[{"source": s["source"], "id": s["id"]} for s in live.row["sources"] if s["source"] in ("google", "yelp")])
    assert done["stage"] == "error" and "daily limit" in done["error"]


@pytest.mark.parametrize("cap,remaining", [(10, 10), (0, 0)])
async def test_health_reports_what_is_left(api, app, cap, remaining):
    app.state.settings = replace(app.state.settings, treg_daily_cap=cap)
    assert (await api.get("/api/health")).json()["treg_remaining"] == remaining
