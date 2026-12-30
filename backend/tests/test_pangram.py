import sqlite3

import pytest

from hamsa_backend.errors import ProviderError, UserError
from hamsa_backend.pangram_client import PangramCheck, resume_token

from .fakes import HOTEL
from .helpers import review

LONG = [review(n, text=f"review {n} " + "word " * 60) for n in range(3)]


def quiet(done, total):
    pass


async def check(store, pangram, key="ann", token=None, reviews=LONG, budget=10.0, **options):
    token = resume_token(store, token)
    found, warnings = await PangramCheck(store, pangram.client(key), token, 0, **options).run(reviews, budget, "job", "P", quiet)
    return token, found, warnings


async def test_the_receipt_is_on_disk_before_the_first_poll(store, pangram):
    seen = []
    pangram.on_poll = lambda bulk_id: seen.extend(sqlite3.connect(store.path).execute("SELECT bulk_id, status, units FROM pangram_jobs").fetchall())
    token, found, warnings = await check(store, pangram)
    assert seen == [("bulk-1", "submitted", 3)]
    assert len(found) == 3 and warnings == [] and found["google:0"]["prediction_short"] == "Human"
    assert store.pangram_receipt("x") is None and token.encode() not in store.path.read_bytes()  # only its hash is kept


async def test_only_fifty_words_or_more_are_sent(store, pangram):
    await check(store, pangram, reviews=[review(1, text="w " * 49), review(2, text="w " * 50)])
    assert [len(i["text"].split()) for i in pangram.submitted[0][2]] == [50]


async def test_an_interrupted_check_is_resumed_not_paid_again(store, pangram):
    pangram.outcome = "running"
    token, found, warnings = await check(store, pangram, timeout=0)
    assert found == {} and "already paid for" in warnings[0]
    pangram.outcome = "succeeded"
    again, found, warnings = await check(store, pangram, token=token)
    assert again == token and len(found) == 3 and len(pangram.submitted) == 1


async def test_two_visitors_never_share_a_job(store, pangram):
    pangram.outcome = "running"
    ann, _, _ = await check(store, pangram, key="ann", timeout=0)
    bob, _, _ = await check(store, pangram, key="bob", timeout=0)
    assert ann != bob and [k for k, _, _ in pangram.submitted] == ["ann", "bob"]
    assert pangram.submitted[0][1] != pangram.submitted[1][1]  # idempotency keys
    _, found, warnings = await check(store, pangram, key="bob", token=ann)  # someone else's token opens nothing
    assert found == {} and warnings


async def test_finished_scores_are_shared_so_nobody_pays_twice(store, pangram):
    await check(store, pangram, key="ann")
    _, found, _ = await check(store, pangram, key="bob", reviews=[*LONG, review(9, text="new " * 60)])
    assert len(found) == 4 and len(pangram.submitted[1][2]) == 1


async def test_a_failed_job_can_be_tried_again(store, pangram):
    pangram.outcome = "failed"
    token, found, warnings = await check(store, pangram)
    assert found == {} and "written without it" in warnings[0]
    pangram.outcome = "succeeded"
    again, found, _ = await check(store, pangram, token=token)
    assert again != token and len(found) == 3 and len(pangram.submitted) == 2


async def test_too_little_credit_stops_before_paying(store, pangram):
    pangram.credit = "0.11"  # three reviews of one unit each need $0.12
    with pytest.raises(UserError) as e:
        await check(store, pangram)
    assert "$0.11" in str(e.value) and "$0.12" in str(e.value) and pangram.submitted == []


async def test_the_shown_price_is_never_passed(store, pangram):
    _, found, warnings = await check(store, pangram, budget=0.08)
    assert len(found) == 2 and "1 long reviews were not checked" in warnings[0]


async def test_a_few_dropped_polls_do_not_lose_a_paid_job(store, pangram):
    drops = iter([True, True, False])

    def poll(_):
        if next(drops):
            raise ConnectionError("token=SECRET")

    pangram.on_poll = poll
    _, found, _ = await check(store, pangram)
    assert len(found) == 3


async def test_a_wrong_key_is_not_quoted(store, pangram):
    with pytest.raises(ProviderError) as e:
        await check(store, pangram, key="wrong-SECRET")
    assert "not accepted" in str(e.value) and "SECRET" not in str(e.value) and e.value.__cause__ is None


async def test_balance_endpoint(api, pangram):
    r = (await api.post("/api/pangram/balance", {"key": "k", "estimate_usd": 16})).json()
    assert (r["available_balance_usd"], r["sufficient_for_estimate"]) == (50.0, True) and "separate" in r["note"]
    pangram.credit = "0"
    assert not (await api.post("/api/pangram/balance", {"key": "k", "estimate_usd": 16})).json()["sufficient_for_estimate"]


async def test_a_run_returns_the_token_and_feeds_the_judge(api, world, pangram):
    # the faked hotel reviews are short: make every one long enough to be checked
    short = world.body
    world.body = lambda i, stars: short(i, stars) + " and so on" * 20
    job = await api.ready(pick={"id": HOTEL})
    started = (await api.start(job, use_pangram=True)).json()
    assert len(started["pangram_resume_token"]) >= 32
    done = await api.wait(job["job_id"], "done", "error")
    assert done["stage"] == "done"
    rows = (await api.get(f"/api/result/{HOTEL}/reviews")).json()["results"]
    assert rows[0]["pangram"]["prediction_short"] == "Human"
    assert b"ai_text_detector" in b"".join(r.content for r in world.requests if r.url.host == "api.typesafe.ai")
