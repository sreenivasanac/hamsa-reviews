"""The real server over a faked outside world, for trying it end to end at no cost. From backend/:

    uv run uvicorn tests.fake_app:app --port 18040

Data goes to a new temporary folder, or to HAMSA_FAKE_DATA_DIR to survive a restart. No live key is read and every host
that is not faked is refused. /fake/photos/{status} changes what the photo hosts answer; /fake/hold makes the next brief
wait for ever, so that a run can be interrupted.
"""
import asyncio
import os
import tempfile
from pathlib import Path

from hamsa_backend.app import create_app
from hamsa_backend.config import Settings

from .fakes import PangramAccount, World

world = World()
data_dir = Path(os.environ.get("HAMSA_FAKE_DATA_DIR") or tempfile.mkdtemp(prefix="hamsa-fake-"))
app = create_app(Settings(data_dir=data_dir, treg_token="fake-token", places_key="fake-key", retry_base_seconds=0.01, pangram_poll_seconds=0.1),
                 world.transport(), PangramAccount().client)


@app.get("/fake/photos/{status}")
async def photos(status: int):
    world.photos_status = status
    return {"photos_status": status}


@app.get("/fake/hold")
async def hold():
    world.gate = asyncio.Event()
    return {"holding": True}


@app.get("/fake/violations")
async def violations():
    return world.violations
