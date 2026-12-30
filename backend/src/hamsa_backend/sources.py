"""Review sites behind one shape. Every call goes through treg on the server's token and counts against the daily cap.

A normalised review: {id, source, date, time, stars, title, text, author{name,id,url,avatar,reviews,photos,facts{}},
photos[urls], likes, owner_reply{text,date}|None, link, facts{}, fetch_bucket}. `facts` are the site's own plain facts,
shown to the reader and to the judging model as they are.

A page that fails is an error or a visible warning. It is never read as "no more reviews", and never cached.
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import config as c
from .db import Store
from .errors import DailyCapExceeded, EmptyListing, SourceFetchError
from .forensics import analyse, plain_name
from .net import HttpFailure, request_json

Json = dict[str, Any]
Progress = Callable[[int, int], None]
BAD_SHAPE = (KeyError, TypeError, ValueError, AttributeError, IndexError)
CONTRIBUTOR_ID = re.compile(r"\d{10,32}")
TRUSTSCORE = re.compile(r"([^:]+?) · TrustScore ([\d.]+) from ([\d,]+) reviews")
TRUSTPILOT_MATCHES = re.compile(r"([\d,]+) reviews match")


class Upstream:
    """The server's own paid calls: treg and Google Places, each under its daily cap."""

    def __init__(self, client: httpx.AsyncClient, store: Store, settings: c.Settings) -> None:
        self.client, self.store, self.settings = client, store, settings

    async def treg(self, endpoint: str, *, body: Json | None = None, tries: int = 2, timeout: float = 45, **params: Any) -> Json:
        s = self.settings
        if not s.treg_token:
            raise SourceFetchError("This server is not set up to read reviews yet.")
        headers = {"X-Treg-Token": s.treg_token, **({"X-Treg-Org": s.treg_org} if s.treg_org else {})}
        try:
            answer = await request_json(
                self.client, "GET" if body is None else "POST", f"{c.TREG_URL}/{c.EP[endpoint]}", headers=headers, params=params or None,
                json=body, tries=tries, timeout=timeout, base=s.retry_base_seconds,
                before_try=lambda: self.store.consume_call("treg", s.treg_daily_cap) and None)
        except HttpFailure as e:
            raise SourceFetchError(str(e)) from None
        if not isinstance(answer, dict):
            raise SourceFetchError(f"{endpoint} returned an unexpected answer")
        return answer

    async def places(self, path: str, *, body: Json | None = None, session: str = "", fields: str = "") -> Json | None:
        """One Google Places call, or None without a key, past the daily cap, or when Google fails."""
        s = self.settings
        if not s.places_key:
            return None
        headers = {"X-Goog-Api-Key": s.places_key, **({"X-Goog-FieldMask": fields} if fields else {})}
        if body is not None and session:
            body = {**body, "sessionToken": session}
        try:
            return await request_json(
                self.client, "GET" if body is None else "POST", f"{c.PLACES_URL}/{path}", headers=headers, json=body, tries=2, timeout=10,
                params={"sessionToken": session} if session and body is None else None, base=s.retry_base_seconds,
                before_try=lambda: self.store.consume_call("places", s.places_daily_cap) and None)
        except (HttpFailure, DailyCapExceeded):
            return None


# --- normalising ----------------------------------------------------------------
def _photos(items: Any) -> list[str]:
    urls = [x if isinstance(x, str) else (x.get("thumbnail") or x.get("url") or x.get("image") or x.get("link")) for x in items or []]
    return [u for u in urls if isinstance(u, str) and u.startswith("https://")][:12]


def _review(source: str, rid: Any, time: Any, stars: Any, text: str | None, *, author: Json, title: str | None = None, photos: Any = None,
            likes: Any = 0, reply: tuple[str | None, str | None] = (None, None), link: str | None = None, facts: Json | None = None) -> Json:
    who = {"name": None, "id": None, "url": None, "avatar": None, "reviews": None, "photos": None, "facts": {}, **author}
    return {
        "id": f"{source}:{rid}", "source": source, "date": (time or "")[:10], "time": time, "stars": int(stars or 0), "title": title,
        "text": text, "author": who, "photos": _photos(photos), "likes": int(likes or 0),
        "owner_reply": {"text": reply[0], "date": reply[1]} if reply[0] else None, "link": link, "facts": facts or {}, "fetch_bucket": "recent",
    }


