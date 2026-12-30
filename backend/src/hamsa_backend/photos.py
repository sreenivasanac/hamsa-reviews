"""Review thumbnails, copied to disk while a run fetches them: Google's `grass-cs` photo links stop working within weeks."""
from __future__ import annotations

import asyncio
import hashlib
import weakref
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx

from . import config as c
from .db import Store
from .errors import UserError


def photo_id_for(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


def check_photo_url(url: str) -> str:
    """The url, if it is a review site's own image host. Anything else could point at an internal address."""
    try:
        parts = urlsplit(url)
        allowed = parts.scheme == "https" and parts.hostname in c.PHOTO_HOSTS and not parts.port and not parts.username
    except ValueError:  # a malformed host or port
        allowed = False
    if not allowed:
        raise UserError("That photo is not on a supported review site.")
    return url


class PhotoCache:
    def __init__(self, store: Store, client: httpx.AsyncClient, folder: Path) -> None:
        self.store, self.client, self.folder = store, client, folder
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        folder.mkdir(parents=True, exist_ok=True)

    def open(self, photo_id: str) -> tuple[Path, str] | None:
        row = self.store.get_photo(photo_id)
        path = self.folder / row["local_path"] if row else None
        return (path, row["mime_type"]) if path and path.is_file() else None

    async def fetch(self, url: str, place_key: str, review_id: str) -> str | None:
        """Cache one thumbnail and return its id, or None when the site no longer serves a usable image."""
        photo_id = photo_id_for(check_photo_url(url))
        lock = self._locks.get(photo_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[photo_id] = lock
        async with lock:
            if self.open(photo_id):
                return photo_id
            data, mime = await self._download(url)
            ok = bool(data)
            name = f"{photo_id}.{c.PHOTO_MIME[mime]}" if ok else None
            if ok:
                await anyio.Path(self.folder / name).write_bytes(data)
            self.store.save_photo({
                "photo_id": photo_id, "place_key": place_key, "review_id": review_id, "source_url": url, "local_path": name,
                "mime_type": mime if ok else None, "byte_size": len(data), "status": "cached" if ok else "failed",
                "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            })
            return photo_id if ok else None

    async def _download(self, url: str) -> tuple[bytes, str]:
        """(bytes, mime), or empty bytes for a refusal, a redirect, a non-image or an oversized file."""
        try:
            async with self.client.stream("GET", url, timeout=15, follow_redirects=False) as r:
                mime = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if r.status_code != 200 or mime not in c.PHOTO_MIME:
                    return b"", ""
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > c.MAX_PHOTO_BYTES:
                        return b"", ""
                return data, mime
        except httpx.TransportError:
            return b"", ""

    async def cache_reviews(self, place_key: str, reviews: list[dict[str, Any]], progress: Callable[[int, int], None]) -> int:
        """Replace each review's photo urls with `{"photo_id": id or None}`. Returns how many could not be copied."""
        todo = [(r, i, url) for r in reviews for i, url in enumerate(r["photos"][:c.PHOTOS_PER_REVIEW])][:c.PHOTOS_PER_RUN]
        for r in reviews:
            r["photos"] = [{"photo_id": None} for _ in r["photos"]]
        gate, done, missed = anyio.CapacityLimiter(c.PHOTO_WORKERS), 0, 0

        async def one(r: dict[str, Any], i: int, url: str) -> None:
            nonlocal done, missed
            async with gate:
                try:
                    r["photos"][i]["photo_id"] = await self.fetch(url, place_key, r["id"])
                except UserError:  # a host that is not on the allowlist
                    pass
                missed += r["photos"][i]["photo_id"] is None
                done += 1
                progress(done, len(todo))

        async with anyio.create_task_group() as group:
            for item in todo:
                group.start_soon(one, *item)
        return missed
