import sqlite3
import time

import pytest

from hamsa_backend.config import SCHEMA_VERSION
from hamsa_backend.db import Store

from .helpers import review, scored


def result(name="Hotel Valencia", tier="recommended", gap=0.5, city="San Jose", category="Hotel", at="2026-12-01T00:00:00+00:00", rating=4.0):
    return {
        "place": {"name": name, "address": "1 Main St", "city": city, "category": category}, "sources": [{"source": "google", "id": "x"}],
        "brief": {"verdict_tier": tier, "headline_recommendation": "Go", "calibrated_rating": rating},
        "numbers": {"listed_rating": 4.5, "inflation_gap": gap, "reviews_total": 2, "genuine_count": 1, "noise_filtered_count": 1},
        "evidence": {}, "reddit": [], "warnings": [], "generated_at": at}


def job(job_id="j1", stage="ready", **extra):
    return {"job_id": job_id, "place_key": "P", "stage": stage, "label": "x", "done": 0, "total": 0, "error": None, "created_at": time.time(),
            "place": {"name": "Ü"}, "sources": [{"source": "google"}], "searching": ["yelp"], "unsearched": [], "sample": None, "ident": {}, "warnings": [], **extra}


def test_wal_mode_and_schema_version(store):
    db = sqlite3.connect(store.path)
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()[0] == str(SCHEMA_VERSION) == "3"


def test_a_run_survives_a_round_trip(store):
    r = scored(review(1, stars=4, text="Müde", owner_reply={"text": "Thanks", "date": None}, likes=3, link="https://x"))
    store.save_run("P", [r], result())
    assert store.get_result("P")["brief"]["headline_recommendation"] == "Go"
    assert store.place_reviews("P") == [r]


def test_a_failed_write_leaves_nothing_behind(store):
    store.save_run("P", [scored(review(1))], result())
    broken = result()
    del broken["numbers"]["genuine_count"]
    with pytest.raises(KeyError):
        store.save_run("P", [scored(review(2))], broken)
    assert [r["id"] for r in store.place_reviews("P")] == ["google:1"]


def test_restart_ends_running_jobs_and_keeps_everything_else(settings):
    first = Store(settings.database)
    first.save_run("P", [scored(review(1))], result())
    for name, stage in (("a", "matching"), ("b", "working"), ("c", "ready"), ("d", "done")):
        first.save_job(job(name, stage))
    first.close()
    again = Store(settings.database)
    assert again.recover_jobs() == 2
    assert {n: again.get_job(n)["stage"] for n in "abcd"} == {"a": "error", "b": "error", "c": "ready", "d": "done"}
    assert "restarted" in again.get_job("b")["error"] and again.get_job("a")["searching"] == []
    assert again.get_job("c")["place"] == {"name": "Ü"}
    assert again.get_result("P")
    again.close()


def test_directory_filters_sorting_and_pages(store):
    store.save_run("A", [], result("Alpha 100% Motors", "high_risk", 1.4, "Gilroy", "Car dealer", "2026-12-01"))
    store.save_run("B", [], result("Beta Hotel", "recommended", 0.1, "San Jose", "Hotel", "2026-12-03"))
    store.save_run("C", [], result("Gamma Hotel", "recommended", -0.2, "San Jose", "Hotel", "2026-12-02"))

    def keys(**f):
        return [x["place_key"] for x in store.directory(**f)["results"]]

    assert keys() == ["B", "C", "A"]
    assert keys(q="hotel") == ["B", "C"] and keys(q="100%") == ["A"] and keys(q="%") == ["A"]
    assert keys(city="san jose") == ["B", "C"] and keys(category="Car dealer") == ["A"] and keys(verdict="high_risk") == ["A"]
    assert keys(min_gap=0.1) == ["B", "A"] and keys(max_gap=0.1) == ["B", "C"] and keys(min_gap=0, max_gap=1) == ["B"]
    assert keys(sort="gap") == ["A", "B", "C"] and keys(sort="name") == ["A", "B", "C"]
    page = store.directory(page=2, page_size=2)
    assert ([x["place_key"] for x in page["results"]], page["total"]) == (["A"], 3)


def test_review_filters(store):
    rows = [scored(review(1, stars=5, days_ago=1), "genuine_detailed", 0.9), scored(review(2, stars=1, days_ago=2, bucket="low_star", text="Broken lift"), "genuine_brief", 0.5),
            scored(review(3, stars=5, days_ago=3, source="yelp", photos=[{"photo_id": "x"}]), "generic", 0.1)]
    store.save_run("P", rows, result())

    def ids(**f):
        return [r["id"] for r in store.list_reviews("P", **f)["results"]]

    assert ids() == ["google:1", "google:2", "yelp:3"]
    assert ids(verdict="genuine") == ["google:1", "google:2"] and ids(verdict="generic") == ["yelp:3"]
    assert ids(source="yelp") == ids(has_photos=True) == ["yelp:3"] and ids(has_photos=False) == ["google:1", "google:2"]
    assert ids(stars=1) == ids(fetch_bucket="low_star") == ids(q="lift") == ["google:2"]
    assert ids(sort="weight") == ["google:1", "google:2", "yelp:3"] and ids(sort="oldest")[0] == "yelp:3"
    assert store.list_reviews("nowhere") is None


def test_old_cache_entries_are_not_served(store):
    store.cache_put("k", [1])
    assert store.cache_get("k") == [1]
    assert store.cache_get("k", max_age=-1) is None


def test_old_private_runs_go_but_the_latest_of_a_place_stays(store, monkeypatch):
    run = {"place": {}, "sources": [], "reddit": []}
    now = time.time()
    for name, place, age in (("a1", "A", 9e4), ("a2", "A", 8e4), ("b1", "B", 9e4), ("a3", "A", 60), ("c1", "C", 0)):
        monkeypatch.setattr("hamsa_backend.db.time.time", lambda age=age: now - age)
        store.save_focused_run(name, place, [scored(review(1))], run)
    assert [bool(store.place_reviews(p, j)) for p, j in (("A", "a1"), ("A", "a2"), ("B", "b1"), ("A", "a3"), ("C", "c1"))] == [False, False, True, True, True]
    assert store.evidence_run("A")["run_id"] == "a3" and store.evidence_run("A", "a1") is None


def test_only_a_finished_job_opens_the_public_evidence(store):
    store.save_run("P", [scored(review(1))], result())
    for stage in ("matching", "ready", "working", "error", "done"):
        store.save_job(job(stage, stage))
    assert [s for s in ("matching", "ready", "working", "error", "done") if store.evidence_run("P", s)] == ["done"]


def test_from_env_preserves_explicit_treg_org_when_token_uses_cli(tmp_path, monkeypatch):
    import json
    from hamsa_backend.config import Settings

    home = tmp_path / "home"
    cfg = home / ".treg" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"token": "cli-tok", "active_org": "cli-org"}))
    monkeypatch.setattr("hamsa_backend.config.Path.home", lambda: home)
    monkeypatch.setattr("hamsa_backend.config.REPO_ROOT", tmp_path)
    monkeypatch.delenv("TREG_TOKEN", raising=False)
    monkeypatch.setenv("TREG_ORG", "chosen-org")
    s = Settings.from_env()
    assert (s.treg_token, s.treg_org) == ("cli-tok", "chosen-org")
