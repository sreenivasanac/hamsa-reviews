import asyncio
import json
import sqlite3

import pytest
from pangram import Pangram

from hamsa_backend.errors import ProviderError, UserError
from hamsa_backend.pangram_client import PangramCheck, content_hash, described, open_check
from hamsa_backend.verdict import synthesize

from .fakes import HOTEL, FakePangram, bulk_error
from .helpers import review

LONG = [review(n, text=f"review {n} " + "word " * 60) for n in range(3)]


def quiet(done, total):
    pass


async def check(store, pangram, key="ann", token=None, reviews=LONG, budget=10.0, **options):
    run = PangramCheck(store, pangram.client(key), token, 0, **options)
    found, warnings = await run.run(reviews, budget, "job", "P", quiet)
    return run.token, found, warnings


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
    assert found == {} and "had not finished" in warnings[0]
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
    assert again == token and found == {} and len(pangram.submitted) == 1  # a run that came to collect was not priced for another
    again, found, _ = await check(store, pangram)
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


# --- the real SDK over a faked connection: its bulk calls raise a plain ValueError ----
class Answer:
    def __init__(self, status, body):
        self.status_code, self.body, self.text, self.headers = status, body, f"key=SECRET {body}", {}

    def json(self):
        return self.body


def connect(monkeypatch, *, get=None, post=None):
    """Answer the SDK's requests from `get(url)` and `post(url)`, and list what was asked."""
    asked = []
    for name, answer in (("get", get), ("post", post)):
        monkeypatch.setattr(f"pangram.text_classifier.requests.{name}", lambda url, _answer=answer, _name=name, **kw: asked.append((_name, url, kw)) or _answer(url))
    return asked


CREDIT = {"purchased_balance_usd": "50.00", "subscription_included_balance_usd": "0.00", "available_balance_usd": "50.00"}


async def sdk_check(store, token):
    return await PangramCheck(store, Pangram(api_key="k"), token, 0).run(LONG, 10.0, "job", "P", quiet)


async def test_a_receipt_this_account_cannot_open_is_kept(store, pangram, monkeypatch):
    pangram.outcome = "running"
    token, _, _ = await check(store, pangram, timeout=0)
    asked = connect(monkeypatch, get=lambda url: Answer(404, "not found"))
    for looks in (1, 2):  # however often it is tried: nothing is bought by a run that came to collect
        found, warnings = await sdk_check(store, token)
        assert found == {} and len(asked) == looks and [a[0] for a in asked] == ["get"] * looks
        assert warnings == ["The Pangram check could not be opened, so this brief was written without it."]
        assert open_check(store, token) == {"status": "unavailable", "usd": 0.12}

    # back with the key that paid: the same job is still there
    pangram.outcome = "succeeded"
    _, found, warnings = await check(store, pangram, token=token)
    assert len(found) == 3 and warnings == [] and len(pangram.submitted) == 1


@pytest.mark.parametrize("status,said", [(401, "not accepted"), (402, "no credit left"), (429, "rate limiting")])
async def test_a_refused_submission_says_why(store, monkeypatch, status, said):
    connect(monkeypatch, get=lambda url: Answer(200, CREDIT), post=lambda url: Answer(status, "SECRET"))
    with pytest.raises(ProviderError) as e:
        await sdk_check(store, None)
    assert said in str(e.value) and "SECRET" not in str(e.value)


async def test_reviews_pangram_could_not_read_are_counted(store, pangram):
    pangram.outcome, pangram.unreadable = "partial", 1
    _, found, warnings = await check(store, pangram)
    assert len(found) == 2 and warnings == ["Pangram could not read 1 of the long reviews."]


async def test_a_run_never_costs_more_than_the_estimate_for_the_same_job(api, world, pangram):
    world.fail["litescrape.google.maps.reviews"] = 503  # the first look fails, so the job has no sample of its own
    job = await api.ready(pick={"id": HOTEL})
    world.fail.clear()
    short = world.body
    world.body = lambda i, stars: short(i, stars) + " word" * 60
    options = {"sources": [{"source": "google", "id": HOTEL}], "per_site": 100, "use_pangram": True}
    quote = (await api.post("/api/estimate", {"job": job["job_id"], "sample": {"pangram_units_per_review": 0.1, "long_share": 0.1}, **options})).json()
    assert (await api.run(job, **options))["stage"] == "done"
    spent = 0.04 * sum(len(items) for _, _, items in pangram.submitted)
    assert 0 < spent <= next(p["max_usd"] for p in quote["providers"] if p["provider"] == "pangram")


