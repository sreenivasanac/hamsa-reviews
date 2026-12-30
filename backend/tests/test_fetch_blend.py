import pytest

from hamsa_backend.errors import SourceFetchError

from .fakes import HOTEL, YELP_ALIAS, YELP_ID

GOOGLE = {"source": "google", "id": HOTEL}
YELP = {"source": "yelp", "id": YELP_ID, "alias": YELP_ALIAS}
REVIEWS = "litescrape.google.maps.reviews"


def buckets(got):
    return [sum(r["fetch_bucket"] == b for r in got["reviews"]) for b in ("recent", "low_star")]


async def test_a_long_google_listing_is_read_80_20(reader, world):
    got = await reader.read(GOOGLE, 200)
    # 40 lowest of 400 (1-star every 10th): the 24 older than the newest 160 are new, the other 16 were already read
    assert buckets(got) == [160, 24]
    assert got["blend_applied"] and got["complete"] and got["warnings"] == []
    assert len({r["id"] for r in got["reviews"]}) == 184
    assert {c["sort_by"] for c in world.used(REVIEWS)} == {"newestFirst", "ratingLow"}
    assert all(r["stars"] <= 3 for r in got["reviews"] if r["fetch_bucket"] == "low_star")


async def test_a_listing_that_fits_is_read_whole_without_a_probe(reader, world):
    world.google_total = 150
    got = await reader.read(GOOGLE, 200)
    assert buckets(got) == [150, 0] and not got["blend_applied"] and got["exhausted"]
    assert {c["sort_by"] for c in world.used(REVIEWS)} == {"newestFirst"}


async def test_yelp_uses_its_own_sort_names(reader, world):
    got = await reader.read(YELP, 50)
    assert buckets(got) == [40, 5]  # of the 10 lowest (nine 1-star, one 2-star) five are among the newest 40
    assert [c["sortby"] for c in world.used("litescrape.yelp.business.reviews")] == ["date_desc", "rating_asc"]


@pytest.mark.parametrize("entry,endpoint,param,value,label", [
    (GOOGLE, REVIEWS, "sort_by", "ratingLow", "Google Maps"), (YELP, "litescrape.yelp.business.reviews", "sortby", "rating_asc", "Yelp")])
async def test_a_failed_low_star_read_is_said_and_not_cached(reader, world, entry, endpoint, param, value, label):
    world.fail[endpoint] = lambda p: 503 if p.get(param) == value else None
    got = await reader.read(entry, 50)
    assert got["warnings"] == [f"{label} low-star blend unavailable; showing newest reviews only."]
    assert buckets(got) == [40, 0]
    world.fail.clear()
    assert (await reader.read(entry, 50))["blend_applied"]


async def test_a_failed_first_page_is_an_error(reader, world):
    world.fail[REVIEWS] = 502
    with pytest.raises(SourceFetchError):
        await reader.read(GOOGLE, 200)
    world.fail.clear()
    assert (await reader.read(GOOGLE, 200))["complete"]


async def test_a_page_that_fails_midway_is_partial_and_not_cached(reader, world):
    world.fail[REVIEWS] = lambda p: 502 if p.get("next_page_token") == "120" else None
    got = await reader.read(GOOGLE, 200)
    assert not got["complete"] and "stopped answering partway; 120 of its reviews" in got["warnings"][0]
    world.fail.clear()
    assert buckets(await reader.read(GOOGLE, 200))[0] == 160


async def test_a_complete_read_is_reused_and_trimmed_to_the_price_shown(reader, world):
    await reader.read(GOOGLE, 200)
    calls = len(world.calls)
    again = await reader.read(GOOGLE, 100)
    assert len(world.calls) == calls
    assert buckets(again) == [80, 12]  # of the 20 lowest, eight are among the newest 80


async def test_yelp_falls_back_with_a_warning(reader, world):
    world.fail["litescrape.yelp.business.reviews"] = 502
    got = await reader.read(YELP, 100)
    assert buckets(got) == [20, 0] and not got["blend_applied"] and not got["complete"]
    assert "20 newest reviews only" in got["warnings"][0]


