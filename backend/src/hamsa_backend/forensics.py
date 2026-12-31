"""Plain cross-review facts and averages. Nothing here decides whether a review is genuine: the models do.

Business-level statistics use only the contiguous newest-first sample (`fetch_bucket == "recent"`). The low-star slice is
a targeted probe for recurring problems; counting it would drag every rating and weekly baseline down.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from statistics import median
from typing import Any

from . import config as c

Review = dict[str, Any]
Histories = dict[str, list[dict[str, Any]]]
DEPTHS = (("1", 1, 1), ("2-5", 2, 5), ("6-20", 6, 20), ("21+", 21, None))


def timestamp(value: str | None) -> float | None:
    """Seconds since the epoch, or None for a date without a time of day."""
    if not value or len(value) <= 10:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00").replace(" +", "+"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


def day(r: Review) -> date | None:
    try:
        return date.fromisoformat((r.get("date") or "")[:10])
    except ValueError:
        return None


def week(d: date) -> str:
    return d.strftime("%G-W%V")


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def stars_of(rows: list[Review]) -> dict[str, int]:
    counts = Counter(r["stars"] for r in rows)
    return {str(s): counts[s] for s in range(1, 6)}


def plain_name(name: str | None) -> str:
    return "".join(ch for ch in (name or "").casefold() if ch.isalnum())


def recent_only(reviews: list[Review]) -> list[Review]:
    return [r for r in reviews if r["fetch_bucket"] == "recent"]


def other_places(place: dict[str, Any], histories: Histories) -> Histories:
    """Each reviewer's reviews of places other than this one (same map id, or the same name)."""
    here_id, here_name = place.get("data_id"), plain_name(place.get("name"))

    def is_here(o: dict[str, Any]) -> bool:
        return bool(here_id and o.get("data_id") == here_id) or bool(here_name and plain_name(o.get("place")) == here_name)

    return {cid: [o for o in rows if not is_here(o)] for cid, rows in histories.items()}


def _shared_places(others: Histories) -> dict[str, tuple[str, set[str]]]:
    """Places reviewed by two or more of this business's reviewers: {place id: (name, reviewer ids)}."""
    seen: dict[str, tuple[str, set[str]]] = {}
    for cid, rows in others.items():
        for o in rows:
            if o.get("place"):
                seen.setdefault(o.get("data_id") or plain_name(o["place"]), (o["place"], set()))[1].add(cid)
    return {k: v for k, v in seen.items() if len(v[1]) >= 2}


def _source_baseline(rows: list[Review], source: str, listed_total: int | None) -> dict[str, Any]:
    days = sorted(d for r in rows if (d := day(r)))
    weeks = Counter(map(week, days))
    national = source == "trustpilot" or (listed_total or 0) >= c.NATIONAL_BRAND_REVIEWS
    peak = max(weeks.values(), default=0)
    typical = median(weeks.values()) if weeks else None
    return {
        "reviews": len(rows),
        "mean_stars": mean([r["stars"] for r in rows]),
        "typical_week_count": typical,
        "peak_week_count": peak,
        "peak_week_burst_ratio": round(peak / typical, 2) if typical else None,
        "volume_scope": "national_brand" if national else "single_location",
        "expected_reviews_per_day": round(len(days) / max(1, (days[-1] - days[0]).days), 2) if days else None,
        "sample_from": days[0].isoformat() if days else None,
        "sample_to": days[-1].isoformat() if days else None,
    }


