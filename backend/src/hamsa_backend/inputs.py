"""What a visitor types, picks or pastes -> one business, its canonical key and its listing on each review site.

Pasted text is only parsed. The one kind of url this module ever requests is a Google Maps link, hop by hop, on
Google's own hosts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpx

from . import config as c
from .db import Store
from .errors import EmptyListing, SourceFetchError, UserError
from .sources import Json, Reader, Upstream, candidate, digits, host_of

PLACE_ID = re.compile(r"ChIJ[A-Za-z0-9_-]{10,200}")
DATA_ID = re.compile(r"0x[0-9a-f]{6,20}:0x[0-9a-f]{6,20}")
YELP_ALIAS = re.compile(r"[\w%-]{2,200}")
YELP_ID = re.compile(r"(?=.*[A-Z0-9_])[A-Za-z0-9_-]{22}")
TRIPADVISOR_ID = re.compile(r"-d(\d{1,16})(?:-|\.|$)")
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{8,36}")
CANNOT_READ = "That link is not one this site can read. Paste a Google Maps, Yelp, Tripadvisor or Trustpilot link, or search by name."


@dataclass(frozen=True)
class Pasted:
    source: str
    id: str  # empty for a Google link that still has to be followed
    link: str | None = None


def safe_key(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)[:200]


def place_key(source: str, ident: str) -> str:
    """The Google id when the business has one, so it is never stored twice; otherwise `<site>_<id>`."""
    return safe_key(ident if source == "google" else f"{source}_{ident}")


def _is_site(host: str, name: str) -> bool:
    head, _, suffix = host.removeprefix("www.").removeprefix("m.").partition(".")
    return head == name and suffix in c.REVIEW_SITE_SUFFIXES


def google_id_in(url: str) -> str | None:
    """The map id (or place id) written inside a full Google Maps url."""
    text = unquote(url)
    if found := DATA_ID.search(text):
        return found[0]
    query = parse_qs(urlsplit(url).query)
    for value in (*query.get("query_place_id", []), *(q.removeprefix("place_id:") for q in query.get("q", []) if q.startswith("place_id:"))):
        if PLACE_ID.fullmatch(value):
            return value
    return None


def parse_pasted(text: str) -> Pasted:
    """Recognise a pasted id, link or domain, without any request."""
    text = text.strip()
    if PLACE_ID.fullmatch(text) or DATA_ID.fullmatch(text):
        return Pasted("google", text)
    if YELP_ID.fullmatch(text):
        return Pasted("yelp", text)
    has_scheme = "://" in text
    try:
        parts = urlsplit(text if has_scheme else f"https://{text}")
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        raise UserError(CANNOT_READ) from None
    if " " in text or parts.scheme not in ("http", "https") or parts.username or port or not DOMAIN.fullmatch(host):
        raise UserError(CANNOT_READ)
    path = parts.path.split("/")
    if host in c.GOOGLE_LINK_HOSTS:
        return Pasted("google", google_id_in(parts.geturl()) or "", parts._replace(scheme="https").geturl())
    if _is_site(host, "yelp") and len(path) > 2 and path[1] == "biz" and YELP_ALIAS.fullmatch(path[2]):
        return Pasted("yelp", path[2], f"https://www.yelp.com/biz/{path[2]}")
    if _is_site(host, "tripadvisor") and (found := TRIPADVISOR_ID.search(parts.path)):
        return Pasted("tripadvisor", found[1], f"https://www.tripadvisor.com{parts.path}")
    on_trustpilot = host == "trustpilot.com" or (host.endswith(".trustpilot.com") and host.count(".") == 2)
    if on_trustpilot and len(path) > 2 and path[1] == "review" and DOMAIN.fullmatch(path[2].lower()):
        return Pasted("trustpilot", path[2].lower(), f"https://www.trustpilot.com/review/{path[2].lower()}")
    if not has_scheme and parts.path in ("", "/") and not on_trustpilot and not any(_is_site(host, s) for s in ("yelp", "tripadvisor")):
        return Pasted("trustpilot", host, f"https://www.trustpilot.com/review/{host}")  # a bare company domain
    raise UserError(CANNOT_READ)


async def follow_google_link(client: httpx.AsyncClient, url: str) -> str:
    """The map id behind a Google Maps short link: at most MAX_REDIRECT_HOPS requests, each checked against the allowlist."""
    for _ in range(c.MAX_REDIRECT_HOPS):
        parts = urlsplit(url)
        if parts.scheme != "https" or (parts.hostname or "").lower() not in c.GOOGLE_LINK_HOSTS or parts.port or parts.username:
            break
        try:
            r = await client.head(url, timeout=10, follow_redirects=False, headers={"User-Agent": "Mozilla/5.0"})
        except httpx.HTTPError:
            raise UserError("Google Maps did not answer just now. Try that link again in a moment.", 502) from None
        if not r.headers.get("location"):
            break
        url = urljoin(url, r.headers["location"])
        if (urlsplit(url).hostname or "").lower() in c.GOOGLE_LINK_HOSTS and (ident := google_id_in(url)):
            return ident
    raise UserError("That Google Maps link does not lead to one business. Open the business on Google Maps, press Share and paste that link.")


def tripadvisor_names(link: str) -> tuple[str, str]:
    """(business, location) as spelled in a Tripadvisor url: ...-Reviews-Hotel_Valencia-San_Jose_California.html"""
    tail = urlsplit(link).path.removesuffix(".html").partition("-Reviews-")[2].split("-")
    tail = [t.replace("_", " ") for t in tail if not re.fullmatch(r"or\d+", t)]
    return tail[0] if tail else "", tail[1] if len(tail) > 1 else ""


class Finder:
    """Search box, place details and the search for one business across sites."""

    def __init__(self, up: Upstream, reader: Reader, store: Store) -> None:
        self.up, self.reader, self.store = up, reader, store

    async def suggest(self, q: str, near: str = "", session: str = "") -> list[Json]:
        """Google's own autocomplete, else a Maps keyword search through treg."""
        q, near = q.strip()[:200], near.strip()[:100]
        if len(q) < 3:
            return []
        session = session if SESSION_TOKEN.fullmatch(session) else ""
        found = await self.up.places("places:autocomplete", body={"input": f"{q} {near}".strip()}, session=session)
        if found is not None:
            places = [s.get("placePrediction") or {} for s in found.get("suggestions") or []]
            return [candidate("google", p["placeId"], p["structuredFormat"]["mainText"]["text"], (p["structuredFormat"].get("secondaryText") or {}).get("text"), {})
                    for p in places if "establishment" in p.get("types", [])][:c.SUGGEST_LIMIT]
        key = f"suggest:{q.casefold()}|{near.casefold()}"
        if (hit := self.store.cache_get(key, c.SUGGEST_CACHE_SECONDS)) is not None:
            return hit
        try:
            r = await self.up.treg("google_search", body={"query": q, "limit": c.SUGGEST_LIMIT, **({"location": near} if near else {})}, timeout=30)
        except SourceFetchError:
            raise UserError("Business search is not answering just now. Try again, or paste a Google Maps link.", 502) from None
        if not isinstance(r.get("rows"), list):
            raise UserError("Business search is not answering just now. Try again, or paste a Google Maps link.", 502)
        out = [{**candidate("google", x["place_id"], x.get("name"), x.get("address"), {"rating": x.get("rating"), "reviews": x.get("review_count"), "link": x.get("url")}),
                "category": x.get("category"), "phone": x.get("phone"), "website": x.get("website"), "lat": x.get("latitude"),
                "lon": x.get("longitude"), "cid": x.get("cid")} for x in r["rows"] if x.get("place_id")]
        self.store.cache_put(key, out)
        for x in out:  # what a picked business is described by if Google Places is still down then
            self.store.cache_put(f"candidate:google:{x['id']}", x)
        return out

    async def details(self, place_id: str, session: str = "") -> Json:
        """Phone, website, city, category and rating of a Google place; empty when Google Places is unavailable."""
        session = session if SESSION_TOKEN.fullmatch(session) else ""
        r = await self.up.places(f"places/{place_id}", session=session, fields=c.PLACES_FIELDS)
        if not r:
            return {}
        at, link = r.get("location") or {}, r.get("googleMapsUri")
        city = next((x.get("longText") for x in r.get("addressComponents") or [] if "locality" in (x.get("types") or [])), None)
        found = {
            "city": city, "name": (r.get("displayName") or {}).get("text"), "address": r.get("formattedAddress"),
            "category": (r.get("primaryTypeDisplayName") or {}).get("text"), "phone": r.get("nationalPhoneNumber"),
            "website": r.get("websiteUri"), "lat": at.get("latitude"), "lon": at.get("longitude"), "link": link,
            "rating": r.get("rating"), "reviews": r.get("userRatingCount"),
            "cid": next(iter(parse_qs(urlsplit(link or "").query).get("cid", [])), None),
        }
        return {k: v for k, v in found.items() if v is not None}

    async def google_matches(self, name: str, location: str) -> list[Json]:
        """Google listings for a name and place, with the phone, website and map number needed to compare them exactly."""
        out = []
        for hit in (await self.suggest(f"{name} {location}".strip()))[:c.CANDIDATE_LIMIT]:
            out.append({**hit, **await self.details(hit["id"])})
        return out

    async def resolve_google(self, ident: str, known: Json, session: str = "") -> tuple[Json, Json]:
        """(place, google source entry) of a Google id. A map id is swapped for the place id when both name the same listing."""
        place = {k: v for k, v in known.items() if v is not None}
        if ident.startswith("ChIJ"):
            searched = self.store.cache_get(f"candidate:google:{ident}") or {}
            place |= {k: searched[k] for k in (*PLACE_FIELDS, "rating", "reviews") if searched.get(k) is not None}
            place |= await self.details(ident, session)
        info: Json = {}
        try:
            info = (await self.reader.probe({"source": "google", "id": ident}))["info"]
        except SourceFetchError:
            if not place.get("name"):
                raise UserError("Google Maps did not return this business just now. Try again in a minute.", 502) from None
        place = {**{k: v for k, v in info.items() if v is not None and k in ("name", "address", "category")}, **place}
        if not ident.startswith("ChIJ"):
            place["data_id"] = ident
            number = str(int(ident.split(":")[1], 16))
            for match in await self.google_matches(place.get("name") or "", place.get("address") or ""):
                if str(match.get("cid")) == number:  # the same map listing, by Google's own number
                    place, ident = {**place, **{k: v for k, v in match.items() if v is not None}, "data_id": ident}, match["id"]
                    break
        place["city"] = place.get("city") or city_of(place.get("address"))
        entry = candidate("google", ident, place.get("name"), place.get("address"),
                          {"rating": info.get("rating") or place.get("rating"), "reviews": info.get("reviews") or place.get("reviews"), "link": place.get("link")},
                          selected=True, why="The listing you picked")
        return clean_place(place), entry

    async def resolve_other(self, pasted: Pasted) -> tuple[Json, list[Json]]:
        """(place as that site describes it, source entries) of a business pasted from Yelp, Tripadvisor or Trustpilot.

        The entries are the pasted listing and its Google candidates; `with_google` applies the candidate that is chosen."""
        place, entry = await {"yelp": self._from_yelp, "tripadvisor": self._from_tripadvisor, "trustpilot": self._from_trustpilot}[pasted.source](pasted)
        entry.update(selected=True, why="The listing you pasted")
        try:
            found = await self.google_matches(place["name"], place.get("address") or place.get("city") or "")
        except UserError:
            found = []
        phone, domain = digits(place.get("phone")), host_of(place.get("website")).removeprefix("www.")
        exact = [g for g in found if (phone and digits(g.get("phone")) == phone) or (domain and host_of(g.get("website")).removeprefix("www.") == domain)]
        entries = [candidate("google", g["id"], g.get("name"), g.get("address"), g, **{k: g.get(k) for k in ("category", "phone", "website", "city", "lat", "lon")}) for g in found]
        if len(exact) == 1:  # two branches can share a website: then the visitor chooses
            for e in entries:
                if e["id"] == exact[0]["id"]:
                    e.update(selected=True, why="Same phone number or website")
        return clean_place(place), [entry, *entries]

    async def _from_yelp(self, pasted: Pasted) -> tuple[Json, Json]:
        is_id = pasted.link is None
        words = pasted.id.replace("-", " ")
        hit: Json | None = None
        if not is_id:
            try:
                found = await self.reader.find_yelp(words, words)
                hit = next((x for x in found if (x["alias"] or "").casefold() == pasted.id.casefold()), None)
            except SourceFetchError:
                pass  # the page itself is still readable through the fallback
        entry = hit or candidate("yelp", pasted.id, None if is_id else words.title(), None, {"link": pasted.link},
                                 alias=None if is_id else pasted.id, no_encoded_id=not is_id)
        info = await self._probe(entry)
        entry.update(name=entry["name"] or info.get("name"), rating=entry["rating"] or info.get("rating"), reviews=entry["reviews"] or info.get("reviews"))
        if not entry["name"]:
            raise UserError(CANNOT_READ)
        return {"name": entry["name"], "address": entry["address"], "city": entry.get("city"), "phone": entry.get("phone"), "link": entry["link"]}, entry

    async def _from_tripadvisor(self, pasted: Pasted) -> tuple[Json, Json]:
        name, location = tripadvisor_names(pasted.link or "")
        entry = candidate("tripadvisor", pasted.id, name or None, location or None, {"link": pasted.link})
        info = await self._probe(entry)
        entry.update(name=name or info.get("name"), rating=info.get("rating"), reviews=info.get("reviews"))
        if not entry["name"]:
            raise UserError("That Tripadvisor link does not name the business. Open its page and paste the full address.")
        return {"name": entry["name"], "address": location or None, "city": location or None, "link": pasted.link}, entry

    async def _from_trustpilot(self, pasted: Pasted) -> tuple[Json, Json]:
        bare = pasted.id.removeprefix("www.")
        try:
            entry = await self.reader.trustpilot_listing(pasted.id, f"www.{bare}" if pasted.id == bare else bare)
        except SourceFetchError as e:
            raise self._unread("trustpilot", e) from None
        if not entry:
            raise self._no_reviews("trustpilot")
        return {"name": entry["name"], "website": f"https://{entry['id']}", "link": entry["link"]}, entry

    async def _probe(self, entry: Json) -> Json:
        try:
            return (await self.reader.probe(entry))["info"]
        except SourceFetchError as e:
            raise self._unread(entry["source"], e) from None

    @classmethod
    def _unread(cls, source: str, problem: SourceFetchError) -> UserError:
        """A failed read must not be described as a listing without reviews."""
        if isinstance(problem, EmptyListing):
            return cls._no_reviews(source)
        return UserError(f"{c.SOURCES[source]} could not be read just now. Check the link and try again, or search for the business by name.", 502)

    @staticmethod
    def _no_reviews(source: str) -> UserError:
        return UserError(f"{c.SOURCES[source]} returned no reviews for that link. Check it, or search for the business by name.", 502)


PLACE_FIELDS = ("name", "address", "city", "category", "phone", "website", "link", "lat", "lon", "data_id")


def clean_place(place: Json) -> dict[str, Any]:
    return {k: place.get(k) for k in PLACE_FIELDS}


def with_google(place: Json, google: Json | None) -> dict[str, Any]:
    """The place, described by its Google listing where there is one."""
    return clean_place({**place, **{k: google[k] for k in PLACE_FIELDS if google and google.get(k) is not None}})


def city_of(address: str | None) -> str | None:
    """'355 Santana Row, San Jose, CA 95128' -> 'San Jose'. Used only when Google does not name the city itself."""
    parts = [p.strip() for p in (address or "").split(",") if p.strip()]
    parts = [p for p in parts if p not in ("USA", "United States")]
    return parts[-2] if len(parts) >= 2 else None
