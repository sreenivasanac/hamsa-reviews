import copy

import pytest

from hamsa_backend.forensics import analyse, build_evidence
from hamsa_backend.system1 import build_state

from .helpers import NOW, review, scored

PLACE = {"name": "Nissan of Gilroy", "category": "Nissan dealer", "data_id": "0xaaaaaa:0xbbbbbb"}



def test_even_number_of_weeks_uses_the_true_median():
    # ISO weeks holding 1, 2, 4 and 9 reviews: the median is (2 + 4) / 2 = 3, not the upper middle 4.
    rows, n = [], 0
    for weeks_ago, count in ((1, 9), (2, 1), (3, 4), (4, 2)):
        for _ in range(count):
            rows.append(review(n := n + 1, days_ago=7 * weeks_ago))
    facts, summary = analyse(PLACE, rows, {}, {})
    assert summary["sources"]["google"]["typical_week_count"] == 3
    assert facts["google:1"]["week_review_count"] == 9
    assert facts["google:1"]["week_burst_ratio"] == 3.0


def test_low_star_probe_never_moves_business_statistics():
    recent = [review(n, stars=s, days_ago=n * 3, author={"reviews": d}) for n, (s, d) in enumerate([(5, 1), (4, 30), (5, 1), (1, 40), (5, 3), (4, 9)], 1)]
    probe = [review(100 + n, stars=1, days_ago=4, bucket="low_star", author={"reviews": 1}) for n in range(12)]
    alone, summary = analyse(PLACE, recent, {}, {})
    mixed, mixed_summary = analyse(PLACE, recent + probe, {}, {})
    assert mixed_summary == summary
    assert {k: mixed[k] for k in alone} == alone
    assert summary["star_distribution"] == {"1": 1, "2": 0, "3": 0, "4": 2, "5": 3}
    assert summary["four_star_share"] == pytest.approx(0.333)
    assert summary["star_gap_1rev_minus_21plus"] == 2.5  # mean(5, 5) - mean(4, 1)


def test_low_star_review_older_than_the_recent_sample_has_no_invented_week_count():
    facts, _ = analyse(PLACE, [review(1, days_ago=3), review(2, days_ago=9), review(3, stars=1, days_ago=900, bucket="low_star")], {}, {})
    assert facts["google:3"]["week_review_count"] is None
    assert facts["google:3"]["week_burst_ratio"] is None


def test_ten_minute_cluster_counts_neighbours_and_skips_date_only_reviews():
    rows = [review(1, at="2026-12-01T10:00:00Z"), review(2, at="2026-12-01T10:09:59Z"), review(3, at="2026-12-01T10:20:01Z"), review(4, at="2026-12-01")]
    facts, summary = analyse(PLACE, rows, {}, {})
    assert [facts[f"google:{n}"]["reviews_within_10min"] for n in (1, 2, 3, 4)] == [1, 1, 0, None]
    assert summary["batch_10min_reviews"] == 2


def test_volume_scope_separates_national_from_single_location():
    rows = [review(1), review(2, source="trustpilot"), review(3, source="yelp")]
    facts, _ = analyse(PLACE, rows, {}, {"google": {"reviews": 5000}, "yelp": {"reviews": 79}})
    assert facts["trustpilot:2"]["volume_scope"] == "national_brand"
    assert facts["google:1"]["volume_scope"] == "national_brand"
    assert facts["yelp:3"]["volume_scope"] == "single_location"


def test_expected_reviews_per_day_describes_normal_volume():
    rows = [review(n, days_ago=n) for n in range(11)]  # 11 reviews across 10 days
    assert analyse(PLACE, rows, {}, {})[1]["sources"]["google"]["expected_reviews_per_day"] == 1.1


def test_reviewer_history_excludes_this_business_and_names_shared_places():
    history = {
        "1000000001": [
            {"place": "Renamed since", "data_id": "0xaaaaaa:0xbbbbbb", "type": "Car dealer", "stars": 1, "snippet": "same place by id"},
            {"place": "NISSAN of Gilroy!", "data_id": None, "type": "Car dealer", "stars": 1, "snippet": "same place by name"},
            {"place": "Costco", "data_id": "0x1", "type": "Store", "stars": 4, "snippet": "Cheap petrol"},
            {"place": "Supercuts", "data_id": "0x2", "type": "Salon", "stars": 2, "snippet": "Uneven cut"},
        ],
        "1000000002": [{"place": "Costco", "data_id": "0x1", "type": "Store", "stars": 5, "snippet": "Fine"}],
    }
    facts, summary = analyse(PLACE, [review(1), review(2)], history, {})
    f = facts["google:1"]
    assert (f["other_reviews_count"], f["other_reviews_avg_stars"], f["other_reviews_distinct_categories"]) == (2, 3.0, 2)
    assert [o["place"] for o in f["other_reviews_sample"]] == ["Costco", "Supercuts"]
    assert f["other_reviews_sample"][0]["snippet"] == "Cheap petrol"
    assert f["co_reviewed_businesses"] == [{"place": "Costco", "shared_reviewers": 2}]
    assert summary["co_reviewed_businesses"] == [{"place": "Costco", "shared_reviewers": 2}]