async def test_tripadvisor_and_trustpilot_have_no_low_star_slice(reader, world):
    ta = await reader.read({"source": "tripadvisor", "id": "225"}, 40)
    tp = await reader.read({"source": "trustpilot", "id": "www.safelite.com"}, 500)
    assert buckets(ta) == [40, 0] and buckets(tp) == [200, 0]  # Trustpilot is held to 200
    assert not ta["blend_applied"] and not tp["blend_applied"] and ta["warnings"] == tp["warnings"] == []
    assert max(int(c["num"]) for c in world.used("litescrape.tripadvisor.business.reviews")) == 20


def change_google_pages(world, change):
    """Pass every Google review page through `change(parameters, page)`."""
    page = world.t_litescrape_google_maps_reviews
    world.t_litescrape_google_maps_reviews = lambda p: change(p, page(p))


def labelled(got):
    return [(r["id"], r["fetch_bucket"]) for r in got["reviews"]]


@pytest.mark.parametrize("total", [400, 1200])
async def test_a_warm_read_gives_the_same_blend_as_a_cold_one(reader, world, total):
    world.google_total = total
    cold = await reader.read(GOOGLE, 100)
    longer = await reader.read(GOOGLE, 500)
    calls = len(world.calls)
    assert labelled(await reader.read(GOOGLE, 100)) == labelled(cold)
    assert labelled(await reader.read(GOOGLE, 500)) == labelled(longer) and len(world.calls) == calls


async def test_an_empty_page_before_the_window_is_full_is_not_the_end_of_the_listing(reader, world):
    world.google_total = 1200
    change_google_pages(world, lambda p, r: {**r, "reviews": [], "pagination": {}} if p.get("next_page_token") == "360" and p["sort_by"] == "newestFirst" else r)
    got = await reader.read(GOOGLE, 500)
    assert buckets(got)[0] == 360 and buckets(got)[1] > 0
    assert not got["complete"] and not got["exhausted"] and "partway; 360" in got["warnings"][0]
    assert reader.store.cache_get(f"reviews:google:{HOTEL}") is None


async def test_a_last_page_that_fills_the_window_does_not_cancel_the_low_star_slice(reader, world):
    world.google_total = 1200
    change_google_pages(world, lambda p, r: {**r, "pagination": {}} if p.get("next_page_token") == "380" else r)
    got = await reader.read(GOOGLE, 500)
    assert buckets(got)[0] == 400 and buckets(got)[1] > 0


@pytest.mark.parametrize("how", ["empty", "error"])
async def test_a_low_star_read_cut_short_says_how_much_was_kept(reader, world, how):
    world.google_total = 1200
    if how == "empty":
        change_google_pages(world, lambda p, r: {**r, "reviews": []} if p["sort_by"] == "ratingLow" and "next_page_token" in p else r)
    else:
        world.fail[REVIEWS] = lambda p: 502 if p["sort_by"] == "ratingLow" and "next_page_token" in p else None
    got = await reader.read(GOOGLE, 750)
    recent, low = buckets(got)
    assert (recent, low) == (600, 40)
    assert len(got["warnings"]) == 1 and "40 more of them" in got["warnings"][0] and "newest reviews only" not in got["warnings"][0]
    assert not got["complete"] and reader.store.cache_get(f"lowest:google:{HOTEL}") is None


async def test_the_cap_holds_when_the_site_does_not_say_how_many_reviews_there_are(reader, world):
    world.google_total = 1200
    change_google_pages(world, lambda p, r: {**r, "place_info": {k: v for k, v in r["place_info"].items() if k != "reviews"}})
    got = await reader.read(GOOGLE, 100)
    assert buckets(got)[0] == 80 and 0 < buckets(got)[1] <= 20


@pytest.mark.parametrize("read", ["read", "probe"])
async def test_a_page_without_one_usable_review_is_a_failure(reader, world, read):
    change_google_pages(world, lambda p, r: {"place_info": {"reviews": 1}, "reviews": [{"review_id": "1", "snippet": "lost rating"}]})
    with pytest.raises(SourceFetchError) as e:
        await getattr(reader, read)(GOOGLE, 100)
    assert "could not be read" in str(e.value)