def analyse(place: dict[str, Any], reviews: list[Review], histories: Histories, listings: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """({review id: facts for the judging model}, business-level summary)."""
    recent = recent_only(reviews)
    others = other_places(place, histories)
    # A reviewer looked up only for a targeted low-star review informs that review, never the business-level picture
    recent_ids = {str(r["author"].get("id") or "") for r in recent if r["source"] == "google"}
    recent_others = {cid: rows for cid, rows in others.items() if cid in recent_ids}
    shared = _shared_places(recent_others)
    shared_names = sorted(({"place": name, "shared_reviewers": len(ids)} for name, ids in shared.values()), key=lambda x: (-x["shared_reviewers"], x["place"]))

    sources = {}
    weeks: dict[str, Counter] = {}
    days: dict[str, Counter] = {}
    moments: dict[str, list[tuple[str, float]]] = {}
    for s in {r["source"] for r in recent}:
        rows = [r for r in recent if r["source"] == s]
        sources[s] = _source_baseline(rows, s, (listings.get(s) or {}).get("reviews"))
        weeks[s] = Counter(week(d) for r in rows if (d := day(r)))
        days[s] = Counter(d for r in rows if (d := day(r)))
        moments[s] = [(r["id"], t) for r in rows if (t := timestamp(r.get("time"))) is not None]

    facts: dict[str, dict[str, Any]] = {}
    for r in reviews:
        s, d, t = r["source"], day(r), timestamp(r.get("time"))
        base = sources.get(s) or _source_baseline([], s, (listings.get(s) or {}).get("reviews"))
        # Counts of nearby reviews are only known inside the period the newest-first sample covers
        covered = bool(d and base["sample_from"] and d.isoformat() >= base["sample_from"])
        week_count = weeks[s][week(d)] if covered else None
        cid = str(r["author"].get("id") or "")
        mine = others.get(cid) if s == "google" else None
        stars = [int(o["stars"]) for o in mine or [] if o.get("stars")]
        facts[r["id"]] = {
            "week_review_count": week_count,
            "typical_week_count": base["typical_week_count"],
            "week_burst_ratio": round(week_count / base["typical_week_count"], 2) if week_count is not None and base["typical_week_count"] else None,
            "same_day_count": days[s][d] if covered else None,
            "reviews_within_10min": None if t is None or not covered else sum(1 for rid, other in moments[s] if rid != r["id"] and abs(other - t) <= 600),
            "volume_scope": base["volume_scope"],
            "expected_reviews_per_day": base["expected_reviews_per_day"],
            "word_count": len((r.get("text") or "").split()),
            "history_available": mine is not None,
            "other_reviews_count": len(mine) if mine is not None else None,
            "other_reviews_star_dist": {str(n): stars.count(n) for n in range(1, 6)} if mine else None,
            "other_reviews_avg_stars": mean(stars),
            "other_reviews_distinct_categories": len({o["type"] for o in mine if o.get("type")}) if mine is not None else None,
            "other_reviews_sample": [{k: o.get(k) for k in ("place", "type", "stars", "when", "snippet")} for o in (mine or [])[:10]],
            "co_reviewed_businesses": sorted(({"place": name, "shared_reviewers": len(ids)} for name, ids in shared.values() if cid in ids),
                                             key=lambda x: (-x["shared_reviewers"], x["place"]))[:8] if mine else [],
        }

    depth: dict[str, list[int]] = defaultdict(list)
    for r in recent:
        n = r["author"].get("reviews")
        if r["source"] == "google" and isinstance(n, int):
            for label, low, high in DEPTHS:
                if low <= n and (high is None or n <= high):
                    depth[label].append(r["stars"])
    first, deep = mean(depth["1"]), mean(depth["21+"])
    summary = {
        "sources": dict(sorted(sources.items())),
        "star_distribution": stars_of(recent),
        "four_star_share": round(sum(r["stars"] == 4 for r in recent) / len(recent), 3) if recent else None,
        "batch_10min_reviews": sum(1 for r in recent if facts[r["id"]]["reviews_within_10min"]),
        "account_depth_avg_stars": {label: {"n": len(depth[label]), "avg": mean(depth[label])} for label, _, _ in DEPTHS},
        "star_gap_1rev_minus_21plus": round(first - deep, 2) if first is not None and deep is not None else None,
        "histories_loaded": len(recent_others),
        "co_reviewed_businesses": shared_names[:8],
    }
    return facts, summary


def is_genuine(r: Review) -> bool:
    return r["verdict"] in c.GENUINE_VERDICTS


def recency(d: date | None, now: datetime) -> str:
    age = (now.date() - d).days if d else None
    if age is None or age > c.YEAR_DAYS:
        return "older"
    return "last_6_months" if age <= c.RECENT_MONTHS_DAYS else "6_12_months"


def _weighted(rows: list[Review]) -> float | None:
    total = sum(r["scores"]["weight"] for r in rows if r.get("scores"))
    return round(sum(r["scores"]["weight"] * r["stars"] for r in rows if r.get("scores")) / total, 2) if total else None


def build_evidence(reviews: list[Review], listings: dict[str, dict[str, Any]], summary: dict[str, Any], now: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    """(headline numbers, Evidence-tab metrics) over scored reviews, from the newest-first sample only."""
    rows = recent_only(reviews)
    genuine = [r for r in rows if is_genuine(r)]
    verdicts = Counter(r["verdict"] for r in rows)
    listed = next((listings[s]["rating"] for s in c.SOURCES if (listings.get(s) or {}).get("rating")), None)

    def average(items: list[Review]) -> float | None:
        return mean([r["stars"] for r in items])

    splits = {}
    for name in ("last_6_months", "6_12_months", "older"):
        part = [r for r in rows if recency(day(r), now) == name]
        good = [r for r in part if is_genuine(r)]
        splits[name] = {"reviews": len(part), "genuine": len(good), "all_mean": average(part), "genuine_mean": average(good),
                        "genuine_1_to_3_star": sum(r["stars"] <= 3 for r in good)}

    timeline: dict[tuple[str, str], list[Review]] = defaultdict(list)
    for r in rows:
        if d := day(r):
            timeline[(week(d), r["source"])].append(r)
    per_source = {s: [r for r in rows if r["source"] == s] for s in c.SOURCES if any(r["source"] == s for r in rows)}

    numbers = {
        "listed_rating": listed,
        "reviews_total": len(rows),
        "genuine_count": len(genuine),
        "noise_filtered_count": len(rows) - len(genuine) - verdicts[c.UNSCORED],
        "unscored_count": verdicts[c.UNSCORED],
        "targeted_low_star_reviews_read": len(reviews) - len(rows),
        "verdict_counts": dict(sorted(verdicts.items())),
    }
    evidence = {
        "timeline_weekly": [{"week": w, "source": s, "reviews": len(items), "genuine": sum(map(is_genuine, items)),
                             "filtered": sum(not is_genuine(r) and r["verdict"] != c.UNSCORED for r in items)} for (w, s), items in sorted(timeline.items())],
        "star_distribution": {"all": stars_of(rows), "genuine": stars_of(genuine)},
        "rating_transparency": {
            "all_reviews": average(rows),
            "genuine_only": average(genuine),
            "weighted": _weighted(rows),
            "genuine_without_4_star": average([r for r in genuine if r["stars"] != 4]),
            "photo_backed_genuine": average([r for r in genuine if r["photos"]]),
            "photo_backed_count": sum(bool(r["photos"]) for r in genuine),
            "per_source": {s: {"listed": (listings.get(s) or {}).get("rating"), "reviews": len(items), "all_reviews": average(items),
                               "genuine": sum(map(is_genuine, items)), "genuine_only": average([r for r in items if is_genuine(r)])}
                           for s, items in per_source.items()},
        },
        "recency_splits": splits,
        "forensics_summary": summary,
    }
    return numbers, evidence
