"""Every outside service, faked at the HTTP layer and strict about what it accepts.

The parameter names, enums and limits are copied from the provider catalogs (treg catalog, checked 2026-12-29). A call that
breaks one gets the HTTP 400 the real service gives and is recorded in `violations`, which the fixtures assert is empty.
Any host that is not listed here is refused, so no test can reach the network.
"""
import asyncio
import json
import re
import struct
import zlib
from datetime import UTC, datetime, timedelta

import httpx


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


# One real 1x1 grey pixel, so a photo test proves that a browser could show what is served
PNG = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + png_chunk(b"IDAT", zlib.compress(b"\x00\x80")) + png_chunk(b"IEND", b"")
HOTEL = "ChIJhotelValencia01"
GLASS = "ChIJsafeliteGlass01"
OTHER = "ChIJotherBranch001"
YELP_ID = "Ab3dEfGhIjKlMnOpQrStUv"
YELP_ALIAS = "hotel-valencia-san-jose"
HOTEL_CID = str(0xBEEF123456)
HOTEL_DATA_ID = "0x808fcb1234:0xbeef123456"

PLACES = {
    HOTEL: {"name": "Hotel Valencia", "address": "355 Santana Row, San Jose, CA 95128, USA", "city": "San Jose", "category": "Hotel",
            "phone": "(408) 551-0010", "website": "https://www.hotelvalencia-example.com/", "cid": HOTEL_CID, "rating": 4.6, "reviews": 1200},
    GLASS: {"name": "Safelite AutoGlass", "address": "1 Main St, San Jose, CA 95112, USA", "city": "San Jose", "category": "Glass repair service",
            "phone": "(408) 555-0199", "website": "https://www.safelite.com/", "cid": "777", "rating": 4.4, "reviews": 40},
    OTHER: {"name": "Hotel Valencia Riverwalk", "address": "150 E Houston St, San Antonio, TX 78205, USA", "city": "San Antonio", "category": "Hotel",
            "phone": "(210) 555-0100", "website": "https://riverwalk-example.com/", "cid": "888", "rating": 4.4, "reviews": 900},
}


def one_of(*values):
    return lambda v: v in values


def integer(low, high):
    return lambda v: str(v).isdigit() and low <= int(v) <= high


def text(low, high):
    return lambda v: isinstance(v, str) and low <= len(v) <= high


# endpoint: (method, {parameter: check}, required parameters)
CONTRACTS = {
    "crawl4ai.google.serp.maps": ("POST", {"query": text(1, 500), "limit": integer(1, 20), "location": text(1, 200)}, {"query"}),
    "litescrape.google.maps.reviews": ("GET", {
        "place_id": text(5, 300), "data_id": text(5, 300), "num": integer(1, 100), "next_page_token": text(1, 500),
        "sort_by": one_of("qualityScore", "newestFirst", "ratingHigh", "ratingLow")}, set()),
    "litescrape.google.maps.contributor_reviews": ("GET", {"contributor_id": lambda v: bool(re.fullmatch(r"\d{10,32}", v)), "limit": integer(1, 200)}, {"contributor_id"}),
    "litescrape.yelp.business.search": ("GET", {"find_desc": text(1, 500), "find_loc": text(1, 500)}, {"find_loc"}),
    "litescrape.yelp.business.reviews": ("GET", {
        "place_id": text(1, 100), "start": integer(0, 10_000), "num": integer(1, 49),
        "sortby": one_of("relevance_desc", "date_desc", "date_asc", "rating_desc", "rating_asc", "elites_desc")}, {"place_id"}),
    "crawl4ai.yelp.business.reviews": ("POST", {"business": text(1, 200)}, {"business"}),
    "litescrape.tripadvisor.search.general": ("GET", {"q": text(1, 500), "num": integer(1, 30), "lat": text(1, 30), "lon": text(1, 30)}, {"q"}),
    "litescrape.tripadvisor.business.reviews": ("GET", {
        "place_id": lambda v: v.isdigit(), "start": integer(0, 10_000), "num": integer(1, 20), "sort_by": one_of("recent", "relevance")}, {"place_id"}),
    "crawl4ai.trustpilot.business.reviews": ("POST", {"domain": text(3, 200), "limit": integer(1, 20), "page": integer(1, 500), "stars": integer(1, 5)}, {"domain"}),
    "crawl4ai.reddit.search.posts": ("POST", {
        "query": text(1, 500), "limit": integer(1, 100), "sort": one_of("relevance", "hot", "top", "new", "comments"), "subreddit": text(1, 50), "t": text(1, 10)}, {"query"}),
    "tikhub.reddit-app-fetch-post-details": ("GET", {"post_id": lambda v: v.startswith("t3_")}, {"post_id"}),
    "crawl4ai.reddit.post.comments": ("POST", {"url": text(1, 500), "limit": integer(1, 100), "sort": text(1, 20)}, {"url"}),
}
STARS = (5, 5, 4, 5, 1, 5, 5, 3, 5, 2)
LABELS = {"[ai]": "ai_generated", "[staff]": "staff_solicited", "[generic]": "generic", "[farm]": "suspicious"}