async def test_a_new_check_keeps_the_first_receipt(store, pangram):
    pangram.outcome = "running"
    ann, _, _ = await check(store, pangram, key="ann", timeout=0)
    other = [review(9, text="different " * 55)]
    bob, _, _ = await check(store, pangram, key="bob", reviews=other, timeout=0)
    assert [k for k, _, _ in pangram.submitted] == ["ann", "bob"] and bob != ann
    pangram.outcome = "succeeded"
    _, found, warnings = await check(store, pangram, key="ann", token=ann)
    assert len(found) == 3 and warnings == []
    token, found, warnings = await check(store, pangram, key="bob", token=bob, reviews=other)
    assert token == bob and len(found) == 1 and warnings == [] and len(pangram.submitted) == 2


async def test_only_a_run_without_the_receipt_buys_a_new_check(api, app, world, pangram):
    short = world.body
    world.body = lambda i, stars: short(i, stars) + " word" * 60
    options = {"sources": [{"source": "google", "id": HOTEL}], "use_pangram": True}
    pangram.outcome = "running"
    old, _, _ = await check(app.state.store, pangram, timeout=0)
    pangram.outcome = "succeeded"
    first = await api.run(await api.ready(pick={"id": HOTEL}), pangram_resume_token=old, **options)
    assert first["pangram_resume_token"] == old and first["pangram_check"]["status"] == "unavailable" and len(pangram.submitted) == 1
    second = await api.run(await api.ready(pick={"id": HOTEL}), **options)
    assert len(pangram.submitted) == 2 and second["stage"] == "done" and second["pangram_resume_token"] not in (None, old)
    assert app.state.store.pangram_receipt(content_hash(old))["bulk_id"] == "bulk-1"


async def test_a_lost_submission_is_collected_even_when_it_used_up_the_credit(store, pangram, monkeypatch):
    def lose():
        pangram.credit = "0.00"
        raise ConnectionError("reply lost")

    pangram.on_submit = lose
    first = PangramCheck(store, pangram.client("ann"), None, 0)
    with pytest.raises(ProviderError):
        await first.run(LONG, 10.0, "job", "P", quiet)
    token = first.token
    pangram.on_submit = None
    with monkeypatch.context() as m:  # a refused repeat says nothing about the first submission
        m.setattr(FakePangram, "submit_bulk", lambda *a, **kw: (_ for _ in ()).throw(bulk_error(429, "slow down")))
        with pytest.raises(ProviderError):
            await check(store, pangram, token=token)
    again, found, warnings = await check(store, pangram, token=token)
    assert again == token and len(found) == 3 and warnings == [] and len(pangram.jobs) == 1


async def test_a_refused_submission_checks_the_credit_again(store, pangram):
    def refuse():
        raise ValueError("Error returned by API: [402] no credit")

    pangram.on_submit = refuse
    with pytest.raises(ProviderError):
        await check(store, pangram)
    pangram.credit = "0.00"
    with pytest.raises(UserError, match="API credit is"):
        await check(store, pangram)


async def test_a_run_with_a_token_never_buys_even_when_its_check_is_closed_or_unknown(api, world, pangram):
    short = world.body
    world.body = lambda i, stars: short(i, stars) + " word" * 60
    options = {"sources": [{"source": "google", "id": HOTEL}], "use_pangram": True}
    first = await api.run(await api.ready(pick={"id": HOTEL}), per_site=100, **options)
    assert first["pangram_check"] is None and len(pangram.submitted) == 1  # paid and collected
    for token in (first["pangram_resume_token"], "never-seen" * 4):
        again = await api.run(await api.ready(pick={"id": HOTEL}), per_site=500, pangram_resume_token=token, **options)
        assert again["stage"] == "done" and again["pangram_check"] is None and len(pangram.submitted) == 1
        assert any("were not part of the Pangram check" in w for w in again["warnings"])
        rows = (await api.get(f"/api/result/{HOTEL}/reviews")).json()["results"]
        assert any(r["pangram"] for r in rows)  # the scores already paid for are still used


async def test_two_runs_cannot_use_one_token_at_once(api, world, pangram):
    first, second = await api.ready(pick={"id": HOTEL}), await api.ready(pick={"id": HOTEL})
    world.gate = asyncio.Event()
    started = (await api.start(first, use_pangram=True)).json()
    refused = await api.start(second, use_pangram=True, pangram_resume_token=started["pangram_resume_token"])
    assert refused.status_code == 409 and "Pangram check" in refused.json()["error"]
    world.gate.set()
    assert (await api.wait(first["job_id"], "done", "error"))["stage"] == "done"
    assert (await api.start(second, use_pangram=True, pangram_resume_token=started["pangram_resume_token"])).status_code == 200
    await api.wait(second["job_id"], "done", "error")


def result_for(words, **verdict):
    return described({"prediction_short": "AI", "headline": "AI Generated", "prediction": "p", "fraction_ai": 1.0, "fraction_ai_assisted": 0.0,
                      "fraction_human": 0.0, "window_confidences": ["High"], **verdict}, words)


