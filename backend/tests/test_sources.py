import pytest

from hamsa_backend.sources import extra_sites, norm_trustpilot, norm_yelp, norm_yelp_fallback

from .fakes import GLASS, HOTEL, YELP_ID

PLACE = {"name": "Hotel Valencia", "city": "San Jose", "address": "355 Santana Row, San Jose", "phone": "(408) 551-0010", "category": "Hotel"}


@pytest.mark.parametrize("category,sites", [
    ("Hotel", {"tripadvisor"}), ("Italian restaurant", {"tripadvisor"}), ("Art museum", {"tripadvisor"}), ("Restaurants", {"tripadvisor"}),
    ("Glass repair service", {"trustpilot"}), ("Used car dealer", {"trustpilot"}), ("Insurance agency", {"trustpilot"}), ("Dentist", set()), (None, set())])
def test_the_listing_category_picks_the_extra_sites(category, sites):
    assert extra_sites(category) == sites


async def test_a_service_brand_adds_trustpilot(api):
    job = await api.ready(pick={"id": GLASS, "name": "Safelite AutoGlass"})
    tp = next(e for e in job["sources"] if e["source"] == "trustpilot")
    assert (tp["id"], tp["name"], tp["rating"], tp["reviews"], tp["selected"]) == ("www.safelite.com", "Safelite", 4.5, 5313, True)
    assert not any(e["source"] == "tripadvisor" for e in job["sources"])


async def test_yelp_is_chosen_only_on_the_same_phone(reader):
    exact = await reader.find_yelp("Hotel Valencia", "San Jose", "4085510010")
    assert [(e["id"], e["selected"]) for e in exact] == [(YELP_ID, True)]
    assert [e["selected"] for e in await reader.find_yelp("Hotel Valencia", "San Jose", "4080000000")] == [False, False]


async def test_tripadvisor_keeps_the_same_city(reader):
    found = await reader.find_tripadvisor(PLACE)
    assert [(e["id"], e["selected"]) for e in found] == [("225", True)]


async def test_a_failed_search_is_reported_as_not_searched(api, world):
    world.fail["litescrape.yelp.business.search"] = 502
    job = await api.ready(pick={"id": HOTEL})
    assert job["unsearched"] == ["yelp"] and job["searching"] == []


def test_trustpilot_author_fields_and_stable_ids():
    row = {"author": "Ann", "author_country": "US", "author_review_count": 7, "date": "2026-12-01T10:00:00Z", "experience_date": "2026-11-30", "rating": 2,
           "title": "Late", "text": "Two hours late", "likes": 3, "verified": True}
    r = norm_trustpilot(row)
    assert (r["author"]["reviews"], r["author"]["facts"], r["likes"], r["stars"]) == (7, {"From": "US"}, 3, 2)
    assert r["facts"] == {"Verified by Trustpilot": True, "Date of experience": "2026-11-30"}
    assert r["id"] == norm_trustpilot(dict(row))["id"] != norm_trustpilot({**row, "text": "Other"})["id"]


@pytest.mark.parametrize("author,name", [("Ann", "Ann"), ({"name": "Ann", "location": "SF"}, "Ann"), (None, None)])
def test_both_shapes_of_a_yelp_author(author, name):
    assert norm_yelp_fallback({"review_id": "1", "date": "2026-12-01", "rating": 4, "text": "x", "author": author})["author"]["name"] == name


async def test_reviewer_history_keeps_its_text(api, world):
    found = (await api.get("/api/reviewer", id="123456789012")).json()
    assert [r["snippet"][:4] for r in found["reviews"]] == ["Here", "xxxx"] and len(found["reviews"][1]["snippet"]) == 500
    await api.get("/api/reviewer", id="123456789012")
    assert len(world.used("litescrape.google.maps.contributor_reviews")) == 1
    assert (await api.get("/api/reviewer", id="12; DROP")).status_code == 422


async def test_reddit_is_filtered_read_and_filtered_again(api, world):
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    posts = done["result"]["reddit"]
    details = [c["post_id"] for c in world.used("tikhub.reddit-app-fetch-post-details")]
    assert len(details) == 5 and "t3_p2" not in details  # "Best oranges" fails on its title; at most five are opened
    assert len(posts) == 4 and "p1" not in {p["id"] for p in posts}  # its text turned out to be about Spain
    assert all(p["content_state"] == "full_text" and p["comments"][0]["text"] == "Same here in November." for p in posts)
    assert world.used("crawl4ai.reddit.search.posts")[0]["query"] == '"Hotel Valencia" San Jose'