class World:
    """The outside world as the backend sees it. Tests change its attributes to make things fail."""

    def __init__(self):
        self.now = datetime.now(UTC)
        self.calls = []  # (treg endpoint or host + path, parameters)
        self.violations = []
        self.requests = []
        self.fail = {}  # endpoint -> status, or a function of its parameters returning a status or None
        self.photos_status = 200
        self.places_status = 200
        self.models_status = 200  # listing models, the free check of a key
        self.google_total = 400
        self.redirects = {}
        self.relevant = lambda state: "Valencia" in state["reddit_post"]["title"] and "OFFTOPIC" not in json.dumps(state["reddit_post"])
        self.judge_status = None  # function of the state, returning a status or None
        self.brief = {}  # overrides for what the verdict model answers
        self.raw_verdicts = []  # exact answers to give first, before the generated one
        self.verdict_requests = []
        self.verdict_asked = asyncio.Event()  # set by the first of them
        self.gate = None  # an asyncio.Event the verdict call waits for

    def transport(self):
        return httpx.MockTransport(self.handle)

    def used(self, endpoint):
        return [p for name, p in self.calls if name == endpoint]

    async def handle(self, request):
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "treg.to":
            return self.treg(request, path.removeprefix("/call/"))
        if host == "places.googleapis.com":
            return self.google_places(request, path)
        if request.method == "HEAD" and str(request.url) in self.redirects:
            return httpx.Response(302, headers={"location": self.redirects[str(request.url)]})
        if host in ("lh3.googleusercontent.com", "s3-media0.fl.yelpcdn.com"):
            return httpx.Response(self.photos_status, content=PNG if self.photos_status == 200 else b"", headers={"content-type": "image/png"})
        if host in ("api.typesafe.ai", "generativelanguage.googleapis.com", "api.x.ai", "api.openai.com", "api.anthropic.com"):
            return await self.model(request, host, path)
        self.violations.append(f"blocked outbound call to {host}")
        return httpx.Response(599)

    # --- treg -------------------------------------------------------------------
    def treg(self, request, endpoint):
        params = json.loads(request.content) if request.content else dict(request.url.params)
        self.calls.append((endpoint, params))
        method, checks, required = CONTRACTS.get(endpoint, ("", {}, set()))
        bad = [k for k, v in params.items() if k not in checks or not checks[k](v)] + sorted(required - params.keys())
        if endpoint == "litescrape.google.maps.reviews":
            if len({"place_id", "data_id"} & params.keys()) != 1:
                bad.append("exactly one of place_id and data_id")
            if "next_page_token" in params and int(params.get("num", 0)) > 20:
                bad.append("num with next_page_token")
        if "lat" in params and "lon" not in params:
            bad.append("lat without lon")
        if request.method != method or bad or not request.headers.get("x-treg-token"):
            self.violations.append(f"{endpoint}: {request.method} {bad}")
            return httpx.Response(400, json={"error": "bad parameters"})
        failure = self.fail.get(endpoint)
        if status := failure(params) if callable(failure) else failure:
            return httpx.Response(status, json={"error": "upstream"})
        return httpx.Response(200, json=getattr(self, "t_" + re.sub(r"\W", "_", endpoint))(params))

    def when(self, i):
        return (self.now - timedelta(days=i, hours=1)).isoformat(timespec="seconds")

    def body(self, i, stars):
        kind = {3: "[staff] Ask for Dana, she went above and beyond!", 6: "[ai] A truly remarkable experience.", 8: "[generic] Great place"}.get(i % 10)
        return kind or f"Visit {i}: stayed two nights in room {300 + i}, " + ("the elevator broke and the refund took weeks" if stars <= 3 else "quiet and clean, though parking was $40") + "."

    def _stars(self, total, low_first):
        order = [(i, STARS[i % 10]) for i in range(total)]
        return sorted(order, key=lambda x: (x[1], x[0])) if low_first else order

    def t_litescrape_google_maps_reviews(self, p):
        ident = p.get("place_id") or HOTEL
        about = PLACES.get(ident, PLACES[HOTEL])
        total = min(about["reviews"], self.google_total)
        rows, start = self._stars(total, p.get("sort_by") == "ratingLow"), int(p.get("next_page_token", "0"))
        end = start + int(p.get("num", 20))
        return {
            "place_info": {"title": about["name"], "address": about["address"], "type": about["category"], "rating": about["rating"], "reviews": total},
            "reviews": [{
                "review_id": f"g{i}", "iso_date": self.when(i), "rating": s, "snippet": self.body(i, s), "likes": i % 3, "link": f"https://maps.google.com/r/{i}",
                "user": {"name": f"Guest {i}", "contributor_id": str(10**20 + i), "reviews": 1 + i % 30, "photos": 2, "local_guide": i % 4 == 0, "thumbnail": None, "link": None},
                "images": [f"https://lh3.googleusercontent.com/grass-cs/{ident}-{i}=k-no"] if i % 5 == 0 else [],
                "response": {"snippet": "Sorry to hear that. Call us.", "date": "2 weeks ago"} if s <= 2 else None,
            } for i, s in rows[start:end]],
            "pagination": {"next_page_token": str(end)} if end < total else {},
        }

    def t_litescrape_google_maps_contributor_reviews(self, p):
        return {"contributor": {"name": "Guest", "level": 4, "local_guide": True, "points": 90, "contributions": {"reviews": 3}}, "reviews": [
            {"place_info": {"title": "Hotel Valencia", "data_id": HOTEL_DATA_ID, "type": "Hotel"}, "rating": 5, "date": "a week ago", "iso_date": self.when(7), "snippet": "Here"},
            {"place_info": {"title": "Corner Cafe", "data_id": "0x1:0x2", "type": "Cafe"}, "rating": 3, "date": "a month ago", "iso_date": self.when(30), "snippet": "x" * 900},
        ]}

    def t_crawl4ai_google_serp_maps(self, p):
        hits = [k for k, v in PLACES.items() if v["name"].split()[0].casefold() in p["query"].casefold() or v["website"].split("/")[2].removeprefix("www.") in p["query"]]
        return {"rows": [{"place_id": k, "name": PLACES[k]["name"], "address": PLACES[k]["address"], "category": PLACES[k]["category"], "cid": PLACES[k]["cid"],
                          "phone": PLACES[k]["phone"], "website": PLACES[k]["website"], "rating": PLACES[k]["rating"], "review_count": PLACES[k]["reviews"],
                          "latitude": 37.3, "longitude": -121.9, "url": "https://maps.google.com/x"} for k in hits]}

    def t_litescrape_yelp_business_search(self, p):
        return {"organic_results": [
            {"place_id": YELP_ID, "title": "Hotel Valencia", "address": "355 Santana Row", "city": "San Jose", "state": "CA", "phone": "(408) 551-0010",
             "rating": 4.0, "reviews": 90, "link": f"https://www.yelp.com/biz/{YELP_ALIAS}?osq=x"},
            {"place_id": "Zz3dEfGhIjKlMnOpQrStUv", "title": "Valencia Cafe", "address": "9 Elm", "city": "San Jose", "state": "CA", "phone": "(408) 555-7777",
             "rating": 3.0, "reviews": 12, "link": "https://www.yelp.com/biz/valencia-cafe"},
        ]}

    def t_litescrape_yelp_business_reviews(self, p):
        start = int(p.get("start", 0))
        rows = self._stars(90, p.get("sortby") == "rating_asc")[start:start + int(p.get("num", 49))]
        return {"search_information": {"business": "Hotel Valencia", "total_results": 90, "rating": 4.0}, "reviews": [{
            "id": f"y{i}", "date": self.when(i), "rating": s, "comment": {"text": self.body(i, s)}, "feedback": {"useful": 1},
            "user": {"name": f"Yelper {i}", "user_id": f"u{i}", "reviews": 12, "friends": 3, "address": "San Jose, CA"}, "photos": [], "owner_replies": [],
        } for i, s in rows]}

    def t_crawl4ai_yelp_business_reviews(self, p):
        return {"rows": [{"review_id": f"f{i}", "business": p["business"], "date": self.when(i), "rating": 4, "text": self.body(i, 4),
                          "author": {"name": f"Yelper {i}", "location": "San Jose, CA", "url": None}, "reactions": {"helpful": 0}} for i in range(20)]}

    def t_litescrape_tripadvisor_search_general(self, p):
        return {"search_results": [
            {"place_id": 225, "title": "Hotel Valencia", "location": "San Jose, California", "type": "ACCOMMODATION", "rating": 4.5, "reviews": 45, "link": "https://www.tripadvisor.com/x"},
            {"place_id": 226, "title": "Hotel Valencia", "location": "Valencia, Spain", "type": "ACCOMMODATION", "rating": 4.5, "reviews": 45, "link": "https://www.tripadvisor.com/y"}]}

    def t_litescrape_tripadvisor_business_reviews(self, p):
        start = int(p.get("start", 0))
        return {"search_information": {"total_results": 45, "rating": 4.5}, "reviews": [{
            "id": f"t{i}", "published_date": self.when(i), "rating": s, "title": "Stay", "text": self.body(i, s), "user": {"name": f"T{i}", "username": f"t{i}", "contributions": 9},
            "trip": {"type": "COUPLES", "date": "2026-10-01"}, "photos": [], "helpful_votes": 0} for i, s in self._stars(45, False)[start:start + int(p["num"])]]}

    def t_crawl4ai_trustpilot_business_reviews(self, p):
        if p["domain"] != "www.safelite.com":
            return {"rows": [], "data": {"meta": {"warnings": []}}}
        start = (int(p["page"]) - 1) * 20
        rows = [{"author": f"P{i}", "author_country": "US", "author_review_count": 7, "date": self.when(i), "experience_date": self.when(i + 2), "rating": s,
                 "title": "Windshield", "text": self.body(i, s), "likes": 2, "verified": True, "url": None} for i, s in self._stars(5313, False)[start:start + 20]]
        return {"rows": rows, "data": {"meta": {"warnings": [
            "module: trustpilot-reviews: Safelite · TrustScore 4.5 from 5,313 reviews",
            "module: trustpilot-reviews: 20 reviews kept (page 1 of 262, 5222 reviews match; 1+ stars)"]}}}

    def t_crawl4ai_reddit_search_posts(self, p):
        names = ["Hotel Valencia elevator out for weeks", "Valencia hotel deals?", "Best oranges", "Hotel Valencia pool", "Hotel Valencia valet", "Hotel Valencia rooms",
                 "Hotel Valencia noise", "Hotel Valencia bar"]
        return {"rows": [{"id": f"p{i}", "title": t, "subreddit": "SanJose", "url": f"https://www.reddit.com/r/SanJose/comments/p{i}/x/", "created": self.when(i), "text": None}
                         for i, t in enumerate(names)]}

    def t_tikhub_reddit_app_fetch_post_details(self, p):
        return {"data": {"postsInfoByIds": [{"id": p["post_id"], "postTitle": "x", "content": {"markdown": "Broken for three weeks." if p["post_id"] != "t3_p1" else "OFFTOPIC: Valencia, Spain"}}]}}

    def t_crawl4ai_reddit_post_comments(self, p):
        return {"rows": [{"text": "Same here in November.", "score": 12, "created": self.when(20)}]}

    # --- Google Places ------------------------------------------------------------
    def google_places(self, request, path):
        if self.places_status != 200 or not request.headers.get("x-goog-api-key"):
            return httpx.Response(self.places_status if self.places_status != 200 else 403)
        if path == "/v1/places:autocomplete":
            words = json.loads(request.content)["input"].casefold()
            return httpx.Response(200, json={"suggestions": [{"placePrediction": {
                "placeId": k, "types": ["establishment"], "structuredFormat": {"mainText": {"text": v["name"]}, "secondaryText": {"text": v["address"]}}}}
                for k, v in PLACES.items() if v["name"].split()[0].casefold() in words]
                + [{"placePrediction": {"placeId": "ChIJstreet00001", "types": ["route"], "structuredFormat": {"mainText": {"text": "Valencia St"}}}}]})
        v = PLACES.get(path.rsplit("/", 1)[1])
        if not v:
            return httpx.Response(404)
        return httpx.Response(200, json={
            "displayName": {"text": v["name"]}, "formattedAddress": v["address"], "nationalPhoneNumber": v["phone"], "websiteUri": v["website"],
            "location": {"latitude": 37.3, "longitude": -121.9}, "rating": v["rating"], "userRatingCount": v["reviews"], "googleMapsUri": f"https://maps.google.com/?cid={v['cid']}",
            "primaryTypeDisplayName": {"text": v["category"]}, "addressComponents": [{"longText": v["city"], "types": ["locality", "political"]}]})

    # --- models on the visitor's key ----------------------------------------------
    async def model(self, request, host, path):
        key = request.headers.get("x-goog-api-key") or request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")
        if not key or "wrong" in key:  # the real services quote the key back
            return httpx.Response(400 if host.startswith("generative") else 401, json={"error": f"Incorrect API key provided: {key}"})
        if request.method == "GET":
            return httpx.Response(self.models_status, json={"data": []})
        body = json.loads(request.content)
        if path.endswith(("/systemone", "/decisions")):
            return self.decide(host, body)
        self.verdict_requests.append((host, path, dict(request.headers), body))
        self.verdict_asked.set()
        if self.gate:
            await self.gate.wait()
        if failure := self.fail.get(host):
            return httpx.Response(failure, json={"error": f"Incorrect API key provided: {key}"})
        if host == "api.anthropic.com":
            prompt = body["messages"][0]["content"]
            return httpx.Response(200, json={"content": [{"type": "thinking", "thinking": "{"}, {"type": "text", "text": "```json\n" + self.write(prompt) + "\n```"}]})
        if host.startswith("generative"):
            prompt = body["contents"][0]["parts"][0]["text"]
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": self.write(prompt)}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.write(body["messages"][0]["content"])}}]})

    def decide(self, host, body):
        jev = host == "api.typesafe.ai"
        given = body["state"] if jev else body["input"]
        state = given if jev else json.loads(given if isinstance(given, str) else given[0]["text"])
        if self.judge_status and (status := self.judge_status(state)):
            return httpx.Response(status)
        answers = {}
        said = json.dumps(state.get("review", {}))
        label = next((v for k, v in LABELS.items() if k in said), "genuine_detailed")
        for name, q in body["questions"].items():
            if q["type"] == "choice":
                answers[name] = {"choice": label, "confidence": 0.9}
            elif q["type"] == "score":
                answers[name] = {"score" if jev else "expected_level": 3.0 if label == "genuine_detailed" else 1.0}
            else:
                yes = self.relevant(state) if name == "is_about_this_business" else "elevator" in said
                answers[name] = {"noul" if jev else "probability": 0.9 if yes else 0.1}
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 2600}, "model": body["model"]})

    def write(self, prompt):
        """A brief that cites reviews it was shown, plus one it was not."""
        if self.raw_verdicts:
            return self.raw_verdicts.pop(0)
        shown = shown_reviews(prompt)
        bad = [r["id"] for r in shown if r["stars"] <= 3][:3] or [shown[0]["id"]]
        good = [r["id"] for r in shown if r["stars"] >= 4][:3] or [shown[0]["id"]]
        return json.dumps({
            "headline_recommendation": "Proceed with precautions", "verdict_tier": "proceed_with_precautions", "summary": "Good stays, slow repairs.",
            "calibrated_rating": 3.7, "calibrated_rating_reason": "Genuine reviews are lower than the listing.",
            "problems_to_watch": [{"problem": "Elevator outages", "detail": "Guests carried bags up.", "severity": "high", "how_often": "about 1 in 5", "supporting_review_ids": [*bad, "r9999"]},
                                  {"problem": "Invented", "detail": "No source.", "severity": "high", "how_often": "often", "supporting_review_ids": ["r9999"]}],
            "questions_to_ask": [{"question": f"Is the elevator working? ({n})", "why": "Outages", "supporting_review_ids": bad[:1]} for n in range(3)],
            "hidden_caveats_in_positive_reviews": [{"caveat": "Parking costs $40", "supporting_review_ids": good}],
            "strengths": [{"strength": "Quiet rooms", "supporting_review_ids": good}], "genuine_photo_strip": ["p1", "p999"],
            "who_it_suits": "Couples", "source_comparison": None, "community_notes": None, **self.brief})


