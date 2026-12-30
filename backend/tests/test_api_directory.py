import asyncio

import httpx

from hamsa_backend.app import create_app

from .fakes import GLASS, HOTEL


async def test_directory_result_and_reviews(api):
    for ident in (HOTEL, GLASS):
        assert (await api.run(await api.ready(q=ident)))["stage"] == "done"
    everything = (await api.get("/api/directory")).json()
    assert {x["place_key"] for x in everything["results"]} == {GLASS, HOTEL} and everything["total"] == 2
    assert (await api.get("/api/recent")).json() == everything
    hotels = (await api.get("/api/directory", category="hotel", verdict="proceed_with_precautions", min_inflation_gap=0.5, city="San Jose")).json()
    assert [(x["name"], x["inflation_gap"], x["sources"]) for x in hotels["results"]] == [("Hotel Valencia", 0.9, ["google", "yelp", "tripadvisor"])]
    assert (await api.get("/api/directory", max_inflation_gap=0.5)).json()["total"] == 0
    page = (await api.get(f"/api/result/{HOTEL}/reviews", verdict="genuine", source="google", fetch_bucket="low_star", page_size=5)).json()
    assert page["total"] > 0 and {r["verdict"] for r in page["results"]} == {"genuine_detailed"} and {r["fetch_bucket"] for r in page["results"]} == {"low_star"}
    assert page["results"][0]["forensics"] and page["results"][0]["scores"]


async def test_bad_filters_are_refused(api):
    for bad in ({"sort": "name; DROP TABLE briefs"}, {"page_size": 1000}, {"page": 0}, {"verdict": "nice"}):
        assert (await api.get("/api/directory", **bad)).status_code == 422
    assert (await api.get("/api/result/nowhere")).status_code == 404
    assert (await api.get("/api/result/nowhere/reviews")).status_code == 404


async def test_headers_and_body_limit(api):
    r = await api.get("/api/health")
    assert (r.headers["x-content-type-options"], r.headers["referrer-policy"], r.headers["x-frame-options"], r.headers["cache-control"]) == ("nosniff", "no-referrer", "DENY", "no-store")
    big = await api.post("/api/estimate", {"job": "x" * 40_000})
    assert big.status_code == 413 and big.headers["x-frame-options"] == "DENY"

    async def chunks():
        yield b"{}"

    assert (await api.http.post("/api/estimate", content=chunks())).status_code == 411


async def test_a_run_cannot_start_twice_and_the_server_has_a_limit(api, world):
    world.gate = asyncio.Event()
    jobs = [await api.ready(pick={"id": HOTEL}) for _ in range(5)]
    first, second = await asyncio.gather(api.start(jobs[0]), api.start(jobs[0]))
    assert sorted((first.status_code, second.status_code)) == [200, 409]
    for j in jobs[1:4]:
        assert (await api.start(j)).status_code == 200
    assert (await api.start(jobs[4])).status_code == 429
    world.gate.set()
    for j in jobs[:4]:
        assert (await api.wait(j["job_id"], "done", "error"))["stage"] == "done"


async def test_sources_must_come_from_the_job(api):
    job = await api.ready(pick={"id": HOTEL})
    assert (await api.start(job, sources=[{"source": "google", "id": GLASS}])).status_code == 400
    twice = [{"source": "google", "id": HOTEL}] * 2
    assert "one listing per review site" in (await api.start(job, sources=twice)).text


async def test_a_failed_run_can_be_started_again(api, world):
    job = await api.ready(pick={"id": HOTEL})
    world.fail["api.x.ai"] = 500
    assert (await api.run(job))["stage"] == "error"
    calls = len(world.used("litescrape.google.maps.reviews"))
    world.fail.clear()
    assert (await api.run(job))["stage"] == "done"
    assert len(world.used("litescrape.google.maps.reviews")) == calls  # reviews already read are reused


async def test_a_restart_ends_the_run_and_keeps_the_briefs(world, settings, pangram, api):
    kept = await api.run(await api.ready(q=GLASS))
    world.gate = asyncio.Event()
    job = await api.ready(pick={"id": HOTEL})
    await api.start(job)
    again = create_app(settings, world.transport(), pangram.client)  # a second process on the same database
    async with again.router.lifespan_context(again), httpx.AsyncClient(transport=httpx.ASGITransport(again), base_url="http://test") as client:
        found = (await client.get(f"/api/job/{job['job_id']}")).json()
        assert found["stage"] == "error" and "restarted" in found["error"]
        assert (await client.get(f"/api/result/{GLASS}")).json() == kept["result"]


async def test_cited_reviews_are_found_on_any_page_of_the_public_brief(api):
    await api.run(await api.ready(pick={"id": HOTEL}))
    oldest = (await api.get(f"/api/result/{HOTEL}/reviews", sort="oldest", page_size=2)).json()["results"]
    first_page = (await api.get(f"/api/result/{HOTEL}/reviews")).json()["results"]
    ids = [r["id"] for r in oldest]
    assert not set(ids) & {r["id"] for r in first_page}  # far past page 1
    found = (await api.get(f"/api/result/{HOTEL}/reviews", ids=",".join([*ids, ids[0], "google:not-here", ""]))).json()
    assert found["total"] == 2 and {r["id"] for r in found["results"]} == set(ids)


async def test_cited_reviews_of_a_private_run_come_from_that_run(api):
    done = await api.run(await api.ready(pick={"id": HOTEL}), visit_purpose="a weekend stay")
    cited = done["focused_brief"]["problems_to_watch"][0]["supporting_review_ids"]
    found = (await api.get(f"/api/result/{HOTEL}/reviews", ids=",".join(cited), job=done["job_id"])).json()
    assert {r["id"] for r in found["results"]} == set(cited)
    assert (await api.get(f"/api/result/{HOTEL}/reviews", ids=",".join(cited), job="another-job")).status_code == 404


async def test_a_list_of_ids_is_bounded(api):
    await api.run(await api.ready(pick={"id": HOTEL}))
    fifty = ",".join(f"google:{n}" for n in range(50))
    assert (await api.get(f"/api/result/{HOTEL}/reviews", ids=fifty)).status_code == 200
    for bad in (fifty + ",google:50", "x" * 2_001, "y" * 121, ",", ""):
        assert (await api.get(f"/api/result/{HOTEL}/reviews", ids=bad)).status_code == 422


async def test_the_directory_lists_the_cities_and_categories_a_visitor_can_choose(api):
    assert (await api.get("/api/directory")).json()["facets"] == {"cities": [], "categories": []}
    for ident in (HOTEL, GLASS):
        await api.run(await api.ready(q=ident))
    everything = (await api.get("/api/directory")).json()
    assert everything["facets"]["categories"] == sorted({x["category"] for x in everything["results"]})
    # choices stay whole while a filter hides the other briefs, or a visitor could never switch from one city to the next
    assert (await api.get("/api/directory", category="hotel", page_size=1)).json()["facets"] == everything["facets"]


async def test_filtered_reviews_are_the_judged_ones_that_are_not_genuine(api):
    await api.run(await api.ready(pick={"id": HOTEL}))
    url = f"/api/result/{HOTEL}/reviews"
    totals = {v: (await api.get(url, verdict=v)).json()["total"] for v in ("genuine", "filtered", "unscored")}
    assert totals["filtered"] > 0 and sum(totals.values()) == (await api.get(url)).json()["total"]
    shown = (await api.get(url, verdict="filtered", page_size=100)).json()["results"]
    assert not {r["verdict"] for r in shown} & {"genuine_detailed", "genuine_brief", "unscored"}
