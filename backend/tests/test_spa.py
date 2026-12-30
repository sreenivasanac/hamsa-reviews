"""The built frontend, served by the same process without ever hiding an API error or the fake server's control routes."""
import importlib
from dataclasses import replace

import httpx
import pytest

from hamsa_backend.app import create_app
from hamsa_backend.config import Settings

from . import fake_app
from .conftest import Api
from .fakes import HOTEL, PLACES

INDEX = ('<!doctype html><html><head><title>Hamsa Reviews</title>\n<!--meta--><meta name="description" content="default"><!--/meta-->\n'
         '</head><body><div id="root"></div></body></html>')


@pytest.fixture
def settings(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX)
    (dist / "assets" / "app-abc123.js").write_text("console.log(1)")
    (dist / "robots.txt").write_text("User-agent: *")
    (tmp_path / "secret.txt").write_text("outside the build")
    return Settings(data_dir=tmp_path / "data", frontend_dist=dist, treg_token="server-treg-token", places_key="server-places-key",
                    retry_base_seconds=0, pangram_poll_seconds=0)


async def test_home_is_the_app_and_is_never_cached(api):
    r = await api.get("/")
    assert r.status_code == 200 and '<div id="root">' in r.text
    assert r.headers["cache-control"] == "no-cache, no-transform"
    assert 'property="og:title"' in r.text and 'name="twitter:card"' in r.text and '<link rel="canonical" href="https://reviews.pragnyalabs.com/">' in r.text
    assert r.headers["x-frame-options"] == "DENY"


async def test_built_files_are_cached_for_ever_and_root_files_for_a_day(api):
    asset = await api.get("/assets/app-abc123.js")
    assert asset.status_code == 200 and asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    robots = await api.get("/robots.txt")
    assert robots.text == "User-agent: *" and robots.headers["cache-control"] == "public, max-age=86400"


@pytest.mark.parametrize("path", ["/api/does-not-exist", "/api", "/assets/gone.js", "/fake/none"])
async def test_a_missing_endpoint_or_file_is_a_json_404_not_the_app(api, path):
    r = await api.get(path)
    assert r.status_code == 404 and r.json() == {"error": "Not found."}
    assert "immutable" not in r.headers["cache-control"]


@pytest.mark.parametrize("path", ["/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"])
async def test_nothing_outside_the_build_is_served(api, path):
    assert "outside the build" not in (await api.get(path)).text


async def test_a_post_to_an_unknown_page_is_not_the_app(api):
    r = await api.post("/nowhere", {})
    assert r.status_code == 404 and r.json() == {"error": "Not found."}


async def test_head_is_answered_like_get(api):
    r = await api.http.head("/")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache, no-transform"


async def test_a_stored_brief_describes_itself_and_escapes_its_name(api, world):
    world.brief = {"summary": 'Good "stays" <script>alert(1)</script>'}
    assert (await api.run(await api.ready(pick={"id": HOTEL})))["stage"] == "done"
    r = await api.get(f"/brief/{HOTEL}")
    assert r.status_code == 200
    name = PLACES[HOTEL]["name"]
    assert f"<title>{name}: Proceed with precautions, 3.7 stars | Hamsa Reviews</title>" in r.text
    assert f'<link rel="canonical" href="https://reviews.pragnyalabs.com/brief/{HOTEL}">' in r.text
    assert "<script>alert(1)" not in r.text and "&lt;script&gt;alert(1)" in r.text
    assert r.text.count("<title>") == 1 and 'content="default"' not in r.text
    assert "noindex" not in r.text


async def test_an_unknown_brief_is_a_404_that_still_opens_the_app(api):
    r = await api.get("/brief/ChIJnobodyhome01")
    assert r.status_code == 404 and '<div id="root">' in r.text and '<meta name="robots" content="noindex">' in r.text


async def test_a_run_page_is_never_indexed(api):
    r = await api.get("/run/some-job-id")
    assert r.status_code == 200 and '<meta name="robots" content="noindex">' in r.text and "some-job-id" not in r.text


async def test_api_answers_stay_uncached_and_photos_and_streams_keep_their_own_rule(api):
    assert (await api.get("/api/health")).headers["cache-control"] == "no-store"
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    assert (await api.get(f"/api/job/{done['job_id']}/events")).headers["cache-control"] == "no-cache"
    photo = done["result"]["brief"]["genuine_photo_strip"][0]["photo_id"]
    assert (await api.get(f"/api/photos/{photo}")).headers["cache-control"] == "public, max-age=86400"


async def test_the_fake_servers_control_routes_are_not_shadowed(settings, monkeypatch):
    """tests/fake_app.py adds /fake/* after create_app(); a catch-all route inside it would hide them."""
    monkeypatch.setenv("HAMSA_FAKE_DATA_DIR", str(settings.data_dir))
    fake = importlib.reload(fake_app)
    async with fake.app.router.lifespan_context(fake.app), httpx.AsyncClient(transport=httpx.ASGITransport(fake.app), base_url="http://test") as client:
        fake.app.state.settings = replace(fake.app.state.settings, frontend_dist=settings.frontend_dist)
        assert '<div id="root">' in (await client.get("/")).text
        assert (await client.get("/fake/violations")).json() == []
        assert (await client.get("/fake/photos/403")).json() == {"photos_status": 403} and fake.world.photos_status == 403


async def test_without_a_build_the_api_still_works(tmp_path, world, pangram):
    made = create_app(Settings(data_dir=tmp_path, frontend_dist=tmp_path / "missing"), world.transport(), pangram.client)
    async with made.router.lifespan_context(made), httpx.AsyncClient(transport=httpx.ASGITransport(made), base_url="http://test") as client:
        api = Api(client)
        assert (await api.get("/")).status_code == 404 and (await api.get("/api/health")).status_code == 200
