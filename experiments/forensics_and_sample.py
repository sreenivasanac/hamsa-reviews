"""Phase 1B: Compute purely objective cross-review forensic facts and sample ~155 diverse eval candidates.

Hard rule: ZERO regexes, keyword lists, or heuristic fake-review rules. Every feature is an exact factual
statistic from timestamps, star ratings, account counts, photo counts, and co-review overlaps.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path("/Users/sreenivasanac/SoftwareProjects/hamsa-reviews")
PHASE1 = ROOT / "data" / "phase1"
PLACES_DIR = PHASE1 / "places"
OLD_NISSAN = ROOT / "data" / "results" / "0x8091e3270d81b339_0x9fde261ccb5c799e.json"


def parse_ts(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).replace("Z", "+00:00").replace(" +00:00", "+00:00")
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return None  # date-only string has no intraday timestamp for 10-min clusters
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def week_key(d: str | None) -> str:
    if not d or len(d) < 10:
        return "unknown"
    try:
        return datetime.fromisoformat(d[:10]).strftime("%G-W%V")
    except ValueError:
        return "unknown"


def mean(vals: list[float | int]) -> float | None:
    return round(sum(vals) / len(vals), 2) if vals else None


def normalize_hist(doc: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Merge smart_hist and existing_hist into {contributor_id: [other_reviews...]}."""
    out: dict[str, list[dict[str, Any]]] = {}
    for cid, revs in (doc.get("existing_hist") or {}).items():
        if isinstance(revs, list) and revs:
            out[str(cid)] = revs
    for cid, payload in (doc.get("smart_hist") or {}).items():
        revs = payload.get("reviews") if isinstance(payload, dict) else payload
        if isinstance(revs, list) and revs:
            out[str(cid)] = revs
    return out


