"""What a private run gives its own visitor, for how long, and which counts a report shows."""
import asyncio
import time

from hamsa_backend import config as c
from hamsa_backend.forensics import build_evidence

from .fakes import HOTEL
from .helpers import NOW, review, scored


async def test_a_private_run_and_its_evidence_expire_when_promised(api, app):
    done = await api.run(await api.ready(pick={"id": HOTEL}), visit_purpose="a wedding")
    address = f"/api/job/{done['job_id']}"
    evidence = {"job": done["job_id"]}
    assert (await api.get(address)).json()["focused_brief"]
    assert (await api.get(f"/api/result/{HOTEL}/reviews", **evidence)).status_code == 200

    app.state.jobs.jobs[done["job_id"]].row["created_at"] -= c.JOB_TTL_SECONDS + 60
    with app.state.store.write() as db:
        db.execute("UPDATE jobs SET created_at = created_at - ?", (c.JOB_TTL_SECONDS + 60,))
        db.execute("UPDATE focused_runs SET created_at = created_at - ?", (c.JOB_TTL_SECONDS + 60,))
    assert (await api.get(address)).status_code == 404
    assert (await api.get(f"{address}/events")).status_code == 404
    assert (await api.get(f"/api/result/{HOTEL}/reviews", **evidence)).status_code == 404
    assert (await api.post("/api/estimate", {"place_key": HOTEL, **evidence})).status_code == 404


async def test_the_promised_hours_start_when_the_run_ends_and_never_cut_it_short(api, app, world):
    world.gate = asyncio.Event()
    job = await api.ready(pick={"id": HOTEL})
    await api.start(job, visit_purpose="a wedding")
    live = app.state.jobs.get(job["job_id"])
    live.row["created_at"] = time.time() - c.JOB_TTL_SECONDS - 60  # a long set-up, or a slow free key
    assert (await api.get(f"/api/job/{job['job_id']}")).json()["stage"] == "working"
    world.gate.set()
    assert (await api.wait(job["job_id"], "done"))["focused_brief"]


async def test_a_private_run_brings_its_own_numbers_and_charts(api):
    done = await api.run(await api.ready(pick={"id": HOTEL}), visit_purpose="a wedding")
    report = done["focused_report"]
    assert done["result"] is None and set(report) == {"sources", "numbers", "evidence", "reddit", "warnings"}
    assert report["evidence"]["timeline_weekly"] and report["numbers"]["judge_model"] == "jev-1.16.0"
    assert {s["source"] for s in report["sources"]} == {"google", "yelp", "tripadvisor"}
    public = await api.run(await api.ready(pick={"id": HOTEL}))
    assert public["focused_report"] is None


async def test_the_headline_counts_are_those_of_the_lists_they_open(api):
    result = (await api.run(await api.ready(pick={"id": HOTEL})))["result"]
    totals = [(await api.get(f"/api/result/{HOTEL}/reviews", **f)).json()["total"] for f in ({}, {"verdict": "filtered"})]
    assert [result["numbers"]["read_total"], result["numbers"]["filtered_total"]] == totals
    assert result["numbers"]["targeted_low_star_reviews_read"] > 0
    assert totals[0] == result["numbers"]["reviews_total"] + result["numbers"]["targeted_low_star_reviews_read"]


def test_a_week_does_not_count_an_unjudged_review_as_filtered():
    rows = [scored(review(1)), scored(review(2), "generic"), {**scored(review(3), "unscored"), "scores": None}]
    _, evidence = build_evidence(rows, {}, {}, NOW)
    assert [(w["reviews"], w["genuine"], w["filtered"]) for w in evidence["timeline_weekly"]] == [(3, 1, 1)]


def test_every_judged_review_can_be_listed(store):
    store.save_focused_run("j", "P", [scored(review(1)), scored(review(2), "generic"), {**scored(review(3), "unscored"), "scores": None}],
                           {"place": {}, "sources": [], "reddit": []})
    assert store.list_reviews("P", "j", verdict="judged")["total"] == 2


async def test_a_reddit_search_that_failed_is_not_reported_as_empty(api, world):
    world.fail["crawl4ai.reddit.search.posts"] = 502
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    assert done["stage"] == "done" and done["result"]["reddit"] is None
    assert "Reddit could not be searched for this brief." in done["result"]["warnings"]
    again = await api.post(f"/api/result/{HOTEL}/refocus", {"visit_purpose": "a wedding", "keys": api.keys})
    assert again.status_code == 200
