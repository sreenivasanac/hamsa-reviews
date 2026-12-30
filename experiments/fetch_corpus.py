"""Phase 1A: Fetch & cache 10 diverse real businesses across Core 4 + Reddit + smart contributor histories.

Reuses the 4 cached businesses in data/cache/ (adding Crawl4AI Yelp/Trustpilot probes + Reddit + smart histories)
and fetches 6 new diverse Bay Area businesses. Tracks every API call in data/phase1/spend.json with a strict budget cap.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "cache"
RESULTS_DIR = ROOT / "data" / "results"
OUT_DIR = ROOT / "data" / "phase1"
PLACES_DIR = OUT_DIR / "places"
HIST_DIR = OUT_DIR / "histories"
SPEND_FILE = OUT_DIR / "spend.json"
TELEMETRY_FILE = OUT_DIR / "endpoint_telemetry.json"

MAX_BUDGET_USD = 1.80
TOTAL_HISTORY_CAP = 200
HISTORY_PER_PLACE = 20

TREG_URL = "https://treg.to/call"
PLACES_URL = "https://places.googleapis.com/v1"
PLACES_FIELDS = (
    "id,displayName,formattedAddress,nationalPhoneNumber,websiteUri,"
    "location,rating,userRatingCount,googleMapsUri,primaryTypeDisplayName,addressComponents"
)

# Conservative per-success pricing from treg catalog (checked 2026-12-29)
PRICES = {
    "crawl4ai.google.serp.maps": 0.001,
    "litescrape.google.maps.reviews": 0.00015,
    "litescrape.google.maps.contributor_reviews": 0.00015,
    "litescrape.yelp.business.search": 0.00015,
    "litescrape.yelp.business.reviews": 0.00015,
    "crawl4ai.yelp.business.reviews": 0.00014,
    "litescrape.tripadvisor.search.general": 0.00015,
    "litescrape.tripadvisor.business.reviews": 0.00015,
    "crawl4ai.trustpilot.business.reviews": 0.00135,
    "crawl4ai.reddit.search.posts": 0.0009,
    "google_places": 0.0,  # covered by free tier / separate budget; logged as calls
}


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k] = v.strip('"').strip("'")
    return env


def load_treg_auth() -> tuple[str, str | None]:
    env = load_env()
    if env.get("TREG_TOKEN"):
        return env["TREG_TOKEN"], env.get("TREG_ORG")
    cfg = json.loads((Path.home() / ".treg" / "config.json").read_text())
    return cfg["token"], cfg.get("active_org")


class SpendTracker:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            self.data = json.loads(path.read_text())
        else:
            self.data = {"total_usd": 0.0, "calls": {}, "errors": {}, "entries": []}

    def check_budget(self, next_cost: float = 0.01) -> None:
        with self._lock:
            if self.data["total_usd"] + next_cost > MAX_BUDGET_USD:
                raise RuntimeError(
                    f"Budget guard triggered: spent ${self.data['total_usd']:.4f} + ${next_cost:.4f} > ${MAX_BUDGET_USD:.2f}"
                )

    def record(self, endpoint: str, ok: bool, latency_ms: int, cost_usd: float, note: str = "") -> None:
        with self._lock:
            self.data["calls"][endpoint] = self.data["calls"].get(endpoint, 0) + 1
            if not ok:
                self.data["errors"][endpoint] = self.data["errors"].get(endpoint, 0) + 1
            actual_cost = cost_usd if ok else 0.0
            self.data["total_usd"] = round(self.data["total_usd"] + actual_cost, 6)
            self.data["entries"].append(
                {
                    "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "endpoint": endpoint,
                    "ok": ok,
                    "latency_ms": latency_ms,
                    "cost_usd": actual_cost,
                    "note": note[:120],
                }
            )
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2))
            tmp.replace(self.path)


class Telemetry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data: dict[str, Any] = json.loads(path.read_text()) if path.exists() else {
            "endpoints": {},
            "yelp_comparisons": [],
            "trustpilot_comparisons": [],
            "tripadvisor_num50_probe": None,
            "history_stats": {},
        }

    def log_call(self, endpoint: str, ok: bool, latency_ms: int, rows: int = 0, error: str = "") -> None:
        with self._lock:
            ep = self.data["endpoints"].setdefault(
                endpoint, {"calls": 0, "ok": 0, "fail": 0, "latencies_ms": [], "total_rows": 0, "errors": []}
            )
            ep["calls"] += 1
            if ok:
                ep["ok"] += 1
                ep["total_rows"] += rows
            else:
                ep["fail"] += 1
                if error and len(ep["errors"]) < 10:
                    ep["errors"].append(error[:160])
            ep["latencies_ms"].append(latency_ms)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2))
            tmp.replace(self.path)


def treg_call(
    client: httpx.Client,
    token: str,
    org: str | None,
    spend: SpendTracker,
    tel: Telemetry,
    endpoint: str,
    body: dict | None = None,
    params: dict | None = None,
    timeout: float = 60.0,
    tries: int = 2,
) -> dict[str, Any]:
    spend.check_budget(PRICES.get(endpoint, 0.002))
    headers = {"X-Treg-Token": token, **({"X-Treg-Org": org} if org else {})}
    url = f"{TREG_URL}/{endpoint}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    last_err = ""
    for attempt in range(tries):
        t0 = time.monotonic()
        try:
            if body is not None:
                r = client.post(url, headers=headers, json=body, timeout=timeout)
            else:
                r = client.get(url, headers=headers, timeout=timeout)
            ms = int((time.monotonic() - t0) * 1000)
            if r.status_code == 200:
                data = r.json()
                cost_hdr = r.headers.get("x-c4-cost")
                cost = PRICES.get(endpoint, 0.001)
                if cost_hdr:
                    try:
                        # x-c4-cost is in crawl4ai credits (~$0.001/credit)
                        cost = float(cost_hdr) * 0.001
                    except ValueError:
                        pass
                rows = len(
                    data.get("reviews")
                    or data.get("rows")
                    or data.get("organic_results")
                    or data.get("search_results")
                    or []
                )
                # Empty reply on crawl4ai is free per catalog price_note
                if endpoint.startswith("crawl4ai.") and rows == 0:
                    cost = 0.0
                spend.record(endpoint, True, ms, cost, f"rows={rows}")
                tel.log_call(endpoint, True, ms, rows=rows)
                return data
            last_err = f"HTTP {r.status_code}: {r.text[:140]}"
            spend.record(endpoint, False, ms, 0.0, last_err)
            tel.log_call(endpoint, False, ms, error=last_err)
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            last_err = f"{type(e).__name__}: {str(e)[:120]}"
            spend.record(endpoint, False, ms, 0.0, last_err)
            tel.log_call(endpoint, False, ms, error=last_err)
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{endpoint} failed: {last_err}")


def places_api_search(client: httpx.Client, api_key: str, query: str) -> dict[str, Any] | None:
    if not api_key:
        return None
    r = client.post(
        f"{PLACES_URL}/places:autocomplete",
        headers={"X-Goog-Api-Key": api_key},
        json={"input": query},
        timeout=15.0,
    )
    if r.status_code != 200:
        return None
    for s in r.json().get("suggestions") or []:
        p = s.get("placePrediction") or {}
        if "establishment" in p.get("types", []):
            pid = p["placeId"]
            d = client.get(
                f"{PLACES_URL}/places/{pid}",
                headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": PLACES_FIELDS},
                timeout=15.0,
            )
            if d.status_code == 200:
                j = d.json()
                loc = j.get("location") or {}
                city = next(
                    (c.get("longText") for c in j.get("addressComponents") or [] if "locality" in (c.get("types") or [])),
                    "",
                )
                return {
                    "place_id": pid,
                    "name": (j.get("displayName") or {}).get("text"),
                    "address": j.get("formattedAddress"),
                    "city": city,
                    "category": (j.get("primaryTypeDisplayName") or {}).get("text"),
                    "phone": j.get("nationalPhoneNumber"),
                    "website": j.get("websiteUri"),
                    "lat": loc.get("latitude"),
                    "lon": loc.get("longitude"),
                    "link": j.get("googleMapsUri"),
                    "rating": j.get("rating"),
                    "reviews": j.get("userRatingCount"),
                }
    return None


def _photos(items: Any) -> list[str]:
    out: list[str] = []
    for x in items or []:
        url = x if isinstance(x, str) else (x.get("thumbnail") or x.get("url") or x.get("image") or x.get("link"))
        if isinstance(url, str) and url.startswith("https://"):
            out.append(url)
    return out[:12]


def norm_google(r: dict[str, Any]) -> dict[str, Any]:
    u, resp = r.get("user") or {}, r.get("response") or {}
    return {
        "id": "google:" + str(r["review_id"]),
        "source": "google",
        "date": (r.get("iso_date") or "")[:10],
        "time": r.get("iso_date"),
        "stars": int(r.get("rating") or 0),
        "title": None,
        "text": r.get("snippet"),
        "author": {
            "name": u.get("name"),
            "id": u.get("contributor_id"),
            "url": u.get("link"),
            "avatar": u.get("thumbnail"),
            "reviews": u.get("reviews"),
            "photos": u.get("photos"),
            "facts": {"Local Guide": True} if u.get("local_guide") else {},
        },
        "photos": _photos(r.get("images")),
        "likes": r.get("likes") or 0,
        "owner_reply": {"text": resp.get("snippet"), "date": resp.get("date")} if resp.get("snippet") else None,
        "link": r.get("link"),
        "facts": {k.replace("_", " "): v for k, v in (r.get("details") or {}).items() if isinstance(v, (str, int, float))},
        "raw": r,
    }


def norm_yelp_litescrape(r: dict[str, Any]) -> dict[str, Any]:
    u, fb = r.get("user") or {}, r.get("feedback") or {}
    resp = (r.get("owner_replies") or r.get("responses") or [None])[0] or {}
    facts = {k: v for k, v in (("Yelp friends", u.get("friends")), ("Elite", u.get("elite")), ("From", u.get("address"))) if v}
    return {
        "id": "yelp:" + str(r["id"]),
        "source": "yelp",
        "date": (r.get("date") or "")[:10],
        "time": r.get("date"),
        "stars": int(r.get("rating") or 0),
        "title": None,
        "text": (r.get("comment") or {}).get("text"),
        "author": {
            "name": u.get("name"),
            "id": u.get("user_id"),
            "url": u.get("link"),
            "avatar": u.get("thumbnail"),
            "reviews": u.get("reviews"),
            "photos": u.get("photos"),
            "facts": facts,
        },
        "photos": _photos(r.get("photos") or r.get("images")),
        "likes": fb.get("useful") or 0,
        "owner_reply": {"text": resp.get("text") or resp.get("comment"), "date": (resp.get("date") or "")[:10]} if resp else None,
        "link": r.get("link"),
        "facts": {},
    }


def norm_yelp_crawl4ai(r: dict[str, Any], biz_slug: str) -> dict[str, Any]:
    rx = r.get("reactions") or {}
    likes = sum(int(rx.get(k) or 0) for k in ("helpful", "love_this", "thanks"))
    return {
        "id": "yelp:" + str(r.get("review_id") or r.get("id") or ""),
        "source": "yelp",
        "date": (r.get("date") or "")[:10],
        "time": r.get("date"),
        "stars": int(r.get("rating") or 0),
        "title": None,
        "text": r.get("text"),
        "author": {
            "name": r.get("author"),
            "id": None,
            "url": None,
            "avatar": None,
            "reviews": None,
            "photos": None,
            "facts": {},
        },
        "photos": _photos(r.get("photos") or r.get("images")),
        "likes": likes,
        "owner_reply": None,
        "link": f"https://www.yelp.com/biz/{biz_slug}",
        "facts": {"provider": "crawl4ai", "reactions": rx},
    }


def norm_tripadvisor(r: dict[str, Any]) -> dict[str, Any]:
    u, trip = r.get("user") or {}, r.get("trip") or {}
    resp = r.get("owner_response") or r.get("management_response") or {}
    facts = {k: v for k, v in (("Trip type", (trip.get("type") or "").title()), ("Visited", (trip.get("date") or "")[:7])) if v}
    for a in r.get("additional_ratings") or []:
        if isinstance(a, dict) and a.get("label") and a.get("rating"):
            facts[a["label"]] = a["rating"]
    return {
        "id": "tripadvisor:" + str(r["id"]),
        "source": "tripadvisor",
        "date": (r.get("published_date") or "")[:10],
        "time": r.get("published_date"),
        "stars": int(r.get("rating") or 0),
        "title": r.get("title"),
        "text": r.get("text"),
        "author": {
            "name": u.get("name"),
            "id": u.get("username"),
            "url": u.get("link"),
            "avatar": u.get("thumbnail"),
            "reviews": u.get("contributions"),
            "photos": None,
            "facts": {"Verified": True} if u.get("verified") else {},
        },
        "photos": _photos(r.get("photos")),
        "likes": r.get("helpful_votes") or 0,
        "owner_reply": {"text": resp.get("text"), "date": (resp.get("published_date") or "")[:10]} if resp.get("text") else None,
        "link": r.get("link"),
        "facts": facts,
    }


def norm_trustpilot_crawl4ai(r: dict[str, Any], domain: str) -> dict[str, Any]:
    dt = (r.get("date") or r.get("published_date") or "")
    return {
        "id": "trustpilot:" + str(r.get("id") or r.get("review_id") or hash(r.get("text", ""))),
        "source": "trustpilot",
        "date": str(dt)[:10],
        "time": str(dt),
        "stars": int(r.get("rating") or r.get("stars") or 0),
        "title": r.get("title"),
        "text": r.get("text") or r.get("review_text"),
        "author": {
            "name": r.get("author") or r.get("reviewer"),
            "id": None,
            "url": None,
            "avatar": None,
            "reviews": None,
            "photos": None,
            "facts": {"From": r["country"]} if r.get("country") else {},
        },
        "photos": [],
        "likes": 0,
        "owner_reply": None,
        "link": r.get("url") or f"https://www.trustpilot.com/review/{domain}",
        "facts": {"Verified by Trustpilot": True} if r.get("verified") else {},
    }


def digits(phone: str | None) -> str:
    return re.sub(r"\D", "", phone or "")[-10:]


def yelp_slug_from_url(url: str | None) -> str | None:
    if not url:
        return None
    m = re.search(r"yelp\.[a-z.]+/biz/([A-Za-z0-9_%-]+)", url)
    return m.group(1) if m else None


def fetch_google_reviews(
    client: httpx.Client, token: str, org: str | None, spend: SpendTracker, tel: Telemetry, ident: dict[str, str], cap: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    reviews: list[dict[str, Any]] = []
    seen: set[str] = set()
    next_tok = None
    info: dict[str, Any] = {}
    while len(reviews) < cap:
        params: dict[str, Any] = {**ident, "sort_by": "newestFirst", "num": 20 if next_tok else min(100, cap)}
        if next_tok:
            params["next_page_token"] = next_tok
        try:
            page = treg_call(client, token, org, spend, tel, "litescrape.google.maps.reviews", params=params, timeout=45.0)
        except Exception as e:
            print(f"    google page error: {e}")
            raise RuntimeError(f"Incomplete Google review fetch after {len(reviews)} reviews: {e}") from e
        if not page.get("reviews"):
            break
        info = info or page.get("place_info") or {}
        for r in page["reviews"]:
            nr = norm_google(r)
            if nr["id"] not in seen and nr["stars"]:
                seen.add(nr["id"])
                # drop huge raw copy after keeping all useful keys explicitly
                nr.pop("raw", None)
                reviews.append(nr)
        next_tok = (page.get("pagination") or {}).get("next_page_token")
        if not next_tok:
            break
    return info, reviews[:cap]


def fetch_reddit(
    client: httpx.Client, token: str, org: str | None, spend: SpendTracker, tel: Telemetry, query: str
) -> list[dict[str, Any]]:
    try:
        res = treg_call(
            client, token, org, spend, tel, "crawl4ai.reddit.search.posts",
            body={"query": query, "limit": 15, "sort": "relevance"}, timeout=45.0,
        )
        return res.get("rows") or []
    except Exception as e:
        print(f"    reddit error for {query!r}: {e}")
        return []


def probe_yelp_both(
    client: httpx.Client,
    token: str,
    org: str | None,
    spend: SpendTracker,
    tel: Telemetry,
    slug: str | None,
    ls_id: str | None,
    name: str,
    address: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch Yelp via Crawl4AI (and Litescrape if ls_id given or found) and record comparison."""
    comp: dict[str, Any] = {"name": name, "slug": slug, "ls_id": ls_id, "crawl4ai": None, "litescrape": None}
    best_reviews: list[dict[str, Any]] = []

    if not slug or not ls_id:
        try:
            sr = treg_call(
                client, token, org, spend, tel, "litescrape.yelp.business.search",
                params={"find_desc": name, "find_loc": address or name}, timeout=35.0,
            )
            cands = sr.get("organic_results") or []
            if cands:
                top = cands[0]
                ls_id = ls_id or top.get("place_id")
                slug = slug or yelp_slug_from_url(top.get("link"))
                comp["slug"] = slug
                comp["ls_id"] = ls_id
                comp["search_title"] = top.get("title")
        except Exception as e:
            comp["search_error"] = str(e)[:120]

    c4_revs: list[dict[str, Any]] = []
    if slug:
        try:
            t0 = time.monotonic()
            res = treg_call(
                client, token, org, spend, tel, "crawl4ai.yelp.business.reviews",
                body={"business": slug}, timeout=45.0,
            )
            ms = int((time.monotonic() - t0) * 1000)
            rows = res.get("rows") or []
            sample_keys = sorted(rows[0].keys()) if rows else []
            redacted = sum(1 for x in rows if "[redacted]" in str(x.get("author", "")).lower())
            with_photos = sum(1 for x in rows if x.get("photos") or x.get("images"))
            comp["crawl4ai"] = {
                "ok": True, "count": len(rows), "latency_ms": ms, "keys": sample_keys,
                "author_redacted_count": redacted, "with_photos": with_photos,
                "sample_row": rows[0] if rows else None,
            }
            c4_revs = [norm_yelp_crawl4ai(x, slug) for x in rows if x.get("rating")]
        except Exception as e:
            comp["crawl4ai"] = {"ok": False, "error": str(e)[:140]}

    ls_revs: list[dict[str, Any]] = []
    if ls_id:
        try:
            t0 = time.monotonic()
            res = treg_call(
                client, token, org, spend, tel, "litescrape.yelp.business.reviews",
                params={"place_id": ls_id, "start": 0, "num": 49, "sortby": "date_desc"}, timeout=45.0,
            )
            ms = int((time.monotonic() - t0) * 1000)
            rows = res.get("reviews") or []
            with_photos = sum(1 for x in rows if x.get("photos") or x.get("images"))
            comp["litescrape"] = {
                "ok": True, "count": len(rows), "latency_ms": ms,
                "keys": sorted(rows[0].keys()) if rows else [],
                "with_photos": with_photos,
                "total_results": (res.get("search_information") or {}).get("total_results"),
                "rating": (res.get("search_information") or {}).get("rating"),
            }
            ls_revs = [norm_yelp_litescrape(x) for x in rows if x.get("rating")]
        except Exception as e:
            comp["litescrape"] = {"ok": False, "error": str(e)[:140]}

    tel.data["yelp_comparisons"].append(comp)
    tel.save()
    best_reviews = ls_revs if len(ls_revs) >= len(c4_revs) and ls_revs else c4_revs
    return best_reviews, comp


