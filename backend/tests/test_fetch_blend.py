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
    assert buckets(again) == [80, 20]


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
