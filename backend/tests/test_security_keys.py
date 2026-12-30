import logging

import httpx
import pytest

from hamsa_backend.errors import UserError
from hamsa_backend.jobs import check_key

from .fakes import HOTEL

SECRETS = {name: f"SENTINEL-{name}-key" for name in ("jev", "gemini", "grok", "openai", "claude", "pangram")}


def assert_clean(tmp_path, caplog, *texts):
    for f in tmp_path.rglob("*"):
        if f.is_file():
            assert b"SENTINEL" not in f.read_bytes(), f.name
    assert "SENTINEL" not in caplog.text and not any("SENTINEL" in t for t in texts)


@pytest.mark.parametrize("judge,writer", [("jev", "grok"), ("gemini", "claude"), ("jev", "openai"), ("gemini", "gemini")])
async def test_no_key_is_left_anywhere_after_a_run(api, tmp_path, caplog, judge, writer):
    caplog.set_level(logging.DEBUG)
    job = await api.ready(pick={"id": HOTEL})
    started = await api.start(job, keys=SECRETS, system1_provider=judge, gemini_tier="paid", verdict_provider=writer, use_pangram=True)
    done = await api.wait(job["job_id"], "done", "error")
    assert done["stage"] == "done"
    refocus = await api.post(f"/api/result/{HOTEL}/refocus", {"visit_purpose": "a wedding", "verdict_provider": writer, "keys": SECRETS})
    stream = await api.get(f"/api/job/{job['job_id']}/events")
    everything = [started.text, str(done), refocus.text, stream.text, (await api.get(f"/api/result/{HOTEL}")).text, (await api.get(f"/api/result/{HOTEL}/reviews")).text]
    assert_clean(tmp_path, caplog, *everything)


async def test_an_upstream_error_that_quotes_the_key_is_not_passed_on(api, world, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    job = await api.ready(pick={"id": HOTEL})
    refused = await api.start(job, keys={**SECRETS, "grok": "wrong-SENTINEL"})
    assert refused.status_code == 400 and "Grok key was not accepted" in refused.text
    world.fail["api.x.ai"] = 400  # accepts the key, then fails the brief while quoting it
    done = await api.run(job, keys=SECRETS)
    assert done["stage"] == "error"
    balance = await api.post("/api/pangram/balance", {"key": "wrong-SENTINEL"})
    assert balance.status_code == 502
    assert_clean(tmp_path, caplog, refused.text, str(done), balance.text)


@pytest.mark.parametrize("body", [
    {"job": {"x": "SENTINEL"}, "sources": "SENTINEL", "keys": {"grok": ["SENTINEL"]}}, {"keys": "SENTINEL"}, {"job": "x", "sources": [{"source": "SENTINEL", "id": "1"}], "keys": SECRETS}])
async def test_a_malformed_request_is_not_echoed(api, tmp_path, caplog, body):
    r = await api.post("/api/analyze", body)
    assert r.status_code == 422 and r.json()["fields"]
    assert_clean(tmp_path, caplog, r.text)


async def test_broken_json_is_not_echoed(api):
    r = await api.http.post("/api/analyze", content='{"keys": {"grok": "SENTINEL', headers={"content-type": "application/json"})
    assert r.status_code == 422 and "SENTINEL" not in r.text


@pytest.mark.parametrize("bad", ["SENTINEL\nx", "SENTINEL x", "SENTINEL\u2026"])
async def test_a_key_that_cannot_be_a_header_is_refused_without_quoting_it(api, bad):
    job = await api.ready(pick={"id": HOTEL})
    r = await api.start(job, keys={**SECRETS, "grok": bad})
    assert r.status_code == 400 and "Paste it again" in r.text and "SENTINEL" not in r.text


async def test_an_unexpected_crash_says_nothing_about_the_request(api, app, monkeypatch, tmp_path, caplog):
    async def boom(*_, **__):
        raise RuntimeError("Bearer SENTINEL")

    monkeypatch.setattr(app.state.reader, "histories", boom)
    done = await api.run(await api.ready(pick={"id": HOTEL}), keys=SECRETS)
    assert done["stage"] == "error" and "Something went wrong" in done["error"]
    assert "RuntimeError" in caplog.text
    assert_clean(tmp_path, caplog, str(done))


async def test_missing_keys_are_named(api):
    job = await api.ready(pick={"id": HOTEL})
    assert "Add your Jev key" in (await api.start(job, keys={"grok": "k"})).text
    assert "Add your Pangram key" in (await api.start(job, keys={"grok": "k", "jev": "k"}, use_pangram=True)).text


async def test_an_openai_key_that_may_not_list_models_can_still_write(api, world):
    world.models_status = 403
    job = await api.ready(pick={"id": HOTEL})
    assert (await api.start(job, verdict_provider="openai")).status_code == 400  # Jev's own 403 still stops the run
    async with httpx.AsyncClient(transport=world.transport()) as client:
        await check_key(client, "openai", "k", 0)
        with pytest.raises(UserError):
            await check_key(client, "openai", "wrong", 0)