def parse_iso_ts(val: str | None) -> float | None:
    if not val:
        return None
    try:
        s = val.replace("Z", "+00:00").replace(" +00:00", "+00:00")
        if "T" not in s and " " in s:
            s = s.replace(" ", "T")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def week_key(d: str | None) -> str:
    if not d:
        return "unknown"
    try:
        return datetime.fromisoformat(d[:10]).strftime("%G-W%V")
    except ValueError:
        return "unknown"


def select_smart_contributors(reviews: list[dict[str, Any]], limit: int = HISTORY_PER_PLACE) -> list[tuple[str, str]]:
    """Select high-value Google contributor IDs using ONLY objective timing/star/length/count facts.

    Returns list of (contributor_id, reason_tag).
    """
    grevs = [r for r in reviews if r["source"] == "google" and (r.get("author") or {}).get("id")]
    if not grevs:
        return []
    per_week = Counter(week_key(r.get("date")) for r in grevs if week_key(r.get("date")) != "unknown")
    counts = sorted(per_week.values())
    median_week = counts[len(counts) // 2] if counts else 1
    timestamps = [(r["id"], parse_iso_ts(r.get("time") or r.get("date"))) for r in grevs]

    def nearby_10min(r: dict[str, Any]) -> int:
        ts = parse_iso_ts(r.get("time") or r.get("date"))
        if ts is None:
            return 0
        return sum(1 for rid, t2 in timestamps if rid != r["id"] and t2 is not None and abs(t2 - ts) <= 600)

    burst_cands: list[tuple[str, str]] = []
    short5_or_1_cands: list[tuple[str, str]] = []
    control_cands: list[tuple[str, str]] = []
    seen_ids: set[str] = set()

    for r in grevs:
        cid = str(r["author"]["id"])
        if not re.fullmatch(r"\d{10,32}", cid) or cid in seen_ids:
            continue
        tot = int(r["author"].get("reviews") or 0)
        wc = len((r.get("text") or "").split())
        wk = week_key(r.get("date"))
        in_burst = wk != "unknown" and per_week[wk] >= max(3, 2 * median_week)
        close10 = nearby_10min(r) >= 1
        if close10 or in_burst:
            burst_cands.append((cid, "10min_cluster" if close10 else "weekly_burst"))
            seen_ids.add(cid)
        elif tot >= 2 and ((r["stars"] == 5 and wc <= 15) or r["stars"] == 1):
            short5_or_1_cands.append((cid, f"star{r['stars']}_wc{wc}"))
            seen_ids.add(cid)
        elif tot >= 3 and wc >= 30:
            control_cands.append((cid, "control_detailed"))
            seen_ids.add(cid)

    picked: list[tuple[str, str]] = []
    # Mix: up to 10 burst/cluster, up to 5 short-5★/1★, 5 detailed control
    picked.extend(burst_cands[:10])
    picked.extend(short5_or_1_cands[:5])
    picked.extend(control_cands[:5])
    if len(picked) < limit:
        for pool in (burst_cands[10:], short5_or_1_cands[5:], control_cands[5:]):
            for item in pool:
                if len(picked) >= limit:
                    break
                picked.append(item)
    return picked[:limit]


def fetch_histories_for_place(
    token: str,
    org: str | None,
    spend: SpendTracker,
    tel: Telemetry,
    slug: str,
    reviews: list[dict[str, Any]],
    remaining_global: int,
) -> tuple[dict[str, Any], int]:
    out_path = HIST_DIR / f"{slug}.json"
    if out_path.exists():
        data = json.loads(out_path.read_text())
        return data, 0
    cap = min(HISTORY_PER_PLACE, remaining_global)
    if cap <= 0:
        return {}, 0
    targets = select_smart_contributors(reviews, limit=cap)
    results: dict[str, Any] = {}
    ok_count = 0
    fail_count = 0

    def one(item: tuple[str, str]) -> tuple[str, str, dict[str, Any] | None, str]:
        cid, reason = item
        try:
            with httpx.Client(timeout=35.0) as c:
                res = treg_call(
                    c, token, org, spend, tel, "litescrape.google.maps.contributor_reviews",
                    params={"contributor_id": cid, "limit": 40}, timeout=30.0, tries=1,
                )
            contrib = res.get("contributor") or {}
            revs = [
                {
                    "place": (x.get("place_info") or {}).get("title"),
                    "data_id": (x.get("place_info") or {}).get("data_id"),
                    "type": (x.get("place_info") or {}).get("type"),
                    "address": (x.get("place_info") or {}).get("address"),
                    "stars": x.get("rating"),
                    "when": x.get("date"),
                    "iso_date": x.get("iso_date"),
                    "snippet_len": len((x.get("snippet") or "").split()),
                }
                for x in (res.get("reviews") or [])
            ]
            return cid, reason, {
                "contributor": {
                    "name": contrib.get("name"),
                    "level": contrib.get("level"),
                    "local_guide": contrib.get("local_guide"),
                    "points": contrib.get("points"),
                    "contributions": contrib.get("contributions") or {},
                },
                "reviews": revs,
                "reason": reason,
            }, ""
        except Exception as e:
            return cid, reason, None, str(e)[:120]

    with ThreadPoolExecutor(max_workers=6) as ex:
        for cid, reason, payload, err in ex.map(one, targets):
            if payload is not None:
                results[cid] = payload
                ok_count += 1
            else:
                fail_count += 1

    HIST_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2))
    tel.data["history_stats"][slug] = {"attempted": len(targets), "ok": ok_count, "fail": fail_count}
    tel.save()
    print(f"    histories: attempted={len(targets)} ok={ok_count} fail={fail_count}")
    return results, len(targets)


