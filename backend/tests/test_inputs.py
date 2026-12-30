import pytest

from hamsa_backend.errors import UserError
from hamsa_backend.inputs import city_of, parse_pasted, tripadvisor_names

from .fakes import GLASS, HOTEL, HOTEL_DATA_ID, YELP_ALIAS, YELP_ID

TRIPADVISOR = "https://www.tripadvisor.com/Hotel_Review-g33020-d225-Reviews-or10-Hotel_Valencia-San_Jose_California.html"


@pytest.mark.parametrize("text,source,ident", [
    (HOTEL, "google", HOTEL), (f"  {HOTEL_DATA_ID} ", "google", HOTEL_DATA_ID),
    (f"https://www.google.com/maps/place/Hotel/@37.3,-121.9,17z/data=!4m6!3m5!1s{HOTEL_DATA_ID}!8m2", "google", HOTEL_DATA_ID),
    (f"https://www.google.com/maps/search/?api=1&query=x&query_place_id={HOTEL}", "google", HOTEL),
    ("https://maps.app.goo.gl/AbC123", "google", ""),
    (f"https://www.yelp.com/biz/{YELP_ALIAS}?osq=hotel", "yelp", YELP_ALIAS), (f"m.yelp.co.uk/biz/{YELP_ALIAS}", "yelp", YELP_ALIAS), (YELP_ID, "yelp", YELP_ID),
    (TRIPADVISOR, "tripadvisor", "225"), ("https://www.trustpilot.com/review/www.safelite.com?page=2", "trustpilot", "www.safelite.com"), ("safelite.com", "trustpilot", "safelite.com")])
def test_what_can_be_pasted(text, source, ident):
    got = parse_pasted(text)
    assert (got.source, got.id) == (source, ident)


@pytest.mark.parametrize("text", [
    "https://evil.example/biz/x", "http://169.254.169.254/latest/meta-data", "http://localhost:8040/", "127.0.0.1", "localhost", "https://[::1]/", "file:///etc/passwd",
    "https://yelp.com.evil.example/biz/x", "https://google.com.evil.example/maps", "https://www.google.com@evil.example/", "https://www.google.com:8443/maps",
    "https://trustpilot.com/review/169.254.169.254", "best hotel in town", "https://www.yelp.com/search?q=x", "javascript:alert(1)", ""])
def test_everything_else_is_refused(text):
    with pytest.raises(UserError):
        parse_pasted(text)


def test_names_in_urls_and_addresses():
    assert tripadvisor_names(TRIPADVISOR) == ("Hotel Valencia", "San Jose California")
    assert city_of("355 Santana Row, San Jose, CA 95128, USA") == "San Jose"
    assert city_of("Somewhere") is None


@pytest.mark.parametrize("text,key,found_as", [
    (HOTEL, HOTEL, "google"), (HOTEL_DATA_ID, HOTEL, "google"), (f"https://www.yelp.com/biz/{YELP_ALIAS}", HOTEL, "yelp"),
    (TRIPADVISOR, "tripadvisor_225", "tripadvisor"), ("https://www.trustpilot.com/review/www.safelite.com", GLASS, "trustpilot")])
async def test_every_format_reaches_a_ready_job(api, text, key, found_as):
    job = await api.ready(q=text)
    assert job["place_key"] == key
    assert job["place"]["name"] and job["sample"]["images_per_review"] >= 0
    pasted = next(e for e in job["sources"] if e["source"] == found_as)
    assert pasted["selected"]
    if key.startswith("ChIJ"):  # described by its Google listing
        assert job["place"]["city"] == "San Jose"
    else:  # two Google branches share the name and nothing proves which one it is: offered, not chosen
        google = [e for e in job["sources"] if e["source"] == "google"]
        assert len(google) == 2 and not any(e["selected"] for e in google)


async def test_choosing_an_offered_google_listing_files_the_run_under_it(api):
    job = await api.ready(q=TRIPADVISOR)
    google = next(e for e in job["sources"] if e["source"] == "google" and e["id"] == HOTEL)
    r = await api.start(job, sources=[{"source": "tripadvisor", "id": "225"}, {"source": "google", "id": google["id"]}])
    assert r.json()["place_key"] == HOTEL and r.json()["place"]["phone"] == "(408) 551-0010"
    assert (await api.wait(job["job_id"], "done", "error"))["result"]["place_key"] == HOTEL


async def test_refusing_the_matched_google_listing_files_it_under_the_pasted_one(api):
    job = await api.ready(q=f"https://www.yelp.com/biz/{YELP_ALIAS}")
    done = await api.run(job, sources=[{"source": "yelp", "id": YELP_ID}])
    assert done["place_key"] == f"yelp_{YELP_ID}"
    assert done["place"]["website"] is None  # nothing left over from the listing that was refused