async def test_a_site_that_repeats_a_page_does_not_loop(reader, world):
    first = world.t_litescrape_google_maps_reviews({"place_id": HOTEL, "sort_by": "newestFirst", "num": "100"})
    change_google_pages(world, lambda p, r: first)
    got = await reader.read(GOOGLE, 200)
    assert not got["complete"] and len([p for p in world.used(REVIEWS) if p["sort_by"] == "newestFirst"]) == 2


def without_total(world, site):
    name, block, field = {"google": ("t_litescrape_google_maps_reviews", "place_info", "reviews"),
                          "yelp": ("t_litescrape_yelp_business_reviews", "search_information", "total_results")}[site]
    page = getattr(world, name)

    def change(p):
        r = page(p)
        return {**r, block: {k: v for k, v in r[block].items() if k != field}}

    setattr(world, name, change)


async def test_an_empty_continuation_is_not_the_end_even_close_to_the_total(reader, world):
    change_google_pages(world, lambda p, r: {**r, "reviews": [], "pagination": {}} if p.get("next_page_token") == "360" else r)
    got = await reader.read(GOOGLE, 500)
    assert buckets(got)[0] == 360 and not got["complete"] and not got["exhausted"] and "partway; 360" in got["warnings"][0]
    world.calls.clear()
    await reader.read(GOOGLE, 500)
    assert len(world.used(REVIEWS)) > 1  # asked for again, not served from the cache


@pytest.mark.parametrize("second,ends", [("invalid", False), ("repeated", False), ("empty", True)])
async def test_an_offset_page_without_a_total_ends_the_listing_only_when_it_is_empty(reader, world, second, ends):
    without_total(world, "yelp")
    page = world.t_litescrape_yelp_business_reviews
    first = page({"num": "49"})["reviews"]
    rows = {"invalid": [{"id": "invalid"}], "repeated": first, "empty": []}[second]
    world.t_litescrape_yelp_business_reviews = lambda p: {**page(p), "reviews": rows} if int(p.get("start", 0)) and p["sortby"] == "date_desc" else page(p)
    got = await reader.read(YELP, 500)
    assert (buckets(got)[0], got["complete"], got["exhausted"], got["warnings"] == []) == (49, ends, ends, ends)


@pytest.mark.parametrize("entry,site,total,caps", [
    (GOOGLE, "google", 190, (200, 500)), (GOOGLE, "google", 1200, (100, 500)), (GOOGLE, "google", 400, (500, 1500)), (GOOGLE, "google", 450, (500, 1500)),
    (GOOGLE, "google", 200, (200, 500)), (YELP, "yelp", 90, (100, 200)), (YELP, "yelp", 90, (50, 200))])
@pytest.mark.parametrize("total_known", [True, False])
@pytest.mark.parametrize("ties", ["newest first", "oldest first"])
async def test_what_was_read_before_never_changes_the_blend(reader, world, entry, site, total, caps, total_known, ties):
    world.google_total = total
    if not total_known:
        without_total(world, site)
    if ties == "oldest first":
        order = world._stars
        world._stars = lambda n, low_first: sorted(order(n, False), key=lambda x: (x[1], -x[0])) if low_first else order(n, False)
    cap, larger = caps
    cold = await reader.read(entry, cap)
    longer = await reader.read(entry, larger)
    calls = len(world.calls)
    assert labelled(await reader.read(entry, cap)) == labelled(cold)
    assert labelled(await reader.read(entry, larger)) == labelled(longer) and len(world.calls) == calls
    assert cold["complete"] and longer["complete"] and len(cold["reviews"]) <= cap

    with reader.store.write() as db:  # and with the larger read first
        db.execute("DELETE FROM source_cache")
    assert labelled(await reader.read(entry, larger)) == labelled(longer)
    assert labelled(await reader.read(entry, cap)) == labelled(cold)