def load_cached_place(
    slug: str, result_file: str, yelp_cache: str | None, ta_cache: str | None, tp_cache: str | None
) -> dict[str, Any]:
    res = json.loads((RESULTS_DIR / result_file).read_text())
    place = dict(res["place"])
    # grab place_id / data_id
    stem = result_file.replace(".json", "")
    g_cache = json.loads((CACHE_DIR / f"google_{stem}.json").read_text())
    reviews = list(g_cache["reviews"])
    listings = {"google": res["numbers"]["sources"].get("google", {})}

    if yelp_cache and (CACHE_DIR / yelp_cache).exists():
        yc = json.loads((CACHE_DIR / yelp_cache).read_text())
        reviews.extend(yc["reviews"])
        listings["yelp"] = res["numbers"]["sources"].get("yelp", {})
    if ta_cache and (CACHE_DIR / ta_cache).exists():
        tc = json.loads((CACHE_DIR / ta_cache).read_text())
        reviews.extend(tc["reviews"])
        listings["tripadvisor"] = res["numbers"]["sources"].get("tripadvisor", {})
    if tp_cache and (CACHE_DIR / tp_cache).exists():
        tpc = json.loads((CACHE_DIR / tp_cache).read_text())
        reviews.extend(tpc["reviews"])
        listings["trustpilot"] = res["numbers"]["sources"].get("trustpilot", {})

    # Preserve existing cached hist entries if any (convert shape)
    existing_hist: dict[str, Any] = {}
    hp = CACHE_DIR / f"hist_{stem}.json"
    if hp.exists():
        hdata = json.loads(hp.read_text())
        if isinstance(hdata, dict) and "hist" in hdata:
            existing_hist = hdata["hist"]
        elif isinstance(hdata, dict):
            existing_hist = hdata

    return {
        "slug": slug,
        "cached_origin": True,
        "place": place,
        "listings": listings,
        "reviews": reviews,
        "existing_hist": existing_hist,
        "reddit_posts": [],
    }