async def test_reddit_posts_that_cannot_be_opened_say_so(reader, world):
    world.fail["tikhub.reddit-app-fetch-post-details"] = world.fail["crawl4ai.reddit.post.comments"] = 502
    post = (await reader.search_reddit(PLACE))[0]
    read = await reader.read_reddit_post(post)
    assert (read["content_state"], read["body"], read["comments"]) == ("title_only", None, [])


async def test_one_dead_site_is_a_warning_and_all_dead_is_an_error(api, world):
    world.fail["litescrape.tripadvisor.business.reviews"] = 502
    done = await api.run(await api.ready(pick={"id": HOTEL}))
    assert done["stage"] == "done" and "Tripadvisor could not be read, so this brief leaves it out." in done["warnings"]
    job = await api.ready(q=GLASS)
    world.fail["litescrape.google.maps.reviews"] = world.fail["crawl4ai.trustpilot.business.reviews"] = 502
    done = await api.run(job)
    assert done["stage"] == "error" and "None of the review sites answered" in done["error"]


@pytest.mark.parametrize("site,endpoint", [("yelp", "t_litescrape_yelp_business_search"), ("tripadvisor", "t_litescrape_tripadvisor_search_general")])
async def test_an_unusable_search_page_is_not_a_missing_business(api, world, site, endpoint):
    setattr(world, endpoint, lambda p: {})
    assert (await api.ready(pick={"id": HOTEL}))["unsearched"] == [site]
    setattr(world, endpoint, lambda p: {"organic_results": [], "search_results": []})
    job = await api.ready(pick={"id": HOTEL})
    assert job["unsearched"] == [] and site not in {e["source"] for e in job["sources"]}


def test_yelps_other_field_names_are_read():
    r = norm_yelp({"id": "1", "rating": 4, "date": "2026-12-01", "responses": [{"text": "Please call", "date": "2026-10-23T01:00:00"}], "images": ["https://s3-media0.fl.yelpcdn.com/a.jpg"]})
    assert (r["owner_reply"], r["photos"]) == ({"text": "Please call", "date": "2026-10-23"}, ["https://s3-media0.fl.yelpcdn.com/a.jpg"])
    f = norm_yelp_fallback({"id": "2", "rating": 4, "date": "2026-12-01", "text": "x", "images": ["https://s3-media0.fl.yelpcdn.com/b.jpg"]})
    assert (f["id"], f["photos"]) == ("yelp:2", ["https://s3-media0.fl.yelpcdn.com/b.jpg"])


def rename_trustpilot(world, empty):
    """`empty` is a listing with no reviews; safelite.com holds the real one."""
    page = world.t_crawl4ai_trustpilot_business_reviews
    nothing = {"rows": [], "data": {"meta": {"warnings": ["x: Safelite · TrustScore 0.0 from 0 reviews", "x: 0 reviews kept (0 reviews match)"]}}}
    world.t_crawl4ai_trustpilot_business_reviews = lambda p: nothing if p["domain"] == empty else page({**p, "domain": "www.safelite.com"})


async def test_an_empty_trustpilot_listing_does_not_hide_the_other_spelling(api, world):
    rename_trustpilot(world, "www.safelite.com")
    for request in ({"pick": {"id": GLASS}}, {"q": "https://www.trustpilot.com/review/www.safelite.com"}):
        tp = next(e for e in (await api.ready(**request))["sources"] if e["source"] == "trustpilot")
        assert (tp["id"], tp["reviews"], tp["selected"]) == ("safelite.com", 5313, True)


async def test_find_trustpilot_keeps_listing_when_rows_exist_without_total(reader, world):
    real = world.t_crawl4ai_trustpilot_business_reviews
    world.t_crawl4ai_trustpilot_business_reviews = lambda p: {**real(p), "data": {"meta": {"warnings": []}}}
    found = await reader.find_trustpilot({"website": "https://www.safelite.com/"})
    assert len(found) == 1 and found[0]["reviews"] is None and found[0]["selected"] is True


async def test_a_yelp_search_without_a_match_is_asked_once(reader, world):
    world.t_litescrape_yelp_business_search = lambda p: {"organic_results": []}
    assert await reader.find_yelp("Hotel Valencia", "San Jose") == []
    assert reader.store.calls_today("treg") == 1