def shown_reviews(prompt):
    """The review rows inside a verdict prompt."""
    return [json.loads(line) for line in prompt.splitlines() if line.startswith('{"id": "r')]


class PangramAccount:
    """The Pangram side of one or more accounts: which keys exist, their credit, and the bulk jobs they paid for."""

    def __init__(self, credit="50.00"):
        self.credit, self.jobs, self.submitted, self.outcome, self.on_poll = credit, {}, [], "succeeded", None
        self.on_submit = None  # called once a submission is accepted and billed
        self.unreadable = 0  # how many of a job's texts fail
        self.verdict = {}  # overrides for the result of every text

    def client(self, key):
        return FakePangram(self, key)


def bulk_error(status, body):
    """pangram-sdk 1.2.0 raises a plain ValueError from its bulk calls; only its account calls carry `status_code`."""
    return ValueError(f"Error returned by API: [{status}] {body}")


class PangramFailure(ValueError):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class FakePangram:
    def __init__(self, account, key):
        self.account, self.key = account, key

    def get_balance(self):
        if "wrong" in self.key:
            raise PangramFailure(f"HTTP 401: invalid key {self.key}", 401)
        return {"purchased_balance_usd": self.account.credit, "subscription_included_balance_usd": "0", "available_balance_usd": self.account.credit}

    def submit_bulk(self, *, items, model, idempotency_key):
        assert model == "pangram-4.2" and all(set(i) == {"id", "text"} for i in items)
        for n, (key, sent_key, sent) in enumerate(self.account.submitted, 1):
            if (key, sent_key, sent) == (self.key, idempotency_key, items):  # the same key and body replay the original job
                return {"bulk_id": f"bulk-{n}", "status": "queued", "total_items": len(items), "accepted_items": len(items), "failed_items": []}
        bulk_id = f"bulk-{len(self.account.jobs) + 1}"
        self.account.jobs[bulk_id] = (self.key, items)
        self.account.submitted.append((self.key, idempotency_key, items))
        if self.account.on_submit:
            self.account.on_submit()
        return {"bulk_id": bulk_id, "status": "queued", "total_items": len(items), "accepted_items": len(items), "failed_items": []}

    def _job(self, bulk_id):
        key, items = self.account.jobs[bulk_id]
        if key != self.key:
            raise bulk_error(404, f"no such job for key {self.key}")
        return items

    def get_bulk_status(self, bulk_id):
        items = self._job(bulk_id)
        if self.account.on_poll:
            self.account.on_poll(bulk_id)
        return {"bulk_id": bulk_id, "status": self.account.outcome, "total_items": len(items), "completed_items": len(items)}

    def get_bulk_results(self, bulk_id):
        rows = [{"id": i["id"], "index": n, "task_id": f"t{n}", "stage": "done", "error": None} for n, i in enumerate(self._job(bulk_id))]
        good = len(rows) - self.account.unreadable
        return {"bulk_id": bulk_id, "total_items": len(rows), "failed_items": [{**r, "stage": "failed", "error": "unreadable"} for r in rows[good:]], "items": [
            {**r, "result": {  # the shape documented by pangram-sdk 1.2.0 for Pangram 4 (text_classifier.py, `predict`)
                "stage": "STAGE_SUCCESS", "version": "4.2", "headline": "Human Written", "prediction": "We are confident this text was written by a human.",
                "prediction_short": "Human", "fraction_ai": 0.0, "fraction_ai_assisted": 0.0, "fraction_human": 1.0, "num_ai_segments": 0,
                "num_ai_assisted_segments": 0, "num_human_segments": 1, "windows": [{"text": "...", "label": "Human Written", "ai_assistance_score": 0.01,
                                                                                    "confidence": "High", "word_count": 60, "is_humanized": False}],
                **self.account.verdict}} for r in rows[:good]]}
