"""One small live check of the upstream contracts that the test fakes only imitate. From backend/:

    uv run python ../experiments/live_contract_smoke.py out.json [gemini model ...]

Reads a few pages through treg (server token) and writes two briefs with GEMINI_API_KEY from .env. Costs well under $0.25:
treg calls are priced from config.TREG_PRICES, and Gemini at its paid rate even when the key is on the free tier.
"""
import asyncio
import json
import sys
import tempfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx

from hamsa_backend import config as c
from hamsa_backend.db import Store
from hamsa_backend.forensics import analyse, build_evidence
from hamsa_backend.sources import Reader, Upstream, norm_google, norm_yelp
from hamsa_backend.verdict import synthesize

BUDGET_USD = 0.25
GOOGLE = "0x8091e3270d81b339:0x9fde261ccb5c799e"  # Nissan of Gilroy
YELP = "Bi3op1vpUZy5rgqMDyqEFA"
PLACE = {"name": "Nissan of Gilroy", "category": "Nissan dealer", "address": "6807 Automall Pkwy, Gilroy, CA", "city": "Gilroy"}


async def main(out: Path, models: list[str]) -> None:
    key = c._read_env_file(c.REPO_ROOT / ".env", ("GEMINI_API_KEY",))["GEMINI_API_KEY"]
    report: dict = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "checks": {}, "usd": 0.0}
    calls: list[str] = []

    async def count(request: httpx.Request) -> None:
        name = next((k for k, v in c.EP.items() if request.url.path.endswith(v)), None)
        if name:
            calls.append(name)
            report["usd"] = round(report["usd"] + c.TREG_PRICES[name], 5)
        if report["usd"] > BUDGET_USD:
            raise RuntimeError("over budget")

    billed: list[dict] = []

    async def usage(response: httpx.Response) -> None:
        if "generativelanguage" in response.request.url.host:
            await response.aread()
            meta = response.json().get("usageMetadata", {}) if response.status_code == 200 else {}
            model = response.request.url.path.split("/models/")[1].split(":")[0]
            price_in, price_out = c.VERDICT_PRICES["gemini"][model]
            tokens_out = meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)
            usd = (meta.get("promptTokenCount", 0) * price_in + tokens_out * price_out) / 1e6
            billed.append({"model": model, "status": response.status_code, "in": meta.get("promptTokenCount"), "out": tokens_out, "usd_at_paid_rate": round(usd, 4)})
            report["usd"] = round(report["usd"] + usd, 5)

    async with httpx.AsyncClient(event_hooks={"request": [count], "response": [usage]}) as client:
        settings = replace(c.Settings.from_env(), data_dir=Path(tempfile.mkdtemp(prefix="hamsa-smoke-")))
        store = Store(settings.database)
        up = Upstream(client, store, settings)
        reader = Reader(up)

        async def check(name, work):
            try:
                report["checks"][name] = {"ok": True, **await work()}
            except Exception as e:  # noqa: BLE001 - every contract is reported, whatever happened to the others
                report["checks"][name] = {"ok": False, "error": f"{type(e).__name__}: {e}"}

        reviews: list[dict] = []

        async def low(endpoint, norm, **params):
            r = await up.treg(endpoint, **params)
            rows = [norm(x) for x in r["reviews"]]
            stars = [x["stars"] for x in rows]
            assert rows and stars == sorted(stars) and stars[0] <= 2, f"not lowest first: {stars}"
            assert all(x["date"] and x["id"] for x in rows)
            reviews.extend(rows)
            return {"rows": len(rows), "stars": stars[:10], "with_text": sum(bool(x["text"]) for x in rows), "keys": sorted(r)}

        await check("google_ratingLow", lambda: low("google_reviews", norm_google, data_id=GOOGLE, sort_by=c.GOOGLE_SORT_LOW, num=20))
        await check("yelp_rating_asc", lambda: low("yelp_reviews", norm_yelp, place_id=YELP, sortby=c.YELP_SORT_LOW, start=0, num=20))

        async def reddit():
            posts = await reader.search_reddit(PLACE)
            assert posts, "no posts to read"
            read = [await reader.read_reddit_post(p) for p in posts[:3]]
            raw = await up.treg("reddit_post", post_id=f"t3_{posts[0]['id']}")
            info = (raw["data"]["postsInfoByIds"] or [None])[0]
            assert info and "content" in info, f"shape changed: {sorted(info or {})}"
            return {"found": len(posts), "states": [p["content_state"] for p in read], "body_chars": [len(p["body"] or "") for p in read],
                    "comments": [len(p["comments"]) for p in read]}

        await check("reddit_post_details", reddit)

        rows = [r for r in reviews if r["text"]][:24]
        for r in rows:
            r.update(photos=[], verdict="genuine_detailed", scores={"verdict": "genuine_detailed", "weight": 0.75, "reports_problem": 0.9})
        listings = {"google": {"rating": 4.6, "reviews": 619}, "yelp": {"rating": 3.5, "reviews": 79}}
        _, summary = analyse(PLACE, rows, {}, listings)
        numbers, evidence = build_evidence(rows, listings, summary, datetime.now(UTC))

        async def write(model):
            async def brief():
                made, notes = await synthesize(client, "gemini", model, key, place=PLACE, numbers=numbers, evidence=evidence, reviews=rows, reddit=[])
                return {"tier": made.verdict_tier, "headline": made.headline_recommendation, "problems": len(made.problems_to_watch),
                        "questions": len(made.questions_to_ask), "public": made.is_public_brief, "notes": notes}
            await check(f"verdict_{model}", brief)

        await asyncio.gather(*(write(m) for m in models))
        store.close()
    report |= {"treg_calls": calls, "gemini_calls": billed}
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps(report, indent=1, ensure_ascii=False))
    if not all(x["ok"] for x in report["checks"].values()):
        sys.exit(1)


asyncio.run(main(Path(sys.argv[1]), sys.argv[2:] or list(c.VERDICT_PRICES["gemini"])))
