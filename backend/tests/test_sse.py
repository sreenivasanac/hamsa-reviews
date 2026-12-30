import asyncio
import json

from .fakes import HOTEL


def parse(text):
    """[(event, data)] of a raw event stream; comments are skipped."""
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in fields:
            out.append((fields["event"], json.loads(fields["data"])))
    return out


async def test_a_run_is_told_from_start_to_finish(api, app, world):
    world.fail["litescrape.tripadvisor.business.reviews"] = 502
    world.gate = asyncio.Event()  # holds the run at its last step until the stream is open
    job = await api.ready(pick={"id": HOTEL})
    await api.start(job)
    reading = asyncio.create_task(api.get(f"/api/job/{job['job_id']}/events"))
    live = app.state.jobs.get(job["job_id"])
    while not live.listeners:
        await asyncio.sleep(0.001)
    while not world.verdict_requests:
        await asyncio.sleep(0.001)
    world.gate.set()
    r = await reading
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"
    events = parse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "snapshot" and names[-1] == "done" and "progress" in names and "warning" in names
    assert events[0][1]["stage"] == "working" and events[-1][1]["result"]["place_key"] == HOTEL
    labels = list(dict.fromkeys(d["label"] for n, d in events if n == "progress"))
    assert labels[-3:] == ["Judging each review", "Reading Reddit", "Writing the brief"]
    assert live.listeners == set()


async def test_matching_reports_each_site(api, app, world):
    job = (await api.post("/api/place", {"pick": {"id": HOTEL}})).json()
    assert job["stage"] == "matching" and job["searching"] == ["tripadvisor", "yelp"]
    stream = app.state.jobs.events(app.state.jobs.get(job["job_id"]))
    seen = []
    async for name, data in stream:
        seen.append(name)
        if data["stage"] == "ready":
            break
    await stream.aclose()
    assert seen[0] == "snapshot" and set(seen[1:]) <= {"sources_updated"}
    assert app.state.jobs.get(job["job_id"]).listeners == set()


async def test_a_finished_job_answers_and_closes(api):
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    assert [n for n, _ in parse((await api.get(f"/api/job/{done['job_id']}/events")).text)] == ["snapshot", "done"]


async def test_an_unknown_job_is_a_404_not_a_stream(api):
    assert (await api.get("/api/job/nope/events")).status_code == 404


async def test_a_slow_listener_loses_progress_but_not_the_ending(app, api):
    job = await api.ready(pick={"id": HOTEL})
    live = app.state.jobs.get(job["job_id"])
    stream = app.state.jobs.events(live)
    await anext(stream)
    for n in range(1000):
        live.progress(n, 1000)
    live.publish("done", {})
    seen = [name async for name, _ in stream]
    assert len(seen) == 256 and seen[-1] == "done"


async def test_a_quiet_stream_is_kept_alive(api, app, world, monkeypatch):
    """Cloudflare drops a stream that is silent for 100 seconds, and writing a brief can take longer than that."""
    monkeypatch.setattr("fastapi.routing._PING_INTERVAL", 0.05)
    world.gate = asyncio.Event()
    job = await api.ready(pick={"id": HOTEL})
    await api.start(job)
    reading = asyncio.create_task(api.get(f"/api/job/{job['job_id']}/events"))
    async with asyncio.timeout(5):
        while not world.verdict_requests:
            await asyncio.sleep(0.001)
    await asyncio.sleep(0.2)
    world.gate.set()
    assert (await reading).text.count(": ping") >= 2
