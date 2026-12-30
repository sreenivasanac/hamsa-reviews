import asyncio

import httpx
import pytest

from hamsa_backend.app import create_app
from hamsa_backend.config import Settings
from hamsa_backend.db import Store
from hamsa_backend.inputs import Finder
from hamsa_backend.sources import Reader, Upstream

from .fakes import PangramAccount, World


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, treg_token="server-treg-token", places_key="server-places-key", retry_base_seconds=0, pangram_poll_seconds=0)


@pytest.fixture
def world():
    w = World()
    yield w
    assert w.violations == []


@pytest.fixture
def pangram():
    return PangramAccount()


@pytest.fixture
def store(settings):
    s = Store(settings.database)
    yield s
    s.close()


@pytest.fixture
async def up(world, store, settings):
    async with httpx.AsyncClient(transport=world.transport()) as client:
        yield Upstream(client, store, settings)


@pytest.fixture
def reader(up):
    return Reader(up)


@pytest.fixture
def finder(up, reader, store):
    return Finder(up, reader, store)


@pytest.fixture
async def app(world, settings, pangram):
    made = create_app(settings, world.transport(), pangram.client)
    async with made.router.lifespan_context(made):
        yield made


@pytest.fixture
async def api(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        yield Api(client)


class Api:
    """The steps most API tests share."""

    keys = {"jev": "jev-key", "gemini": "gemini-key", "grok": "grok-key", "openai": "openai-key", "claude": "claude-key", "pangram": "pangram-key"}

    def __init__(self, client):
        self.http = client

    async def get(self, path, **params):
        return await self.http.get(path, params=params)

    async def post(self, path, body):
        return await self.http.post(path, json=body)

    async def wait(self, job_id, *stages):
        for _ in range(2000):
            job = (await self.get(f"/api/job/{job_id}")).json()
            if job["stage"] in stages:
                return job
            await asyncio.sleep(0.005)
        raise AssertionError(f"job stayed {job['stage']}: {job['label']}")

    async def ready(self, **request):
        made = await self.post("/api/place", request)
        assert made.status_code == 200, made.text
        return await self.wait(made.json()["job_id"], "ready")

    async def start(self, job, **options):
        chosen = [{"source": e["source"], "id": e["id"]} for e in job["sources"] if e["selected"]]
        return await self.post("/api/analyze", {"job": job["job_id"], "sources": chosen, "keys": self.keys, "per_site": 100, **options})

    async def run(self, job, **options):
        started = await self.start(job, **options)
        assert started.status_code == 200, started.text
        return await self.wait(job["job_id"], "done", "error")