def compute_place_forensics(doc: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    place = doc["place"]
    slug = doc["slug"]
    place_name_norm = (place.get("name") or "").strip().lower()
    reviews: list[dict[str, Any]] = doc["reviews"]
    hist_map = normalize_hist(doc)

    # Index per-source weekly counts and exact timestamps
    per_source_week: Counter[tuple[str, str]] = Counter()
    per_source_day: Counter[tuple[str, str]] = Counter()
    ts_by_source: dict[str, list[tuple[str, float]]] = defaultdict(list)

    for r in reviews:
        src = r["source"]
        wk = week_key(r.get("date"))
        if wk != "unknown":
            per_source_week[(src, wk)] += 1
        if r.get("date"):
            per_source_day[(src, r["date"][:10])] += 1
        ts = parse_ts(r.get("time"))
        if ts is not None:
            ts_by_source[src].append((r["id"], ts))

    typical_week_by_source: dict[str, float] = {}
    peak_week_by_source: dict[str, int] = {}
    for src in {r["source"] for r in reviews}:
        counts = sorted(v for (s, _), v in per_source_week.items() if s == src)
        typical_week_by_source[src] = float(counts[len(counts) // 2]) if counts else 1.0
        peak_week_by_source[src] = max(counts) if counts else 0

    # Co-review overlap graph across Google contributor histories (other places reviewed by >=2 contributors)
    biz_to_contributors: dict[str, set[str]] = defaultdict(set)
    for cid, orevs in hist_map.items():
        for ox in orevs:
            pname = (ox.get("place") or "").strip().lower()
            if not pname or pname == place_name_norm:
                continue
            key = str(ox.get("data_id") or pname)
            biz_to_contributors[key].add(cid)

    shared_other_biz = {k: len(cids) for k, cids in biz_to_contributors.items() if len(cids) >= 2}
    # Map each contributor -> set of other contributors who reviewed at least one same other place
    contrib_overlap_peers: dict[str, set[str]] = defaultdict(set)
    for key, cids in biz_to_contributors.items():
        if len(cids) >= 2:
            for c1 in cids:
                contrib_overlap_peers[c1].update(cids - {c1})

    enriched: list[dict[str, Any]] = []
    batch_10min_reviews = 0

    for r in reviews:
        src = r["source"]
        a = r.get("author") or {}
        cid = str(a.get("id") or "")
        wk = week_key(r.get("date"))
        wk_count = per_source_week.get((src, wk), 0) if wk != "unknown" else 0
        typ_wk = typical_week_by_source.get(src, 1.0)
        burst_ratio = round(wk_count / typ_wk, 2) if typ_wk > 0 else 0.0
        day_count = per_source_day.get((src, (r.get("date") or "")[:10]), 0)

        ts = parse_ts(r.get("time"))
        within_10min = 0
        if ts is not None:
            within_10min = sum(1 for rid, t2 in ts_by_source[src] if rid != r["id"] and abs(t2 - ts) <= 600)
        if within_10min >= 1:
            batch_10min_reviews += 1

        orevs = hist_map.get(cid, []) if src == "google" and cid else []
        other_stars = Counter(int(ox["stars"]) for ox in orevs if ox.get("stars"))
        other_cats = list(dict.fromkeys(ox.get("type") for ox in orevs if ox.get("type")))
        peer_count = len(contrib_overlap_peers.get(cid, set())) if src == "google" and cid else 0

        text = (r.get("text") or "").strip()
        wc = len(text.split()) if text else 0
        photos = r.get("photos") or []

        forensics = {
            "week_review_count": wk_count,
            "typical_week_count": typ_wk,
            "week_burst_ratio": burst_ratio,
            "same_day_count": day_count,
            "reviews_within_10min": within_10min,
            "author_total_reviews": a.get("reviews"),
            "author_photos": a.get("photos"),
            "is_local_guide": bool((a.get("facts") or {}).get("Local Guide")),
            "history_available": bool(orevs),
            "other_reviews_count": len(orevs),
            "other_reviews_star_dist": {str(s): other_stars.get(s, 0) for s in range(1, 6)} if orevs else None,
            "other_reviews_avg_stars": mean([int(ox["stars"]) for ox in orevs if ox.get("stars")]),
            "other_reviews_distinct_categories": len(other_cats) if orevs else None,
            "co_reviewed_business_overlap_peers": peer_count,
            "other_reviews_sample": [
                {"place": ox.get("place"), "type": ox.get("type"), "stars": ox.get("stars"), "when": ox.get("when")}
                for ox in orevs[:10]
            ] if orevs else [],
            "has_photos": len(photos) > 0,
            "photo_count": len(photos),
            "word_count": wc,
            "owner_replied": bool(r.get("owner_reply")),
            "likes": int(r.get("likes") or 0),
        }

        er = dict(r)
        er.pop("time", None)  # keep date + forensic timing stats clean
        er["time_iso"] = r.get("time")
        er["slug"] = slug
        er["place_name"] = place.get("name")
        er["place_category"] = place.get("category")
        er["forensics"] = forensics
        enriched.append(er)

    # Business-level summary stats
    stars_hist = Counter(r["stars"] for r in enriched)
    total = len(enriched)
    four_share = round(stars_hist.get(4, 0) / total, 3) if total else 0.0
    five_share = round(stars_hist.get(5, 0) / total, 3) if total else 0.0

    # Account-depth gradient (Google reviews where author_total_reviews is known)
    depth_buckets: dict[str, list[int]] = {"1": [], "2-5": [], "6-20": [], "21+": []}
    lg_stars: list[int] = []
    non_lg_stars: list[int] = []
    for r in enriched:
        if r["source"] != "google":
            continue
        f = r["forensics"]
        tr = f["author_total_reviews"]
        if isinstance(tr, int) and tr >= 1:
            if tr == 1:
                depth_buckets["1"].append(r["stars"])
            elif tr <= 5:
                depth_buckets["2-5"].append(r["stars"])
            elif tr <= 20:
                depth_buckets["6-20"].append(r["stars"])
            else:
                depth_buckets["21+"].append(r["stars"])
        if f["is_local_guide"]:
            lg_stars.append(r["stars"])
        else:
            non_lg_stars.append(r["stars"])

    g_typ = typical_week_by_source.get("google", 1.0)
    g_peak = peak_week_by_source.get("google", 0)
    by_src = Counter(r["source"] for r in enriched)

    # Top co-reviewed places (excluding chains? report raw counts truthfully!)
    top_co = sorted(
        (
            {"biz": k, "reviewer_count": len(cids), "example_place": next(
                (ox.get("place") for c in cids for ox in hist_map.get(c, []) if str(ox.get("data_id") or (ox.get("place") or "").strip().lower()) == k),
                k,
            )}
            for k, cids in biz_to_contributors.items() if len(cids) >= 2
        ),
        key=lambda x: -x["reviewer_count"],
    )[:8]

    summary = {
        "slug": slug,
        "name": place.get("name"),
        "category": place.get("category"),
        "listed_google_rating": (doc.get("listings", {}).get("google") or {}).get("rating") or place.get("rating"),
        "listed_google_total": (doc.get("listings", {}).get("google") or {}).get("reviews") or place.get("reviews"),
        "fetched_total": total,
        "fetched_by_source": dict(by_src),
        "fetched_mean_stars": mean([r["stars"] for r in enriched]),
        "star_hist": {str(s): stars_hist.get(s, 0) for s in range(1, 6)},
        "four_star_share": four_share,
        "five_star_share": five_share,
        "four_to_five_ratio": round(stars_hist.get(4, 0) / stars_hist.get(5, 1), 3) if stars_hist.get(5, 0) else None,
        "empty_share": round(sum(1 for r in enriched if r["forensics"]["word_count"] == 0) / total, 3) if total else 0.0,
        "photo_review_count": sum(1 for r in enriched if r["forensics"]["has_photos"]),
        "google_median_week": g_typ,
        "google_peak_week": g_peak,
        "google_peak_burst_ratio": round(g_peak / g_typ, 2) if g_typ > 0 else None,
        "batch_10min_reviews": batch_10min_reviews,
        "account_depth_avg_stars": {k: {"n": len(v), "avg": mean(v)} for k, v in depth_buckets.items()},
        "star_gap_1rev_minus_21plus": (
            round(mean(depth_buckets["1"]) - mean(depth_buckets["21+"]), 2)
            if depth_buckets["1"] and depth_buckets["21+"]
            else None
        ),
        "local_guide_avg": {"n": len(lg_stars), "avg": mean(lg_stars)},
        "non_local_guide_avg": {"n": len(non_lg_stars), "avg": mean(non_lg_stars)},
        "histories_loaded": len(hist_map),
        "shared_other_businesses": len(shared_other_biz),
        "contributors_with_peer_overlap": sum(1 for peers in contrib_overlap_peers.values() if peers),
        "top_co_reviewed": top_co,
        "reddit_posts_count": len(doc.get("reddit_posts") or []),
    }
    return summary, enriched


def sample_eval_candidates(all_by_place: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Stratified objective sampling of ~155 reviews across all 10 places & all 4 platforms."""
    rng = random.Random(20261229)
    picked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def add(r: dict[str, Any], stratum: str) -> bool:
        if r["id"] in seen_ids:
            return False
        seen_ids.add(r["id"])
        item = dict(r)
        item["sample_stratum"] = stratum
        picked.append(item)
        return True

    # 1. Include old Nissan of Gilroy edge cases (prior `suspicious` + highest old `ai_written` >= 0.45)
    if OLD_NISSAN.exists() and "nissan-of-gilroy" in all_by_place:
        old = json.loads(OLD_NISSAN.read_text())
        edge_ids = {
            r["id"]
            for r in old.get("reviews", [])
            if r.get("jev", {}).get("verdict") == "suspicious"
            or (r.get("jev", {}).get("ai_written") or 0) >= 0.50
        }
        for r in all_by_place["nissan-of-gilroy"]:
            if r["id"] in edge_ids:
                add(r, "nissan_prior_edge")

    # 2. Per-place objective strata (target ~15/place; ~20 for Nissan including edges above)
    for slug, revs in sorted(all_by_place.items()):
        target = 22 if slug == "nissan-of-gilroy" else 15
        already = sum(1 for x in picked if x["slug"] == slug)
        pool = [r for r in revs if r["id"] not in seen_ids]
        rng.shuffle(pool)

        strata: list[tuple[str, Any]] = [
            ("empty", lambda r: r["forensics"]["word_count"] == 0),
            ("short_5star_1rev", lambda r: r["stars"] == 5 and 1 <= r["forensics"]["word_count"] <= 20 and (r["forensics"]["author_total_reviews"] or 99) <= 2),
            ("med_long_5star_photo", lambda r: r["stars"] == 5 and r["forensics"]["has_photos"] and r["forensics"]["word_count"] >= 10),
            ("long_5star_no_photo", lambda r: r["stars"] == 5 and not r["forensics"]["has_photos"] and r["forensics"]["word_count"] >= 50),
            ("med_5star_burst", lambda r: r["stars"] == 5 and (r["forensics"]["reviews_within_10min"] >= 1 or r["forensics"]["week_burst_ratio"] >= 2.0) and r["forensics"]["word_count"] >= 5),
            ("short_5star_staff_or_generic", lambda r: r["stars"] == 5 and 3 <= r["forensics"]["word_count"] <= 35),
            ("four_star_detailed", lambda r: r["stars"] == 4 and r["forensics"]["word_count"] >= 20),
            ("three_star", lambda r: r["stars"] == 3 and r["forensics"]["word_count"] >= 10),
            ("low_star_detailed", lambda r: r["stars"] in (1, 2) and r["forensics"]["word_count"] >= 35),
            ("low_star_short", lambda r: r["stars"] in (1, 2) and 1 <= r["forensics"]["word_count"] <= 20),
            ("non_google_1", lambda r: r["source"] != "google" and r["forensics"]["word_count"] >= 20),
            ("non_google_2", lambda r: r["source"] != "google" and r["stars"] == 5 and r["forensics"]["word_count"] >= 5),
            ("photo_any", lambda r: r["forensics"]["has_photos"]),
            ("long_any_ge60", lambda r: r["forensics"]["word_count"] >= 60),
            ("hist_loaded", lambda r: r["forensics"]["history_available"] and r["forensics"]["word_count"] >= 10),
        ]

        for label, pred in strata:
            if already >= target:
                break
            cands = [r for r in pool if pred(r) and r["id"] not in seen_ids]
            if cands:
                # For photo strata, prefer Google/Tripadvisor/Yelp with https photos
                if "photo" in label:
                    cands.sort(key=lambda r: -r["forensics"]["photo_count"])
                if add(cands[0], label):
                    already += 1

        # Top up if still below target (prefer longer text reviews so AI/formal/nuance classes are well-covered)
        rem = [r for r in pool if r["id"] not in seen_ids]
        rem.sort(key=lambda r: (-int(r["forensics"]["history_available"]), -r["forensics"]["word_count"]))
        for r in rem:
            if already >= target:
                break
            if add(r, "topup_rich"):
                already += 1

    return picked


def main() -> None:
    files = sorted(PLACES_DIR.glob("*.json"))
    if not files:
        raise SystemExit("No place files found in data/phase1/places/")

    summaries: list[dict[str, Any]] = []
    all_enriched: list[dict[str, Any]] = []
    all_by_place: dict[str, list[dict[str, Any]]] = {}

    for p in files:
        doc = json.loads(p.read_text())
        s, enriched = compute_place_forensics(doc)
        summaries.append(s)
        all_enriched.extend(enriched)
        all_by_place[s["slug"]] = enriched

    (PHASE1 / "forensics_summary.json").write_text(json.dumps(summaries, indent=2))
    (PHASE1 / "reviews_with_forensics.json").write_text(json.dumps(all_enriched, indent=2))

    candidates = sample_eval_candidates(all_by_place)
    (PHASE1 / "eval_candidates.json").write_text(json.dumps(candidates, indent=2))

    print(f"{'Slug':<24} {'N':>4} {'G★':>4} {'Mean':>4} {'4★%':>5} {'Peak/Med':>8} {'1r-21+':>6} {'10m':>4} {'Hist':>4} {'CoPeer':>6} {'Img':>4} {'Red':>3}")
    print("-" * 92)
    for s in summaries:
        gap = s["star_gap_1rev_minus_21plus"]
        gap_s = f"{gap:+.2f}" if gap is not None else "n/a"
        pr = s["google_peak_burst_ratio"]
        pr_s = f"{pr:.1f}x" if pr is not None else "n/a"
        print(
            f"{s['slug']:<24} {s['fetched_total']:>4} {str(s['listed_google_rating'] or '-'):>4} "
            f"{str(s['fetched_mean_stars'] or '-'):>4} {s['four_star_share']*100:>4.1f}% "
            f"{pr_s:>8} {gap_s:>6} {s['batch_10min_reviews']:>4} {s['histories_loaded']:>4} "
            f"{s['contributors_with_peer_overlap']:>6} {s['photo_review_count']:>4} {s['reddit_posts_count']:>3}"
        )

    print(f"\nTotal reviews enriched: {len(all_enriched)}")
    print(f"Eval candidates sampled: {len(candidates)}")
    print("By source:", dict(Counter(r["source"] for r in candidates)))
    print("With photos:", sum(1 for r in candidates if r["forensics"]["has_photos"]))
    print("With history:", sum(1 for r in candidates if r["forensics"]["history_available"]))
    print("With >=50 words:", sum(1 for r in candidates if r["forensics"]["word_count"] >= 50))
    print("By stratum:", dict(Counter(r["sample_stratum"] for r in candidates)))


if __name__ == "__main__":
    main()