@pytest.mark.parametrize("words,verdict,caveat", [
    (150, {}, False),
    (149, {}, True),
    (400, {"window_confidences": ["High", "Medium"]}, True),
    (400, {"window_confidences": ["Low"]}, True),
    (400, {"headline": "Possibly AI Generated"}, True),
    (400, {"prediction_short": "Possibly human"}, True),
    (400, {"window_confidences": None}, False),
])
def test_a_short_or_unsure_check_says_so(words, verdict, caveat):
    found = result_for(words, **verdict)
    assert found["word_count"] == words and bool(found.get("short_text_caveat")) is caveat
    assert found["fraction_ai"] == 1.0  # the caveat is told beside the result and never changes it


async def test_the_judge_reads_the_whole_check_and_its_caveat(api, world, pangram):
    long = "Visit: the front desk moved us twice and the room smelled of paint, " * 5  # 65 words
    world.body = lambda i, stars: long
    pangram.verdict = {"prediction_short": "Mixed", "headline": "Possibly AI-Assisted", "fraction_ai_assisted": 0.6,
                       "windows": [{"text": "secret window text", "label": "AI-Assisted", "confidence": "Medium", "word_count": 65}]}
    done = await api.run(await api.ready(pick={"id": HOTEL}), use_pangram=True)
    assert done["stage"] == "done"
    asked = [json.loads(r.content)["state"] for r in world.requests if r.url.path.endswith("/systemone")]
    seen = next(s["ai_text_detector"] for s in asked if "ai_text_detector" in s)
    assert (seen["headline"], seen["window_confidences"], seen["word_count"], seen["fraction_ai_assisted"]) == ("Possibly AI-Assisted", ["Medium"], 65, 0.6)
    assert "less certain" in seen["short_text_caveat"] and "secret window text" not in json.dumps(asked)


async def test_a_run_says_whether_its_pangram_check_can_still_be_collected(api, pangram, monkeypatch):
    monkeypatch.setattr("hamsa_backend.pangram_client.c.PANGRAM_MIN_WORDS", 5)
    pangram.outcome = "running"
    pangram.on_poll = lambda _: (_ for _ in ()).throw(ValueError("Error returned by API: [500] later"))
    slow = await api.run(await api.ready(pick={"id": HOTEL}), use_pangram=True)
    assert slow["stage"] == "done" and slow["pangram_resume_token"] and slow["pangram_check"]["status"] == "submitted"
    pangram.outcome, pangram.on_poll = "succeeded", None
    again = await api.run(await api.ready(pick={"id": HOTEL}), use_pangram=True, pangram_resume_token=slow["pangram_resume_token"])
    assert again["pangram_check"] is None and len(pangram.submitted) == 1


async def test_an_unanswered_submission_is_repeated_as_it_was_whatever_the_next_run_reads(api, world, pangram):
    short = world.body
    world.body = lambda i, stars: short(i, stars) + " word" * 60
    options = {"sources": [{"source": "google", "id": HOTEL}], "use_pangram": True}
    pangram.on_submit = lambda: (_ for _ in ()).throw(ConnectionError("reply lost"))
    job = await api.ready(pick={"id": HOTEL})
    lost = await api.run(job, per_site=100, **options)
    sent = pangram.submitted[0][2]
    assert lost["stage"] == "error" and lost["pangram_check"] == {"status": "pending", "usd": pytest.approx(0.04 * len(sent))}
    pangram.on_submit = None
    again = await api.run(job, per_site=500, pangram_resume_token=lost["pangram_resume_token"], **options)
    assert again["stage"] == "done" and again["pangram_check"] is None and len(pangram.submitted) == 1
    assert any("were not part of the Pangram check" in w for w in again["warnings"])


async def test_a_public_brief_says_nothing_about_this_visitors_bill(api, world, pangram, monkeypatch):
    monkeypatch.setattr("hamsa_backend.pangram_client.c.PANGRAM_MIN_WORDS", 5)
    pangram.on_poll = lambda _: (_ for _ in ()).throw(ConnectionError("later"))

    async def twice(*args, **kw):
        brief, _ = await synthesize(*args, **kw)
        return brief, ["Grok was asked twice; the brief may have cost about double the estimate."]

    monkeypatch.setattr("hamsa_backend.jobs.synthesize", twice)
    done = await api.run(await api.ready(pick={"id": HOTEL}), use_pangram=True)
    public = (await api.get(f"/api/result/{HOTEL}")).json()["warnings"]
    assert public == ["Pangram stopped answering, so this brief was written without it."]
    assert any("double" in w for w in done["warnings"]) and done["pangram_check"]["status"] == "submitted"