def main() -> None:
    PLACES_DIR.mkdir(parents=True, exist_ok=True)
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    env = load_env()
    places_key = env.get("GOOGLE_PLACES_API_KEY", "")
    token, org = load_treg_auth()
    spend = SpendTracker(SPEND_FILE)
    tel = Telemetry(TELEMETRY_FILE)
    total_hist_calls = sum(len(json.loads(p.read_text())) for p in HIST_DIR.glob("*.json")) if HIST_DIR.exists() else 0

    with httpx.Client(timeout=60.0) as client:
        # --- Part 1: 4 existing cached places (enrich with Crawl4AI Yelp/Trustpilot probes + Reddit + smart histories)
        cached_specs = [
            {
                "slug": "nissan-of-gilroy",
                "result": "0x8091e3270d81b339_0x9fde261ccb5c799e.json",
                "yelp_cache": "yelp_KJJ8j3jUmWe2KneTaIR0hA.json",
                "yelp_slug": "nissan-of-gilroy-gilroy",
                "yelp_ls_id": "KJJ8j3jUmWe2KneTaIR0hA",
                "ta_cache": None,
                "tp_cache": None,
                "tp_domain": None,
                "reddit_query": "Nissan of Gilroy",
            },
            {
                "slug": "carmax-san-jose",
                "result": "ChIJCwdmDbozjoARb6dB6_y1ro4.json",
                "yelp_cache": None,
                "yelp_slug": None,
                "yelp_ls_id": None,
                "ta_cache": None,
                "tp_cache": "trustpilot_carmax_com.json",
                "tp_domain": "www.carmax.com",
                "reddit_query": "CarMax San Jose",
            },
            {
                "slug": "original-joes-san-jose",
                "result": "ChIJKww9ZLrMj4ARb-KGDMCdo_I.json",
                "yelp_cache": "yelp_MFaI-6VxY3sayMgAaWG_Mw.json",
                "yelp_slug": "original-joes-san-jose",
                "yelp_ls_id": "MFaI-6VxY3sayMgAaWG_Mw",
                "ta_cache": "tripadvisor_342826.json",
                "tp_cache": None,
                "tp_domain": None,
                "reddit_query": "Original Joe's San Jose",
            },
            {
                "slug": "kaiser-gilroy",
                "result": "ChIJObjEVZXjkYAReI5dll3syHk.json",
                "yelp_cache": "yelp_Bi3op1vpUZy5rgqMDyqEFA.json",
                "yelp_slug": "kaiser-permanente-gilroy-medical-offices-gilroy-3",
                "yelp_ls_id": "Bi3op1vpUZy5rgqMDyqEFA",
                "ta_cache": None,
                "tp_cache": None,
                "tp_domain": None,
                "reddit_query": "Kaiser Permanente Gilroy",
            },
        ]

        for spec in cached_specs:
            out_file = PLACES_DIR / f"{spec['slug']}.json"
            if out_file.exists():
                print(f"[skip] {spec['slug']} already saved")
                continue
            print(f"[cached+] {spec['slug']}")
            doc = load_cached_place(spec["slug"], spec["result"], spec["yelp_cache"], spec["ta_cache"], spec["tp_cache"])

            # Probe Crawl4AI Yelp on the 3 places that have Yelp
            if spec["yelp_slug"]:
                try:
                    t0 = time.monotonic()
                    res = treg_call(
                        client, token, org, spend, tel, "crawl4ai.yelp.business.reviews",
                        body={"business": spec["yelp_slug"]}, timeout=45.0,
                    )
                    ms = int((time.monotonic() - t0) * 1000)
                    rows = res.get("rows") or []
                    tel.data["yelp_comparisons"].append({
                        "name": doc["place"]["name"], "slug": spec["yelp_slug"],
                        "crawl4ai": {
                            "ok": True, "count": len(rows), "latency_ms": ms,
                            "keys": sorted(rows[0].keys()) if rows else [],
                            "author_redacted_count": sum(1 for x in rows if "[redacted]" in str(x.get("author", "")).lower()),
                            "with_photos": sum(1 for x in rows if x.get("photos") or x.get("images")),
                            "sample_row": rows[0] if rows else None,
                        },
                        "litescrape": {"ok": True, "count": len([r for r in doc["reviews"] if r["source"] == "yelp"]), "note": "from cache"},
                    })
                    tel.save()
                    print(f"    crawl4ai.yelp: {len(rows)} rows in {ms}ms")
                except Exception as e:
                    tel.data["yelp_comparisons"].append({"name": doc["place"]["name"], "slug": spec["yelp_slug"], "crawl4ai": {"ok": False, "error": str(e)[:140]}})
                    tel.save()
                    print(f"    crawl4ai.yelp failed: {e}")

            # Probe Crawl4AI Trustpilot on CarMax
            if spec["tp_domain"]:
                try:
                    t0 = time.monotonic()
                    res = treg_call(
                        client, token, org, spend, tel, "crawl4ai.trustpilot.business.reviews",
                        body={"domain": spec["tp_domain"], "limit": 20, "page": 1}, timeout=45.0,
                    )
                    ms = int((time.monotonic() - t0) * 1000)
                    rows = res.get("rows") or []
                    tel.data["trustpilot_comparisons"].append({
                        "domain": spec["tp_domain"], "ok": True, "count": len(rows), "latency_ms": ms,
                        "keys": sorted(rows[0].keys()) if rows else [],
                        "sample_row": rows[0] if rows else None,
                        "meta_warnings": (res.get("data") or {}).get("meta", {}).get("warnings"),
                    })
                    tel.save()
                    print(f"    crawl4ai.trustpilot: {len(rows)} rows in {ms}ms")
                except Exception as e:
                    tel.data["trustpilot_comparisons"].append({"domain": spec["tp_domain"], "ok": False, "error": str(e)[:140]})
                    tel.save()
                    print(f"    crawl4ai.trustpilot failed: {e}")

            # Reddit mentions
            reddit = fetch_reddit(client, token, org, spend, tel, spec["reddit_query"])
            doc["reddit_posts"] = reddit
            print(f"    reddit: {len(reddit)} posts")

            # Also probe Nissan of Gilroy Reddit for "rat" or "rodent" specifically? No — keep generic query first, check second targeted query
            if spec["slug"] == "nissan-of-gilroy":
                extra = fetch_reddit(client, token, org, spend, tel, "Nissan of Gilroy Tesla OR rat OR used car")
                seen_u = {p.get("url") for p in doc["reddit_posts"]}
                for p in extra:
                    if p.get("url") not in seen_u:
                        doc["reddit_posts"].append(p)
                print(f"    reddit (+extra): {len(doc['reddit_posts'])} total unique posts")

            # Smart contributor histories
            hist, used = fetch_histories_for_place(
                token, org, spend, tel, spec["slug"], doc["reviews"], TOTAL_HISTORY_CAP - total_hist_calls
            )
            total_hist_calls += used
            doc["smart_hist"] = hist
            out_file.write_text(json.dumps(doc, indent=2))

        # --- Probe Tripadvisor num=50 once on Original Joe's
        if tel.data.get("tripadvisor_num50_probe") is None:
            try:
                t0 = time.monotonic()
                res = treg_call(
                    client, token, org, spend, tel, "litescrape.tripadvisor.business.reviews",
                    params={"place_id": "342826", "start": 0, "num": 50, "sort_by": "recent"}, timeout=45.0,
                )
                ms = int((time.monotonic() - t0) * 1000)
                rows = res.get("reviews") or []
                tel.data["tripadvisor_num50_probe"] = {"ok": True, "requested": 50, "returned": len(rows), "latency_ms": ms}
                print(f"[probe] tripadvisor num=50 -> returned {len(rows)} in {ms}ms")
            except Exception as e:
                tel.data["tripadvisor_num50_probe"] = {"ok": False, "error": str(e)[:140]}
                print(f"[probe] tripadvisor num=50 failed: {e}")
            tel.save()

        # --- Part 2: 6 new diverse Bay Area businesses (verified via crawl4ai.google.serp.maps)
        new_specs = [
            {
                "slug": "dental-clinic",
                "place": {
                    "place_id": "ChIJ5_H1-3k0joARTy22iaQbZDE", "name": "Hillsdale Dental Care",
                    "address": "1660 Hillsdale Ave #130, San Jose, CA 95124", "city": "San Jose",
                    "category": "Cosmetic dentist", "rating": 4.9, "reviews": 674,
                },
                "google_cap": 180, "want_yelp": True, "want_ta": False, "tp_domain": None,
            },
            {
                "slug": "hospital-er",
                "place": {
                    "place_id": "ChIJHRX-0mThkYARqcg-9Y_nrGg", "name": "St. Louise Regional Hospital",
                    "address": "9400 No Name Uno, Gilroy, CA 95020", "city": "Gilroy",
                    "category": "General hospital", "rating": 3.1, "reviews": 170,
                },
                "google_cap": 170, "want_yelp": True, "want_ta": False, "tp_domain": None,
            },
            {
                "slug": "barber-shop",
                "place": {
                    "place_id": "ChIJDYtASmTLj4AR0Idmv11OcW4", "name": "Local Boy Barber co.",
                    "address": "1467 Park Ave, San Jose, CA 95126", "city": "San Jose",
                    "category": "Barber shop", "rating": 5.0, "reviews": 249,
                },
                "google_cap": 180, "want_yelp": True, "want_ta": False, "tp_domain": None,
            },
            {
                "slug": "auto-repair",
                "place": {
                    "place_id": "ChIJnWTmL1HLj4ARvUkAjXVT79M", "name": "Dhillon Motorsports Tire and Auto",
                    "address": "646 Auzerais Ave, San Jose, CA 95126", "city": "San Jose",
                    "category": "Auto repair shop", "rating": 4.8, "reviews": 1018,
                },
                "google_cap": 180, "want_yelp": True, "want_ta": False, "tp_domain": None,
            },
            {
                "slug": "hotel-tripadvisor",
                "place": {
                    "place_id": "ChIJk9Do7t_Kj4ARvnZnorLj80A", "name": "Hotel Valencia Santana Row",
                    "address": "355 Santana Row, San Jose, CA 95128", "city": "San Jose",
                    "category": "Hotel", "rating": 4.3, "reviews": 1739,
                },
                "google_cap": 150, "want_yelp": True, "want_ta": True, "tp_domain": None,
            },
            {
                "slug": "trustpilot-service",
                "place": {
                    "place_id": "ChIJL58P6X4zjoAROtgsGpKHhmw", "name": "Safelite",
                    "address": "545 Parrott St, San Jose, CA 95112", "city": "San Jose",
                    "category": "Glass repair service", "rating": 3.9, "reviews": 130,
                },
                "google_cap": 130, "want_yelp": True, "want_ta": False, "tp_domain": "www.safelite.com",
            },
        ]

        for spec in new_specs:
            out_file = PLACES_DIR / f"{spec['slug']}.json"
            if out_file.exists():
                print(f"[skip] {spec['slug']} already saved")
                continue
            place = spec["place"]
            print(f"[new] {spec['slug']}: {place['name']} ({place.get('rating')}★, {place.get('reviews')} revs, {place.get('category')})")

            g_info, g_revs = fetch_google_reviews(
                client, token, org, spend, tel, {"place_id": place["place_id"]}, spec["google_cap"]
            )
            print(f"    google: fetched {len(g_revs)} reviews")
            reviews = list(g_revs)
            listings: dict[str, Any] = {
                "google": {
                    "name": g_info.get("title") or place["name"],
                    "rating": g_info.get("rating") or place.get("rating"),
                    "reviews": g_info.get("reviews") or place.get("reviews"),
                    "read": len(g_revs),
                    "link": place.get("link"),
                }
            }

            if spec["want_yelp"]:
                y_revs, y_comp = probe_yelp_both(
                    client, token, org, spend, tel, None, None, place["name"], place.get("address") or ""
                )
                reviews.extend(y_revs)
                listings["yelp"] = {
                    "name": y_comp.get("search_title") or place["name"],
                    "rating": (y_comp.get("litescrape") or {}).get("rating"),
                    "reviews": (y_comp.get("litescrape") or {}).get("total_results"),
                    "read": len(y_revs),
                    "link": f"https://www.yelp.com/biz/{y_comp['slug']}" if y_comp.get("slug") else None,
                }
                print(f"    yelp: kept {len(y_revs)} (c4={(y_comp.get('crawl4ai') or {}).get('count')}, ls={(y_comp.get('litescrape') or {}).get('count')})")

            if spec["want_ta"]:
                try:
                    sr = treg_call(
                        client, token, org, spend, tel, "litescrape.tripadvisor.search.general",
                        params={"q": f"{place['name']} {place.get('city','')}".strip(), "num": 5}, timeout=40.0,
                    )
                    cands = [r for r in (sr.get("search_results") or []) if r.get("type") != "GEO" and r.get("reviews")]
                    if cands:
                        ta0 = cands[0]
                        ta_revs: list[dict[str, Any]] = []
                        start = 0
                        while len(ta_revs) < 100:
                            page = treg_call(
                                client, token, org, spend, tel, "litescrape.tripadvisor.business.reviews",
                                params={"place_id": str(ta0["place_id"]), "start": start, "num": 20, "sort_by": "recent"},
                                timeout=40.0,
                            )
                            rows = page.get("reviews") or []
                            if not rows:
                                break
                            ta_revs.extend(norm_tripadvisor(x) for x in rows if x.get("rating"))
                            start += len(rows)
                            if len(rows) < 15:
                                break
                        reviews.extend(ta_revs[:100])
                        listings["tripadvisor"] = {
                            "name": ta0.get("title"), "rating": ta0.get("rating"),
                            "reviews": ta0.get("reviews"), "read": len(ta_revs[:100]), "link": ta0.get("link"),
                        }
                        print(f"    tripadvisor: fetched {len(ta_revs[:100])} reviews for {ta0.get('title')}")
                except Exception as e:
                    print(f"    tripadvisor error: {e}")

            if spec["tp_domain"]:
                tp_revs: list[dict[str, Any]] = []
                for pg in (1, 2, 3):
                    try:
                        res = treg_call(
                            client, token, org, spend, tel, "crawl4ai.trustpilot.business.reviews",
                            body={"domain": spec["tp_domain"], "limit": 20, "page": pg}, timeout=45.0,
                        )
                        rows = res.get("rows") or []
                        if pg == 1:
                            tel.data["trustpilot_comparisons"].append({
                                "domain": spec["tp_domain"], "ok": True, "count": len(rows),
                                "keys": sorted(rows[0].keys()) if rows else [],
                                "meta_warnings": (res.get("data") or {}).get("meta", {}).get("warnings"),
                            })
                            tel.save()
                        if not rows:
                            break
                        tp_revs.extend(norm_trustpilot_crawl4ai(x, spec["tp_domain"]) for x in rows if x.get("rating") or x.get("stars"))
                    except Exception as e:
                        print(f"    trustpilot p{pg} error: {e}")
                        break
                reviews.extend(tp_revs)
                listings["trustpilot"] = {
                    "name": spec["tp_domain"], "read": len(tp_revs),
                    "link": f"https://www.trustpilot.com/review/{spec['tp_domain']}",
                }
                print(f"    trustpilot: fetched {len(tp_revs)} reviews")

            rq = f"{place['name']} {place.get('city', '')}".strip()
            reddit = fetch_reddit(client, token, org, spend, tel, rq)
            print(f"    reddit: {len(reddit)} posts")

            hist, used = fetch_histories_for_place(
                token, org, spend, tel, spec["slug"], reviews, TOTAL_HISTORY_CAP - total_hist_calls
            )
            total_hist_calls += used

            doc = {
                "slug": spec["slug"],
                "cached_origin": False,
                "place": place,
                "listings": listings,
                "reviews": reviews,
                "existing_hist": {},
                "smart_hist": hist,
                "reddit_posts": reddit,
            }
            out_file.write_text(json.dumps(doc, indent=2))

    print(f"\nDONE! Total treg spend logged: ${spend.data['total_usd']:.4f} | total_hist_calls={total_hist_calls}")


if __name__ == "__main__":
    main()