def norm_google(r: Json) -> Json:
    u, reply = r.get("user") or {}, r.get("response") or {}
    return _review(
        "google", r["review_id"], r.get("iso_date"), r.get("rating"), r.get("snippet"),
        author={"name": u.get("name"), "id": u.get("contributor_id"), "url": u.get("link"), "avatar": u.get("thumbnail"),
                "reviews": u.get("reviews"), "photos": u.get("photos"), "facts": {"Local Guide": True} if u.get("local_guide") else {}},
        photos=r.get("images"), likes=r.get("likes"), reply=(reply.get("snippet"), reply.get("date")), link=r.get("link"),
        facts={k.replace("_", " "): v for k, v in (r.get("details") or {}).items() if isinstance(v, (str, int, float))})


def norm_yelp(r: Json) -> Json:
    u, reply = r.get("user") or {}, ((r.get("owner_replies") or [None])[0]) or {}
    elite = u.get("elite_year") or u.get("elite")
    return _review(
        "yelp", r["id"], r.get("date"), r.get("rating"), (r.get("comment") or {}).get("text"),
        author={"name": u.get("name"), "id": u.get("user_id"), "url": u.get("link"), "avatar": u.get("thumbnail"),
                "reviews": u.get("reviews"), "photos": u.get("photos"),
                "facts": {k: v for k, v in (("Yelp friends", u.get("friends")), ("Elite", elite), ("From", u.get("address"))) if v}},
        photos=r.get("photos"), likes=(r.get("feedback") or {}).get("useful"),
        reply=(reply.get("comment") or reply.get("text"), (reply.get("date") or "")[:10]), link=r.get("link"))


def norm_yelp_fallback(r: Json) -> Json:
    a = r.get("author") or {}
    a = a if isinstance(a, dict) else {"name": a}
    return _review(
        "yelp", r["review_id"], r.get("date"), r.get("rating"), r.get("text"),
        author={"name": a.get("name"), "url": a.get("url"), "facts": {"From": a["location"]} if a.get("location") else {}},
        likes=(r.get("reactions") or {}).get("helpful"), link=f"https://www.yelp.com/biz/{r.get('business')}")


def norm_tripadvisor(r: Json) -> Json:
    u, trip = r.get("user") or {}, r.get("trip") or {}
    reply = r.get("owner_response") or r.get("management_response") or {}
    facts = {k: v for k, v in (("Trip type", (trip.get("type") or "").title()), ("Visited", (trip.get("date") or "")[:7])) if v}
    facts |= {a["label"]: a["rating"] for a in r.get("additional_ratings") or [] if a.get("label") and a.get("rating")}
    return _review(
        "tripadvisor", r["id"], r.get("published_date"), r.get("rating"), r.get("text"), title=r.get("title"),
        author={"name": u.get("name"), "id": u.get("username"), "url": u.get("link"), "avatar": u.get("thumbnail"),
                "reviews": u.get("contributions"), "facts": {"Verified": True} if u.get("verified") else {}},
        photos=r.get("photos"), likes=r.get("helpful_votes"), reply=(reply.get("text"), (reply.get("published_date") or "")[:10]),
        link=r.get("link"), facts=facts)


def norm_trustpilot(r: Json) -> Json:
    stable = "\n".join(str(r.get(k) or "") for k in ("author", "date", "title", "text"))
    return _review(
        "trustpilot", r.get("review_id") or hashlib.sha256(stable.encode()).hexdigest()[:24], r.get("date"), r.get("rating"), r.get("text"),
        title=r.get("title"), likes=r.get("likes"), link=r.get("url"),
        author={"name": r.get("author"), "reviews": r.get("author_review_count"), "facts": {"From": r["author_country"]} if r.get("author_country") else {}},
        facts={k: v for k, v in (("Verified by Trustpilot", r.get("verified")), ("Date of experience", (r.get("experience_date") or "")[:10])) if v})


# --- reading pages --------------------------------------------------------------
@dataclass
class Page:
    rows: list[Json]
    total: int | None = None
    info: Json = field(default_factory=dict)
    cursor: Any = None  # what the next page needs; None when the site says this was the last