async def test_short_links_are_followed_on_google_only(api, world):
    short = "https://maps.app.goo.gl/AbC123"
    world.redirects = {short: f"https://www.google.com/maps/place/H/data=!1s{HOTEL_DATA_ID}"}
    assert (await api.ready(q=short))["place_key"] == HOTEL

    for elsewhere in ("http://169.254.169.254/latest", "https://169.254.169.254/latest", f"https://evil.example/!1s{HOTEL_DATA_ID}"):
        world.redirects = {short: elsewhere}
        world.requests.clear()
        assert (await api.post("/api/place", {"q": short})).status_code == 400
        assert [r.url.host for r in world.requests] == ["maps.app.goo.gl"]


async def test_at_most_four_hops(api, world):
    world.redirects = {f"https://goo.gl/{n}": f"https://goo.gl/{n + 1}" for n in range(9)}
    assert (await api.post("/api/place", {"q": "https://goo.gl/0"})).status_code == 400
    assert len(world.requests) == 4


async def test_suggest_with_google_and_without(api, world):
    first = (await api.get("/api/suggest", q="hotel val", st="session-token-1")).json()["results"]
    assert [x["name"] for x in first] == ["Hotel Valencia", "Hotel Valencia Riverwalk"]  # the street is not a business
    world.places_status = 500
    second = (await api.get("/api/suggest", q="hotel val")).json()["results"]
    assert second[0]["id"] == HOTEL and second[0]["rating"] == 4.6
    assert (await api.get("/api/suggest", q="ho")).json() == {"results": []}


async def test_a_google_failure_is_an_error_not_an_empty_business(api, world):
    world.fail["litescrape.google.maps.reviews"] = 502
    world.places_status = 500
    r = await api.post("/api/place", {"q": HOTEL})
    assert r.status_code == 502 and "again" in r.json()["error"]


@pytest.mark.parametrize("text", ["safelite.com", "www.safelite.com", "https://www.trustpilot.com/review/safelite.com"])
async def test_a_company_domain_is_found_under_either_spelling(api, text):
    job = await api.ready(q=text)
    pasted = job["sources"][0]
    assert (pasted["id"], pasted["reviews"], pasted["link"]) == ("www.safelite.com", 5313, "https://www.trustpilot.com/review/www.safelite.com")


@pytest.mark.parametrize("ident", ["https://maps.app.goo.gl/AbC123", f"https://www.google.com/maps/search/?api=1&query=x&query_place_id={HOTEL}", "safelite.com", YELP_ID, "x"])
async def test_only_a_google_id_can_be_picked(api, world, ident):
    r = await api.post("/api/place", {"pick": {"id": ident}})
    assert r.status_code == 400 and "Pick a business" in r.json()["error"] and world.requests == []


async def test_a_pick_keeps_what_the_fallback_search_knew(api, world):
    world.places_status = 500
    hit = (await api.get("/api/suggest", q="Safelite")).json()["results"][0]
    for pick in (hit, {"id": GLASS}):
        job = await api.ready(pick=pick)
        assert (job["place"]["name"], job["place"]["phone"], job["place"]["website"]) == ("Safelite AutoGlass", "(408) 555-0199", "https://www.safelite.com/")
        assert "trustpilot" in {e["source"] for e in job["sources"]}


async def test_a_bare_pick_is_described_by_its_reviews_page_when_places_is_down(api, world):
    world.places_status = 500
    job = await api.ready(pick={"id": GLASS})
    assert (job["place"]["name"], job["place"]["city"], job["place"]["category"]) == ("Safelite AutoGlass", "San Jose", "Glass repair service")


async def test_an_unusable_search_answer_is_an_error_and_not_remembered(api, world):
    world.places_status = 500
    real = world.t_crawl4ai_google_serp_maps
    world.t_crawl4ai_google_serp_maps = lambda p: {}
    assert (await api.get("/api/suggest", q="Safelite")).status_code == 502
    world.t_crawl4ai_google_serp_maps = real
    assert (await api.get("/api/suggest", q="Safelite")).json()["results"]


async def test_a_failed_read_is_not_called_a_listing_without_reviews(api, world):
    world.fail["crawl4ai.trustpilot.business.reviews"] = 503
    r = await api.post("/api/place", {"q": "safelite.com"})
    assert r.status_code == 502 and "could not be read" in r.json()["error"]
    world.fail.clear()
    r = await api.post("/api/place", {"q": "empty-company.com"})
    assert r.status_code == 502 and "returned no reviews" in r.json()["error"]


async def test_explicit_zero_trustpilot_listing_returns_no_reviews(api, world):
    world.t_crawl4ai_trustpilot_business_reviews = lambda p: {"rows": [], "data": {"meta": {"warnings": ["module: trustpilot-reviews: Zero · TrustScore 0 from 0 reviews"]}}}
    r = await api.post("/api/place", {"q": "zero-reviews.com"})
    assert r.status_code == 502 and "returned no reviews" in r.json()["error"]