def test_model_sees_owner_reply_text_date_and_facts_only():
    r = review(1, owner_reply={"text": "Sorry, call us", "date": "2026-12-20"})
    facts, _ = analyse(PLACE, [r], {}, {})
    state = build_state(PLACE, r, facts[r["id"]])
    assert state["review"]["owner_reply"] == {"text": "Sorry, call us", "date": "2026-12-20"}
    assert state["forensics"]["volume_scope"] == "single_location"
    assert not any("suspicious" in k or "fake" in k for k in state["forensics"])


def evidence_rows():
    return [
        scored(review(1, stars=5, days_ago=20), "genuine_detailed", 1.0),
        scored(review(2, stars=2, days_ago=250), "genuine_brief", 0.5),
        scored(review(3, stars=4, days_ago=500, photos=[{"photo_id": "p"}]), "genuine_detailed", 1.0),
        scored(review(4, stars=5, days_ago=21), "staff_solicited", 0.25),
        scored(review(5, stars=5, days_ago=22), "empty", 0.0),
    ]


def test_evidence_numbers_and_recency_splits():
    numbers, evidence = build_evidence(evidence_rows(), {"google": {"rating": 4.6, "reviews": 900}}, {}, NOW)
    assert (numbers["reviews_total"], numbers["genuine_count"], numbers["noise_filtered_count"]) == (5, 3, 2)
    assert numbers["listed_rating"] == 4.6
    assert evidence["star_distribution"]["genuine"] == {"1": 0, "2": 1, "3": 0, "4": 1, "5": 1}
    t = evidence["rating_transparency"]
    assert (t["all_reviews"], t["genuine_only"], t["genuine_without_4_star"], t["photo_backed_genuine"]) == (4.2, 3.67, 3.5, 4.0)
    assert t["photo_backed_count"] == 1
    assert t["weighted"] == 4.09  # (5*1 + 2*.5 + 4*1 + 5*.25) / 2.75
    splits = evidence["recency_splits"]
    assert [(splits[k]["reviews"], splits[k]["genuine"], splits[k]["genuine_mean"]) for k in ("last_6_months", "6_12_months", "older")] == [
        (3, 1, 5.0), (1, 1, 2.0), (1, 1, 4.0)]


def test_evidence_ignores_the_low_star_probe_but_reports_its_size():
    rows = evidence_rows()
    numbers, evidence = build_evidence(rows, {}, {}, NOW)
    probe = [scored(review(50 + n, stars=1, bucket="low_star")) for n in range(4)]
    with_probe, evidence_probe = build_evidence(copy.deepcopy(rows) + probe, {}, {}, NOW)
    assert evidence_probe == evidence
    assert with_probe.pop("targeted_low_star_reviews_read") == 4 and numbers.pop("targeted_low_star_reviews_read") == 0
    assert with_probe == numbers


def test_a_targeted_reviewers_history_changes_only_their_own_facts():
    cafe = [{"place": "Cafe", "data_id": "0x1", "type": "Cafe", "stars": 4}]
    recent, probe = [review(1)], [review(2, stars=1, days_ago=900, bucket="low_star")]
    alone, summary = analyse(PLACE, recent, {"1000000001": cafe}, {})
    mixed, mixed_summary = analyse(PLACE, recent + probe, {"1000000001": cafe, "1000000002": cafe}, {})
    assert mixed_summary == summary and summary["histories_loaded"] == 1
    assert mixed["google:1"] == alone["google:1"]
    assert mixed["google:2"]["history_available"] and mixed["google:2"]["other_reviews_count"] == 1


def test_a_ten_minute_count_is_unknown_outside_the_sampled_period():
    facts, _ = analyse(PLACE, [review(1, days_ago=3), review(3, stars=1, days_ago=900, bucket="low_star")], {}, {})
    assert facts["google:3"]["reviews_within_10min"] is None and facts["google:1"]["reviews_within_10min"] == 0


async def test_targeted_reviewers_never_take_a_lookup_from_recent_ones(reader, world):
    place = {"name": "Hotel Valencia"}
    recent = [review(n, stars=4, days_ago=n, text="word " * 35) for n in range(40)]
    probe = [review(100 + n, stars=1, days_ago=900 + n, bucket="low_star") for n in range(20)]

    async def facts_of(rows):
        histories, missed = await reader.histories(place, rows, {}, lambda d, t: None)
        assert missed == 0
        facts, summary = analyse(place, rows, histories, {})
        return {r["id"]: facts[r["id"]] for r in rows if r["fetch_bucket"] == "recent"}, summary, histories

    alone, mixed = await facts_of(recent), await facts_of(recent + probe)
    assert mixed == alone and alone[1]["histories_loaded"] == 40
    _, _, spare = await facts_of(recent[:30] + probe)
    assert len(spare) == 40  # what the recent reviewers leave goes to the targeted ones
