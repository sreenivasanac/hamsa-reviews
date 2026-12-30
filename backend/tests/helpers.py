"""Builders shared by the tests."""
from datetime import UTC, datetime, timedelta

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)


def review(n, *, stars=5, days_ago=10, source="google", bucket="recent", text="Good visit", at=None, author=None, **extra):
    """One normalised review. `at` is an exact timestamp; otherwise noon, `days_ago` before NOW."""
    moment = at or (NOW - timedelta(days=days_ago)).isoformat()
    return {
        "id": f"{source}:{n}", "source": source, "date": moment[:10], "time": moment, "stars": stars, "title": None, "text": text,
        "author": {"name": f"Person {n}", "id": str(1000000000 + n) if isinstance(n, int) else None, "url": None, "avatar": None,
                   "reviews": 5, "photos": 0, "facts": {}, **(author or {})},
        "photos": [], "likes": 0, "owner_reply": None, "link": None, "facts": {}, "fetch_bucket": bucket, **extra,
    }


def scored(r, verdict="genuine_detailed", weight=0.75, problem=0.1):
    return {**r, "verdict": verdict, "scores": {"verdict": verdict, "weight": weight, "reports_problem": problem}, "forensics": {}, "pangram": None}
