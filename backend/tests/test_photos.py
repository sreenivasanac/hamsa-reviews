import struct
import zlib

import httpx
import pytest

from hamsa_backend.errors import UserError
from hamsa_backend.photos import PhotoCache, check_photo_url, photo_id_for

from .fakes import HOTEL, PNG

URL = "https://lh3.googleusercontent.com/grass-cs/abc=k-no"


def pixels(png):
    """The decompressed image data of a PNG; fails on anything that is not a well-formed one."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, at = [], 8
    while at < len(png):
        size = struct.unpack(">I", png[at:at + 4])[0]
        kind, data = png[at + 4:at + 8], png[at + 8:at + 8 + size]
        assert struct.unpack(">I", png[at + 8 + size:at + 12 + size])[0] == zlib.crc32(kind + data)
        chunks.append((kind, data))
        at += 12 + size
    assert chunks[0][0] == b"IHDR" and chunks[-1][0] == b"IEND"
    return zlib.decompress(b"".join(d for k, d in chunks if k == b"IDAT"))


def cache(store, tmp_path, answer):
    return PhotoCache(store, httpx.AsyncClient(transport=httpx.MockTransport(answer)), tmp_path / "photos")


async def test_a_cached_photo_outlives_its_link(api, world):
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    photo = done["result"]["brief"]["genuine_photo_strip"][0]["photo_id"]
    world.photos_status = 403
    sent = len(world.requests)
    r = await api.get(f"/api/photos/{photo}")
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, PNG, "image/png")
    assert pixels(r.content) == b"\x00\x80"
    assert r.headers["cache-control"] == "public, max-age=86400" and r.headers["x-content-type-options"] == "nosniff"
    assert len(world.requests) == sent


async def test_unknown_and_malformed_photo_ids(api):
    assert (await api.get(f"/api/photos/{'0' * 32}")).status_code == 404
    assert (await api.get("/api/photos/..%2Fhamsa.db")).status_code in (404, 422)


@pytest.mark.parametrize("url", [
    "https://evil.example/x.png", "http://lh3.googleusercontent.com/x", "https://lh3.googleusercontent.com.evil.example/x", "https://127.0.0.1/x",
    "https://lh3.googleusercontent.com:8443/x", "https://user@lh3.googleusercontent.com/x", "https://lh3.googleusercontent.com:bad/x", "https://[bad/x", "file:///etc/passwd", "https://169.254.169.254/latest"])
def test_only_review_site_image_hosts(url):
    with pytest.raises(UserError) as e:
        check_photo_url(url)
    assert e.value.status == 400


@pytest.mark.parametrize("answer", [
    httpx.Response(403), httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
    httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"}),
    httpx.Response(200, content=b"0" * 5_000_001, headers={"content-type": "image/png"}),
    httpx.Response(302, headers={"location": "http://169.254.169.254/"})])
async def test_unusable_answers_are_not_stored(store, tmp_path, answer):
    asked = []
    photos = cache(store, tmp_path, lambda r: asked.append(r) or answer)
    assert await photos.fetch(URL, "P", "google:1") is None
    assert photos.open(photo_id_for(URL)) is None
    assert len(asked) == 1  # a redirect is not followed
    assert list((tmp_path / "photos").iterdir()) == []


async def test_missed_photos_are_counted(store, tmp_path):
    photos = cache(store, tmp_path, lambda r: httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    r = {"id": "google:1", "photos": [URL, "https://evil.example/x.png"]}
    assert await photos.cache_reviews("P", [r], lambda d, t: None) == 1
    assert r["photos"] == [{"photo_id": photo_id_for(URL)}, {"photo_id": None}]


async def test_concurrent_fetches_do_not_overwrite_cached_photo(store, tmp_path):
    import asyncio
    calls = 0

    async def answer(req):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"}) if calls == 1 else httpx.Response(404)

    photos = PhotoCache(store, httpx.AsyncClient(transport=httpx.MockTransport(answer)), tmp_path / "photos")
    first, second = await asyncio.gather(photos.fetch(URL, "P", "google:1"), photos.fetch(URL, "P", "google:2"))
    pid = photo_id_for(URL)
    assert (first, second, calls) == (pid, pid, 1)
    assert photos.open(pid) is not None