@dataclass
class Listing:
    """What was read of one listing. `exhausted`: the site has no more; `partial`: it stopped answering midway."""

    rows: list[Json]
    info: Json
    exhausted: bool = False
    partial: bool = False


def _dedupe(rows: list[Json]) -> list[Json]:
    return list({r["id"]: r for r in reversed(rows) if r["stars"]}.values())[::-1]


async def _collect(get_page: Callable[[Any, int, int], Awaitable[Page]], target_for: Callable[[int | None], int],
                   progress: Progress = lambda d, t: None, low_only: bool = False) -> Listing:
    """Read pages until the target. `get_page(cursor, rows so far, rows still wanted)`; `target_for(listing total)`."""
    out, cursor, total, target = Listing([], {}), None, None, target_for(None)
    seen = 0
    while True:
        try:
            page = await get_page(cursor, seen, target - seen)
        except (SourceFetchError, DailyCapExceeded, *BAD_SHAPE) as e:
            if not seen:
                raise SourceFetchError("The review page could not be read.") if isinstance(e, BAD_SHAPE) else e
            out.partial = True
            break
        if cursor is None:
            total, out.info = page.total, page.info
            target = target_for(total)
        seen += len(page.rows)
        out.rows += page.rows
        progress(min(seen, target), min(total or target, target))
        if low_only and any(r["stars"] > c.LOW_STAR_MAX for r in page.rows):
            break  # past the low-rated end of the listing
        if not page.rows or page.cursor is None:
            expected = min(target, total or 0)
            if not seen and total != 0:
                raise EmptyListing("The review site sent an empty page.")
            out.partial = not low_only and seen < c.EARLY_END_SHARE * expected
            out.exhausted = not out.partial
            break
        if seen >= target:
            break
        cursor = page.cursor
    out.rows = _dedupe(out.rows)[:target]
    return out


