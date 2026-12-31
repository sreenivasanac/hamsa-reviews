"""The built frontend: its files, and index.html with the title and share card of the page that was asked for."""
from __future__ import annotations

import re
from html import escape
from pathlib import Path
from typing import Any

from fastapi.responses import FileResponse, HTMLResponse, Response

from . import config as c

# What index.html carries as its defaults, between two markers; every page gets its own
META_BLOCK = re.compile(r"<title>.*?</title>\s*<!--meta-->.*?<!--/meta-->", re.S)
NOINDEX = '<meta name="robots" content="noindex">'
DESCRIPTION_CHARS = 200


def _file(dist: Path, path: str) -> Path | None:
    """A file of the build, never one outside it."""
    found = (dist / path.lstrip("/")).resolve()
    return found if found.is_relative_to(dist.resolve()) and found.is_file() else None


def _head(path: str, title: str, description: str, extra: str = "") -> str:
    title, description, url = escape(title), escape(description), escape(c.SITE_URL + path)
    return (
        f'<title>{title}</title>\n<meta name="description" content="{description}">\n<link rel="canonical" href="{url}">\n'
        f'<meta property="og:type" content="website">\n<meta property="og:site_name" content="{c.APP_NAME}">\n'
        f'<meta property="og:title" content="{title}">\n<meta property="og:description" content="{description}">\n<meta property="og:url" content="{url}">\n'
        f'<meta property="og:image" content="{c.SITE_URL}/og-default.png">\n<meta property="og:image:width" content="1200">\n'
        f'<meta property="og:image:height" content="630">\n<meta property="og:image:alt" content="{c.APP_NAME}">\n'
        f'<meta name="twitter:card" content="summary_large_image">\n<meta name="twitter:title" content="{title}">\n'
        f'<meta name="twitter:description" content="{description}">\n<meta name="twitter:image" content="{c.SITE_URL}/og-default.png">\n{extra}')


def _private_head(title: str) -> str:
    return f"<title>{title} | {c.APP_NAME}</title>\n{NOINDEX}"


def _brief_head(key: str, result: dict[str, Any]) -> str:
    brief, summary = result["brief"], result["brief"]["summary"]
    rating = "" if brief["verdict_tier"] == "not_enough_evidence" else f", {brief['calibrated_rating']} stars"
    title = f"{result['place'].get('name') or 'Brief'}: {brief['headline_recommendation']}{rating} | {c.APP_NAME}"
    return _head(f"/brief/{key}", title, summary if len(summary) <= DESCRIPTION_CHARS else summary[:DESCRIPTION_CHARS - 1].rstrip() + "…")


def page(dist: Path, path: str, find_brief: Any) -> Response | None:
    """The answer for a path no route knows: a built file, or the app. None when it is neither."""
    if path == "/api" or path.startswith(("/api/", "/fake/")):
        return None
    if found := _file(dist, path):
        hashed = path.startswith("/assets/")
        return FileResponse(found, headers={"Cache-Control": "public, max-age=31536000, immutable" if hashed else "public, max-age=86400"})
    index = _file(dist, "index.html")
    if path.startswith("/assets/") or index is None:
        return None
    status, section, key = 200, *(path.strip("/").split("/", 1) + ["", ""])[:2]
    if section == "brief" and key:
        result = find_brief(key)
        head = _brief_head(key, result) if result else _private_head("No brief yet")
        status = 200 if result else 404  # not a soft 404: the app still opens and offers to make the brief
    elif section == "run":
        head = _private_head("Run")
    elif section:
        head, status = _private_head("Page not found"), 404
    else:
        head = _head("/", c.SITE_TITLE, c.SITE_DESCRIPTION)
    html = META_BLOCK.sub(lambda _: head, index.read_text(encoding="utf-8"), count=1)
    return HTMLResponse(html, status, headers={"Cache-Control": "no-cache, no-transform"})
