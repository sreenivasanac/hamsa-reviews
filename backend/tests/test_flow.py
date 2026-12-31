"""The whole API over a faked outside world: pick a business, price it, run it, read the brief."""
from .fakes import HOTEL, shown_reviews


async def test_a_picked_business_ends_in_a_public_brief(api, world):
    job = await api.ready(pick={"id": HOTEL, "name": "Hotel Valencia"})
    assert {(e["source"], e["selected"]) for e in job["sources"]} == {("google", True), ("yelp", True), ("tripadvisor", True)}
    done = await api.run(job)
    assert (done["stage"], done["error"], done["warnings"]) == ("done", None, [])
    result = done["result"]
    assert result["brief"]["noise_removed_note"].startswith("3.7★ calibrated (4.6★ listed · ")
    assert result["numbers"]["inflation_gap"] == 0.9
    assert result["numbers"]["listed_rating"] == 4.6
    assert result["numbers"]["judge_model"] == "jev-1.16.0"
    assert (await api.get(f"/api/result/{HOTEL}")).json() == result
    assert {s["source"]: s["blend_applied"] for s in result["sources"]} == {"google": True, "yelp": False, "tripadvisor": False}
    # only genuine-tagged reviews reached the verdict model
    prompt = world.verdict_requests[0][3]["messages"][0]["content"]
    assert shown_reviews(prompt) and not any(mark in prompt for mark in ("[ai]", "[staff]", "[generic]"))