class Reader:
    def __init__(self, up: Upstream) -> None:
        self.up, self.store = up, up.store

    # one page of each site
    def _google(self, ident: str, sort: str) -> Callable:
        key = "place_id" if ident.startswith("ChIJ") else "data_id"

        async def page(cursor: str | None, seen: int, want: int) -> Page:
            size = {"num": c.GOOGLE_NEXT_PAGE, "next_page_token": cursor} if cursor else {"num": min(c.GOOGLE_FIRST_PAGE, want)}
            r = await self.up.treg("google_reviews", **{key: ident}, sort_by=sort, **size)
            info = r.get("place_info") or {}
            return Page([norm_google(x) for x in r["reviews"]], info.get("reviews"),
                        {"name": info.get("title"), "address": info.get("address"), "category": info.get("type"), "rating": info.get("rating"), "reviews": info.get("reviews")},
                        (r.get("pagination") or {}).get("next_page_token"))
        return page

    def _offset(self, endpoint: str, norm: Callable[[Json], Json], page_size: int, **params: Any) -> Callable:
        """Sites that page by offset. The cursor is the next offset."""
        async def page(cursor: int | None, seen: int, want: int) -> Page:
            r = await self.up.treg(endpoint, start=cursor or 0, num=max(1, min(page_size, want)), **params)
            rows, info = [norm(x) for x in r["reviews"]], r.get("search_information") or {}
            total, after = info.get("total_results"), (cursor or 0) + len(rows)
            return Page(rows, total, {"name": info.get("business"), "rating": info.get("rating"), "reviews": total},
                        None if total is not None and after >= total else after)
        return page

    def _trustpilot(self, domain: str) -> Callable:
        async def page(cursor: int | None, seen: int, want: int) -> Page:
            number = cursor or 1
            r = await self.up.treg("trustpilot_reviews", body={"domain": domain, "limit": c.TRUSTPILOT_PAGE_SIZE, "page": number})
            notes = " | ".join((((r.get("data") or {}).get("meta") or {}).get("warnings")) or [])
            head, matches = TRUSTSCORE.search(notes), TRUSTPILOT_MATCHES.search(notes)
            total = int(head[3].replace(",", "")) if head else None
            info = {"name": head[1].strip() if head else domain, "rating": float(head[2]) if head else None, "reviews": total}
            return Page([norm_trustpilot(x) for x in r["rows"]], int(matches[1].replace(",", "")) if matches else total, info,
                        number + 1 if len(r["rows"]) >= c.TRUSTPILOT_PAGE_SIZE else None)
        return page

    async def _yelp_fallback(self, alias: str) -> Listing:
        r = await self.up.treg("yelp_fallback", body={"business": alias})
        try:
            rows = _dedupe([norm_yelp_fallback(x) for x in r["rows"]])
        except BAD_SHAPE:
            rows = []
        if not rows:
            raise SourceFetchError("Yelp sent no reviews.")
        return Listing(rows, {}, partial=True)

    # whole listings
    async def probe(self, entry: Json, size: int = c.PROBE_REVIEWS) -> Json:
        """The first page of a listing: its name and rating, and a sample that sizes the cost estimate."""
        source, ident = entry["source"], entry["id"]
        key = f"probe:{source}:{ident}"
        if hit := self.store.cache_get(key):
            return hit
        if source == "google":
            got = await self._first(self._google(ident, c.GOOGLE_SORT_RECENT), size)
        elif source == "yelp":
            try:
                if entry.get("no_encoded_id"):
                    raise SourceFetchError("no encoded Yelp id")
                got = await self._first(self._offset("yelp_reviews", norm_yelp, c.YELP_PAGE_SIZE, place_id=ident, sortby=c.YELP_SORT_RECENT), size)
            except SourceFetchError:
                if not entry.get("alias"):
                    raise
                got = await self._yelp_fallback(entry["alias"])
        elif source == "tripadvisor":
            got = await self._first(self._offset("tripadvisor_reviews", norm_tripadvisor, c.TRIPADVISOR_PAGE_SIZE, place_id=ident, sort_by=c.TRIPADVISOR_SORT), size)
        else:
            got = await self._first(self._trustpilot(ident), size)
        payload = {"info": got.info, "reviews": got.rows}
        self.store.cache_put(key, payload)
        return payload

    async def _first(self, get_page: Callable, size: int) -> Listing:
        try:
            page = await get_page(None, 0, size)
        except BAD_SHAPE:
            raise SourceFetchError("The review page could not be read.") from None
        if not page.rows and page.total != 0:
            raise EmptyListing("The review site sent an empty page.")
        return Listing(_dedupe(page.rows), page.info)

    async def read(self, entry: Json, cap: int, progress: Progress = lambda d, t: None) -> Json:
        """Reviews of one listing: newest first, plus the lowest-rated ones when the listing is longer than the cap.

        Returns {info, reviews, warnings, blend_applied, complete}. Only complete reads are cached.
        """
        source, ident, label = entry["source"], entry["id"], c.SOURCES[entry["source"]]
        cap = min(cap, c.SOURCE_MAX_REVIEWS.get(source, cap))
        key = f"reviews:{source}:{ident}"
        hit = self.store.cache_get(key)
        if hit and (hit["exhausted"] or hit["cap"] >= cap):
            hit["reviews"] = _trim(hit["reviews"], cap)
            progress(len(hit["reviews"]), len(hit["reviews"]))
            return hit

        warnings: list[str] = []
        recent_page, low_page = {
            "google": lambda: (self._google(ident, c.GOOGLE_SORT_RECENT), self._google(ident, c.GOOGLE_SORT_LOW)),
            "yelp": lambda: tuple(self._offset("yelp_reviews", norm_yelp, c.YELP_PAGE_SIZE, place_id=ident, sortby=s) for s in (c.YELP_SORT_RECENT, c.YELP_SORT_LOW)),
            "tripadvisor": lambda: (self._offset("tripadvisor_reviews", norm_tripadvisor, c.TRIPADVISOR_PAGE_SIZE, place_id=ident, sort_by=c.TRIPADVISOR_SORT), None),
            "trustpilot": lambda: (self._trustpilot(ident), None),
        }[source]()

        def recent_target(total: int | None) -> int:
            blend = low_page and total is not None and total > min(cap, c.BLEND_THRESHOLD_REVIEWS)
            return round(cap * c.RECENCY_SHARE) if blend else cap

        try:
            if entry.get("no_encoded_id"):
                raise SourceFetchError("no encoded Yelp id")
            got = await _collect(recent_page, recent_target, progress)
        except SourceFetchError:
            if source != "yelp" or not entry.get("alias"):
                raise
            got = await self._yelp_fallback(entry["alias"])
            low_page = None
            warnings.append(f"Yelp's full list did not load; showing its {len(got.rows)} newest reviews only.")
        else:
            if got.partial:
                warnings.append(f"{label} stopped answering partway; {len(got.rows)} of its reviews were read.")

        rows, low_ok = got.rows, True
        if low_page and not got.exhausted:
            try:
                low = await _collect(low_page, lambda _: math.floor(cap * c.LOW_STAR_SHARE), low_only=True)
                have = {r["id"] for r in rows}  # a review in both keeps its place in the newest-first sample
                rows = rows + [{**r, "fetch_bucket": "low_star"} for r in low.rows if r["id"] not in have and r["stars"] <= c.LOW_STAR_MAX]
                low_ok = not low.partial
            except (SourceFetchError, DailyCapExceeded):
                low_ok = False
            if not low_ok:
                warnings.append(f"{label} low-star blend unavailable; showing newest reviews only.")
        payload = {
            "info": got.info, "reviews": rows, "warnings": warnings, "cap": cap, "exhausted": got.exhausted,
            "blend_applied": any(r["fetch_bucket"] == "low_star" for r in rows), "complete": low_ok and not got.partial,
        }
        if payload["complete"]:
            self.store.cache_put(key, payload)
        return payload

    # --- reviewers --------------------------------------------------------------
    async def reviewer(self, contributor_id: str, tries: int = 2) -> Json:
        """A Google reviewer's public profile and other reviews; no other site exposes this."""
        key = f"reviewer:google:{contributor_id}"
        if hit := self.store.cache_get(key):
            return hit
        r = await self.up.treg("google_reviewer", tries=tries, timeout=30, contributor_id=contributor_id, limit=c.HISTORY_LIMIT)
        try:
            who = r["contributor"]
            profile = {
                "id": contributor_id, "name": who.get("name"), "avatar": who.get("thumbnail"), "level": who.get("level"),
                "local_guide": who.get("local_guide"), "points": who.get("points"), "contributions": who.get("contributions") or {},
                "reviews": [{
                    "place": (x.get("place_info") or {}).get("title"), "data_id": (x.get("place_info") or {}).get("data_id"),
                    "type": (x.get("place_info") or {}).get("type"), "address": (x.get("place_info") or {}).get("address"),
                    "stars": x.get("rating"), "when": x.get("date"), "iso_date": x.get("iso_date"),
                    "snippet": (x.get("snippet") or "")[:c.SNIPPET_CHARS] or None, "link": x.get("link"),
                } for x in r["reviews"]],
            }
        except BAD_SHAPE:
            raise SourceFetchError("The reviewer page could not be read.") from None
        self.store.cache_put(key, profile)
        return profile

    async def histories(self, place: Json, reviews: list[Json], listings: Json, progress: Progress) -> tuple[dict[str, list[Json]], int]:
        """({reviewer id: their reviews}, how many could not be read) for the reviewers worth a lookup."""
        ids = pick_reviewers(place, reviews, listings)
        gate, out, done = asyncio.Semaphore(c.HISTORY_WORKERS), {}, 0

        async def one(cid: str) -> None:
            nonlocal done
            async with gate:
                try:
                    out[cid] = (await self.reviewer(cid, tries=1))["reviews"]
                except (SourceFetchError, DailyCapExceeded):
                    pass
                done += 1
                progress(done, len(ids))

        await asyncio.gather(*(one(i) for i in ids))
        return out, len(ids) - len(out)

    # --- the same business on other sites ---------------------------------------
    async def find_yelp(self, name: str, location: str, phone: str = "") -> list[Json]:
        r: Json = {}
        for _ in range(2):  # Yelp search sometimes answers with an empty page
            r = await self.up.treg("yelp_search", timeout=40, find_desc=name[:500], find_loc=(location or name)[:500])
            if r.get("organic_results"):
                break
        out = []
        for x in (r.get("organic_results") or [])[:c.CANDIDATE_LIMIT]:
            same = bool(phone) and digits(x.get("phone")) == phone
            out.append(candidate(
                "yelp", x.get("place_id"), x.get("title"), ", ".join(p for p in (x.get("address"), x.get("city"), x.get("state")) if p),
                x, selected=same, why="Same phone number as the Google listing" if same else None, alias=yelp_alias(x.get("link")),
                phone=x.get("phone"), city=x.get("city")))
        out = [x for x in out if x["id"]]
        exact = [x for x in out if x["selected"]]
        return exact[:1] or out  # an exact phone match makes the others noise

    async def find_tripadvisor(self, place: Json) -> list[Json]:
        name, city = place.get("name") or "", place.get("city") or ""
        near = {"lat": place["lat"], "lon": place["lon"]} if place.get("lat") and place.get("lon") else {}
        r = await self.up.treg("tripadvisor_search", timeout=40, q=f"{name} {city}".strip(), num=8, **near)
        out = [candidate("tripadvisor", str(x["place_id"]), x.get("title"), x.get("location"), x) for x in r.get("search_results") or []
               # its search is worldwide: keep listings in the same city as the Google one
               if x.get("type") != "GEO" and x.get("reviews") and city and city.casefold() in (x.get("location") or "").casefold()][:c.CANDIDATE_LIMIT]
        same = [x for x in out if plain_name(x["name"]) == plain_name(name)]
        if len(same) == 1:
            same[0].update(selected=True, why="Same name in the same city")
        return out

    async def find_trustpilot(self, place: Json) -> list[Json]:
        host = host_of(place.get("website"))
        if not host:
            return []
        bare = host.removeprefix("www.")
        for domain in (f"www.{bare}", bare):  # Trustpilot files a company under one of the two
            entry = candidate("trustpilot", domain, domain, f"Company-wide reviews for {bare}", {"link": f"https://www.trustpilot.com/review/{domain}"})
            try:
                info = (await self.probe(entry))["info"]
            except EmptyListing:
                continue
            if info.get("reviews"):
                return [{**entry, "name": info["name"], "rating": info["rating"], "reviews": info["reviews"], "selected": True, "why": "Same website as the Google listing"}]
        return []

    def searchers(self, place: Json, known: set[str]) -> dict[str, Callable[[], Awaitable[list[Json]]]]:
        """One search per site worth reading for this kind of business, minus the sites already `known`."""
        location = place.get("address") or place.get("city") or ""
        found: dict[str, Callable[[], Awaitable[list[Json]]]] = {
            "yelp": lambda: self.find_yelp(place.get("name") or "", location, digits(place.get("phone")))}
        sites = extra_sites(place.get("category"))
        if "tripadvisor" in sites:
            found["tripadvisor"] = lambda: self.find_tripadvisor(place)
        if "trustpilot" in sites:
            found["trustpilot"] = lambda: self.find_trustpilot(place)
        return {k: v for k, v in found.items() if k not in known}

    # --- Reddit -----------------------------------------------------------------
    async def search_reddit(self, place: Json) -> list[Json]:
        name = (place.get("name") or "").replace('"', "")
        r = await self.up.treg("reddit_search", body={"query": f'"{name}" {place.get("city") or ""}'.strip(), "limit": c.REDDIT_SEARCH_LIMIT, "sort": "relevance"})
        if not isinstance(r.get("rows"), list):
            raise SourceFetchError("Reddit sent an unexpected answer.")
        return [{"id": str(x["id"]).removeprefix("t3_"), "title": x.get("title"), "subreddit": x.get("subreddit"), "url": x.get("url"),
                 "date": str(x.get("created") or "")[:10], "body": (x.get("text") or "")[:c.REDDIT_BODY_CHARS] or None, "comments": [],
                 "content_state": "title_only"} for x in r["rows"] if x.get("id") and x.get("title")]

    async def read_reddit_post(self, post: Json) -> Json:
        """The post with its text and top comments. Whatever could not be read stays visibly `title_only`."""
        async def body() -> str | None:
            r = await self.up.treg("reddit_post", post_id=f"t3_{post['id']}")
            found = ((r.get("data") or {}).get("postsInfoByIds") or [None])[0] or {}
            return ((found.get("content") or {}).get("markdown") or "")[:c.REDDIT_BODY_CHARS] or None

        async def comments() -> list[Json]:
            r = await self.up.treg("reddit_comments", body={"url": post["url"] or post["id"], "limit": c.REDDIT_COMMENT_LIMIT, "sort": "top"})
            return [{"text": x["text"][:c.REDDIT_COMMENT_CHARS], "score": x.get("score"), "date": str(x.get("created") or "")[:10]}
                    for x in (r.get("rows") or [])[:c.REDDIT_COMMENT_LIMIT] if x.get("text")]

        text, replies = await asyncio.gather(body(), comments(), return_exceptions=True)
        for problem in (text, replies):
            if isinstance(problem, BaseException) and not isinstance(problem, (SourceFetchError, DailyCapExceeded, *BAD_SHAPE)):
                raise problem
        text = post["body"] if isinstance(text, BaseException) else text or post["body"]
        replies = [] if isinstance(replies, BaseException) else replies
        return {**post, "body": text, "comments": replies, "content_state": "full_text" if text or replies else "title_only"}


# --- plain helpers --------------------------------------------------------------
def digits(phone: str | None) -> str:
    """Last 10 digits of a phone number, for exact comparison between sites; empty when there are fewer."""
    found = "".join(ch for ch in phone or "" if ch.isdigit())[-10:]
    return found if len(found) == 10 else ""


def host_of(url: str | None) -> str:
    return (urlsplit(url if "//" in (url or "") else f"//{url or ''}").hostname or "").lower()


def yelp_alias(link: str | None) -> str | None:
    parts = urlsplit(link or "").path.split("/")
    return parts[2] if len(parts) > 2 and parts[1] == "biz" and parts[2] else None


def candidate(source: str, ident: Any, name: str | None, address: str | None, x: Json, **extra: Any) -> Json:
    return {"source": source, "id": ident, "name": name, "address": address, "rating": x.get("rating"), "reviews": x.get("reviews"),
            "link": x.get("link"), "thumbnail": x.get("thumbnail"), "selected": False, "why": None, **extra}


def extra_sites(category: str | None) -> set[str]:
    words = {w.strip("()&,").casefold() for w in (category or "").replace("/", " ").split()}
    words |= {w.removesuffix("s") for w in words}
    return {site for site, wanted in (("tripadvisor", c.TRIPADVISOR_CATEGORY_WORDS), ("trustpilot", c.TRUSTPILOT_CATEGORY_WORDS)) if words & wanted}


def _trim(rows: list[Json], cap: int) -> list[Json]:
    """A cached longer read cut to the size the visitor asked (and saw a price) for, keeping the blend."""
    low = [r for r in rows if r["fetch_bucket"] == "low_star"][:math.floor(cap * c.LOW_STAR_SHARE)]
    recent = [r for r in rows if r["fetch_bucket"] == "recent"]
    return recent[:cap - len(low)] + low


def pick_reviewers(place: Json, reviews: list[Json], listings: Json) -> list[str]:
    """Google accounts whose history is worth a lookup, by plain timing, star and length facts. It decides nothing
    about a review; it only spends a limited number of lookups where they tell the model most."""
    facts, _ = analyse(place, reviews, {}, listings)
    clustered, short, detailed = [], [], []
    for r in reviews:
        cid, count, f = str(r["author"].get("id") or ""), r["author"].get("reviews"), facts[r["id"]]
        if r["source"] != "google" or not CONTRIBUTOR_ID.fullmatch(cid) or (count is not None and count < 2):
            continue
        if f["reviews_within_10min"] or ((f["week_burst_ratio"] or 0) >= 2 and f["week_review_count"] >= 3):
            clustered.append(cid)
        elif (r["stars"] == 5 and f["word_count"] <= 15) or r["stars"] == 1:
            short.append(cid)
        elif f["word_count"] >= 30:
            detailed.append(cid)
    half, quarter = c.HISTORY_PER_PLACE // 2, c.HISTORY_PER_PLACE // 4
    order = clustered[:half] + short[:quarter] + detailed[:quarter] + clustered[half:] + short[quarter:] + detailed[quarter:]
    return list(dict.fromkeys(order))[:c.HISTORY_PER_PLACE]
