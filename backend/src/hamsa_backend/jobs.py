"""Runs: find the business on each site, read, judge, write the brief; and the live events that report it."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
import traceback
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

import httpx

from . import config as c
from .db import Store
from .errors import DailyCapExceeded, SourceFetchError, UserError
from .estimator import estimate, estimate_refocus, sample_of, site_cap, verdict_model
from .forensics import analyse, build_evidence, is_genuine
from .inputs import DATA_ID, PLACE_ID, Finder, follow_google_link, parse_pasted, place_key, with_google
from .net import HttpFailure, request_json
from .pangram_client import PangramCheck, balance, open_check, resume_token
from .photos import PhotoCache
from .schemas import AnalyzeRequest, EstimateRequest, Keys, PlaceRequest, RefocusRequest, RunOptions
from .sources import Reader, Upstream
from .system1 import System1, build_state, provider_message
from .verdict import synthesize

log = logging.getLogger("hamsa")
Json = dict[str, Any]
Event = tuple[str, Json]
TERMINAL = ("done", "error")
PUBLIC_FIELDS = ("job_id", "place_key", "stage", "label", "done", "total", "error", "place", "sources", "searching", "unsearched", "sample", "warnings")


class Live:
    """One job in memory: its stored row, what is only shown to this visitor, and who is listening."""

    def __init__(self, row: Json) -> None:
        self.row = row
        self.focused_brief: Json | None = None
        self.focused_report: Json | None = None  # what the Evidence tab shows beside that brief
        self.pangram_resume_token: str | None = None
        self.listeners: set[asyncio.Queue[Event]] = set()

    def publish(self, name: str, data: Json) -> None:
        for q in self.listeners:
            if q.full():  # a slow reader loses the oldest progress, never the ending
                q.get_nowait()
            q.put_nowait((name, data))

    def progress(self, done: int, total: int) -> None:
        self.row.update(done=done, total=total)
        self.publish("progress", {k: self.row[k] for k in ("stage", "label", "done", "total")})

    def new_pangram_token(self, token: str) -> None:
        """Told at once: a visitor who only had the old token could not collect the check that is about to be paid."""
        self.pangram_resume_token = token
        self.publish("pangram_token", {"pangram_resume_token": token})

    def warn(self, message: str) -> None:
        if message not in self.row["warnings"]:
            self.row["warnings"].append(message)
            self.publish("warning", {"message": message})


def selected_google(sources: list[Json]) -> Json | None:
    return next((e for e in sources if e["source"] == "google" and e["selected"]), None)


async def check_key(client: httpx.AsyncClient, provider: str, key: str, retry_base: float) -> None:
    """A free authenticated call that finds a wrong key before anything is spent."""
    base = {"jev": c.JEV_BASE, **c.VERDICT_BASES}[provider]
    headers = {"claude": {"x-api-key": key, "anthropic-version": c.ANTHROPIC_VERSION}, "gemini": {"x-goog-api-key": key}}.get(
        provider, {"Authorization": f"Bearer {key}"})
    try:
        await request_json(client, "GET", f"{base}/models", headers=headers, tries=2, base=retry_base, timeout=20)
    except HttpFailure as e:
        if provider == "openai" and e.status == 403:  # a restricted key may write briefs without being allowed to list models
            return
        # Google answers a wrong key with 400
        raise UserError(provider_message(provider, 401 if provider == "gemini" and e.status == 400 else e.status)) from None


def need_key(keys: Keys, provider: str) -> str:
    key, label = keys.get(provider), c.PROVIDER_LABELS[provider]
    if not key:
        raise UserError(f"Add your {label} key to run this.")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise UserError(f"The {label} key contains characters a key cannot have. Paste it again.")
    return key


class JobManager:
    def __init__(self, store: Store, client: httpx.AsyncClient, up: Upstream, reader: Reader, finder: Finder, photos: PhotoCache,
                 settings: c.Settings, pangram_factory: Callable[[str], Any]) -> None:
        self.store, self.client, self.up, self.reader, self.finder, self.photos = store, client, up, reader, finder, photos
        self.settings, self.pangram_factory = settings, pangram_factory
        self.jobs: dict[str, Live] = {}
        self.tasks: set[asyncio.Task] = set()

    # --- bookkeeping ------------------------------------------------------------
    def get(self, job_id: str) -> Live:
        live = self.jobs.get(job_id)
        if live and live.row["stage"] != "working" and live.row["created_at"] < time.time() - c.JOB_TTL_SECONDS:
            del self.jobs[job_id]  # its link was promised to stop working; the stored row has run out as well
        if job_id not in self.jobs:
            row = self.store.get_job(job_id)
            if not row:
                raise UserError("That run was not found. It may have expired; search for the business again.", 404)
            self.jobs[job_id] = Live(row)
        return self.jobs[job_id]

    def snapshot(self, live: Live) -> Json:
        done = live.row["stage"] == "done"
        return {
            **{k: live.row[k] for k in PUBLIC_FIELDS},
            "result": self.store.get_result(live.row["place_key"]) if done else None,
            "focused_brief": live.focused_brief,
            "focused_report": live.focused_report,
            "pangram_resume_token": live.pangram_resume_token,
            "pangram_open": open_check(self.store, live.pangram_resume_token),
        }

    def _update(self, live: Live, event: str, **changes: Any) -> None:
        """A change of stage or step: stored first, then announced. The hours a run can be opened for start when it ends."""
        if changes.get("stage") in TERMINAL:
            changes["created_at"] = time.time()
        live.row.update(changes)
        self.store.save_job(live.row)
        live.publish(event, self.snapshot(live) if event != "progress" else {k: live.row[k] for k in ("stage", "label", "done", "total")})

    def _step(self, live: Live, label: str) -> None:
        self._update(live, "progress", label=label, done=0, total=0)

    def _spawn(self, live: Live, work: Coroutine[Any, Any, None]) -> None:
        async def guarded() -> None:
            try:
                await work
            except UserError as e:
                self._update(live, "error", stage="error", error=str(e), searching=[])
            except Exception as e:  # noqa: BLE001 - a job must always end; the text could hold request data, so only the place is logged
                frame = traceback.extract_tb(e.__traceback__)[-1]
                log.error("job failed: %s at %s:%s", type(e).__name__, frame.filename, frame.lineno)
                self._update(live, "error", stage="error", error="Something went wrong during this run. Try again; reviews already read are reused.", searching=[])

        task = asyncio.create_task(guarded())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self) -> None:
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def events(self, live: Live) -> AsyncIterator[Event]:
        """The state now, then every change until the run ends."""
        q: asyncio.Queue[Event] = asyncio.Queue(c.EVENT_QUEUE_SIZE)
        live.listeners.add(q)
        try:
            yield "snapshot", self.snapshot(live)
            if live.row["stage"] in TERMINAL:
                yield live.row["stage"], self.snapshot(live)
                return
            while True:
                name, data = await q.get()
                yield name, data
                if name in TERMINAL:
                    return
        finally:
            live.listeners.discard(q)

    # --- finding the business ---------------------------------------------------
    async def place(self, request: PlaceRequest) -> Live:
        """Resolve what was picked or pasted, then look for the same business on the other sites in the background."""
        known: Json = {}
        if request.pick:
            source, ident = "google", request.pick.id
            if not (PLACE_ID.fullmatch(ident) or DATA_ID.fullmatch(ident)):
                raise UserError("Pick a business from the list, or paste its link.")
            known = {"name": request.pick.name, "address": request.pick.address}
        elif request.q:
            pasted = parse_pasted(request.q)
            source, ident = pasted.source, pasted.id
        else:
            raise UserError("Search for a business or paste its link.")

        if source == "google":
            ident = ident or await follow_google_link(self.client, pasted.link)
            base, entry = await self.finder.resolve_google(ident, known, request.st or "")
            sources = [entry]
        else:
            base, sources = await self.finder.resolve_other(pasted)
        ident, google = sources[0]["id"], selected_google(sources)
        best = google or sources[0]
        try:
            sample = sample_of((await self.reader.probe(best))["reviews"])
        except SourceFetchError:
            sample = None  # the estimate then uses the averages measured in Phase 1
        place = with_google(base, google)
        searches = self.reader.searchers(place, {e["source"] for e in sources} | {source})
        live = Live({
            "job_id": secrets.token_urlsafe(16), "place_key": place_key(best["source"], best["id"]), "stage": "matching", "label": "Finding this business on other sites",
            "done": 0, "total": 0, "error": None, "created_at": time.time(), "place": place, "sources": sources, "searching": sorted(searches),
            "unsearched": [], "sample": sample, "ident": {"source": source, "id": ident, "place": base}, "warnings": [],
        })
        for old in [k for k, v in self.jobs.items() if v.row["created_at"] < time.time() - c.JOB_TTL_SECONDS and v.row["stage"] != "working"]:
            del self.jobs[old]
        self.jobs[live.row["job_id"]] = live
        self.store.save_job(live.row)
        self._spawn(live, self._search(live, searches))
        return live

    async def _search(self, live: Live, searches: dict[str, Callable]) -> None:
        async def one(source: str, search: Callable) -> None:
            try:
                found, failed = await search(), False
            except (SourceFetchError, DailyCapExceeded):
                found, failed = [], True
            row = live.row
            self._update(live, "sources_updated", sources=row["sources"] + found, searching=[s for s in row["searching"] if s != source],
                         unsearched=row["unsearched"] + [source] * failed)

        await asyncio.gather(*(one(s, f) for s, f in searches.items()))
        self._update(live, "sources_updated", stage="ready", label="Ready")

    # --- starting a run ---------------------------------------------------------
    @staticmethod
    def _chosen(live: Live, choices: list[Any]) -> list[Json]:
        known = {(e["source"], e["id"]): e for e in live.row["sources"]}
        entries = [known.get((s.source, s.id)) for s in choices]
        if None in entries:
            raise UserError("One of the chosen listings does not belong to this search. Search for the business again.")
        if len({e["source"] for e in entries}) != len(entries):
            raise UserError("Choose one listing per review site.")
        return entries

    def estimate(self, options: RunOptions, live: Live | None, choices: list[Any], sample: Json | None) -> Json:
        """What the run would cost; with a job, from the review counts and text lengths already seen."""
        if live:
            sources = self._chosen(live, choices) if choices else [e for e in live.row["sources"] if e["selected"]]
            sample = live.row["sample"]  # never the caller's: the run's spending limit is worked out from this one too
        else:
            sources = [s.model_dump() for s in choices]
        return estimate(sources, options, sample or c.SAMPLE_DEFAULTS)

    def estimate_refocus(self, request: EstimateRequest) -> Json:
        """What `refocus` would cost for the same place, job and model."""
        run = self._evidence(request.place_key or "", request.job)
        return estimate_refocus(sum(map(is_genuine, self.store.place_reviews(request.place_key, run["run_id"]))), request)

    def _evidence(self, key: str, job_id: str | None) -> Json:
        run = self.store.evidence_run(key, job_id)
        if not run:
            raise UserError("There is no brief for this business yet.", 404)
        return run

    def _startable(self, live: Live) -> None:
        if live.row["stage"] not in ("ready", "error") or not live.row["sources"]:
            raise UserError("This run is still searching, already running or finished.", 409)
        if sum(j.row["stage"] == "working" for j in self.jobs.values()) >= c.MAX_ACTIVE_JOBS:
            raise UserError("The server is busy with other runs. Try again in a few minutes.", 429)

    async def analyze(self, request: AnalyzeRequest) -> Live:
        """Check everything that can be checked for free, then start the run."""
        live = self.get(request.job)
        self._startable(live)
        entries = self._chosen(live, request.sources)
        model = verdict_model(request.verdict_provider, request.verdict_model)
        prices = self.estimate(request, live, request.sources, None)
        judge_key, verdict_key = need_key(request.keys, request.system1_provider), need_key(request.keys, request.verdict_provider)
        pangram = self.pangram_factory(need_key(request.keys, "pangram")) if request.use_pangram else None
        base = self.settings.retry_base_seconds
        checks = {request.system1_provider: judge_key, request.verdict_provider: verdict_key}
        await asyncio.gather(*(check_key(self.client, p, k, base) for p, k in checks.items()), *([balance(pangram)] if pangram else []))
        self._startable(live)  # another request may have started it during the key checks
        if pangram and request.pangram_resume_token and any(
                j.row["stage"] == "working" and j.pangram_resume_token == request.pangram_resume_token for j in self.jobs.values()):
            # one token holds one paid check: a second run would replace its receipt
            raise UserError("Another run is still using this Pangram check. Wait for it to finish, then try again.", 409)

        google = next((e for e in entries if e["source"] == "google"), None)
        ident = live.row["ident"]
        live.focused_brief = live.focused_report = None
        live.pangram_resume_token = resume_token(self.store, request.pangram_resume_token) if pangram else None
        judge = System1(self.client, request.system1_provider, judge_key, tier=request.gemini_tier, with_photos=request.photo_pixel_check, retry_base=base)
        self._update(
            live, "progress", stage="working", label="Reading reviews", done=0, total=0, error=None, warnings=[],
            place_key=place_key("google", google["id"]) if google else place_key(ident["source"], ident["id"]),
            place=live.row["place"] if ident["source"] == "google" else with_google(ident["place"], google))
        budget = next((p["max_usd"] for p in prices["providers"] if p["provider"] == "pangram"), 0.0)
        self._spawn(live, self._run(live, entries, request, judge, (request.verdict_provider, model, verdict_key), pangram, budget))
        return live

    # --- the run ----------------------------------------------------------------
    async def _run(self, live: Live, entries: list[Json], options: AnalyzeRequest, judge: System1, writer: tuple[str, str, str],
                   pangram: Any, pangram_budget: float) -> None:
        row, place, key = live.row, live.row["place"], live.row["place_key"]
        reads = await self._read_all(live, entries, site_cap(options.per_site, len(entries)))
        reviews = [r for got in reads.values() for r in got["reviews"]]
        if not reviews:
            raise UserError("These listings have no reviews to read yet.")
        listings = {e["source"]: {k: reads[e["source"]]["info"].get(k) or e.get(k) for k in ("name", "rating", "reviews")} for e in entries if e["source"] in reads}

        self._step(live, "Looking at reviewer histories")
        histories, missed = await self.reader.histories(place, reviews, listings, live.progress)
        if missed:
            live.warn(f"{missed} reviewer profiles could not be read, so those reviews were judged without them.")
        self._step(live, "Saving review photos")
        if missed := await self.photos.cache_reviews(key, reviews, live.progress):
            live.warn(f"{missed} review photos could not be copied.")
        facts, summary = analyse(place, reviews, histories, listings)

        found: Json = {}
        if pangram:
            self._step(live, "Checking long reviews with Pangram")
            check = PangramCheck(self.store, pangram, live.pangram_resume_token, self.settings.pangram_poll_seconds, on_new_token=live.new_pangram_token)
            found, notes = await check.run(reviews, pangram_budget, row["job_id"], key, live.progress)
            for note in notes:
                live.warn(note)
        for r in reviews:
            r["pangram"] = found.get(r["id"])

        self._step(live, "Judging each review")
        items = [(build_state(place, r, facts[r["id"]]), self._images(r) if judge.with_photos else ()) for r in reviews]
        for r, scores in zip(reviews, await judge.score_reviews(items, live.progress), strict=True):
            r.update(scores=scores, verdict=scores["verdict"] if scores else c.UNSCORED, forensics=facts[r["id"]])
        if unscored := sum(r["scores"] is None for r in reviews):
            live.warn(f"{unscored} reviews could not be judged and were left out.")

        self._step(live, "Reading Reddit")
        reddit = await self._reddit(live, place, judge)

        self._step(live, "Writing the brief")
        now = datetime.now(UTC)
        numbers, evidence = build_evidence(reviews, listings, summary, now)
        provider, model, verdict_key = writer
        brief, notes = await synthesize(self.client, provider, model, verdict_key, place=place, numbers=numbers, evidence=evidence, reviews=reviews,
                                        reddit=reddit or [], purpose=options.visit_purpose, retry_base=self.settings.retry_base_seconds, now=now)
        for note in notes:
            live.warn(note)
        sources = [{"source": e["source"], "id": e["id"], "link": e.get("link"), **listings[e["source"]], "reviews_read": len(reads[e["source"]]["reviews"]),
                    "blend_applied": reads[e["source"]]["blend_applied"]} for e in entries if e["source"] in reads]
        # everything read, the targeted low-star sample included: the same reviews the Evidence list shows
        numbers |= {"judge_model": judge.model, "read_total": len(reviews),
                    "filtered_total": sum(r["verdict"] not in (*c.GENUINE_VERDICTS, c.UNSCORED) for r in reviews)}
        if not brief.is_public_brief:  # narrowed to a purpose, or incomplete: the requester's own, never the shared brief
            if not options.visit_purpose:
                live.warn("This brief is incomplete, so it was not published. Run again for a complete one.")
            live.focused_brief = brief.model_dump()
            live.focused_report = {"sources": sources, "numbers": numbers, "evidence": evidence, "reddit": reddit}
            self.store.save_focused_run(row["job_id"], key, reviews, {"place": place, "sources": sources, "reddit": reddit})
        else:
            listed = numbers["listed_rating"]
            numbers["inflation_gap"] = round(listed - brief.calibrated_rating, 2) if listed else None
            result = {"place": place, "sources": sources, "brief": brief.model_dump(), "numbers": numbers, "evidence": evidence, "reddit": reddit,
                      "warnings": row["warnings"], "generated_at": now.isoformat(timespec="seconds")}
            self.store.save_run(key, reviews, result)
        self._update(live, "done", stage="done", label="Done")

    async def _read_all(self, live: Live, entries: list[Json], cap: int) -> dict[str, Json]:
        """What each site returned. A site that fails is a warning; all of them failing ends the run."""
        ticks: dict[str, tuple[int, int]] = {}
        problems: list[Exception] = []
        skipped: set[str] = set()

        async def one(e: Json) -> Json | None:
            def tick(done: int, total: int) -> None:
                ticks[e["source"]] = (done, total)
                live.progress(sum(d for d, _ in ticks.values()), sum(t for _, t in ticks.values()))
            try:
                quoted = e.get("reviews")
                entry_cap = min(cap, quoted) if isinstance(quoted, int) and not isinstance(quoted, bool) and quoted >= 0 else cap
                if entry_cap == 0:
                    skipped.add(e["source"])
                    return {"info": {}, "reviews": [], "warnings": [], "blend_applied": False, "complete": True, "exhausted": True}
                got = await self.reader.read(e, entry_cap, tick)
            except (SourceFetchError, DailyCapExceeded) as problem:
                problems.append(problem)
                return None
            for w in got["warnings"]:
                live.warn(w)
            return got

        found = await asyncio.gather(*(one(e) for e in entries))
        reads = {e["source"]: got for e, got in zip(entries, found, strict=True) if got}
        if not reads or (not (set(reads) - skipped) and problems):
            raise next((p for p in problems if isinstance(p, UserError)), UserError("None of the review sites answered. Try again in a few minutes.", 502))
        for e in entries:
            if e["source"] not in reads:
                live.warn(f"{c.SOURCES[e['source']]} could not be read, so this brief leaves it out.")
        return reads

    def _images(self, r: Json) -> list[tuple[bytes, str]]:
        found = [self.photos.open(p["photo_id"]) for p in r["photos"] if p["photo_id"]]
        return [(path.read_bytes(), mime) for path, mime in filter(None, found) if mime in c.JUDGE_IMAGE_MIME][:c.IMAGES_PER_REVIEW]

    async def _reddit(self, live: Live, place: Json, judge: System1) -> list[Json] | None:
        """Reddit posts the decision model says are about this business: judged on the title, then again on the full text. None when the
        search failed, which is not the same as finding nothing."""
        try:
            posts = await self.reader.search_reddit(place)
        except (SourceFetchError, DailyCapExceeded):
            live.warn("Reddit could not be searched for this brief.")
            return None

        async def relevant(items: list[Json]) -> list[Json]:
            scores = await judge.relevance(place, items)
            if None in scores:
                live.warn("Some Reddit posts could not be checked and were left out.")
            return [{**p, "relevance": s} for p, s in zip(items, scores, strict=True) if s is not None and s >= c.RELEVANCE_THRESHOLD]

        hits = sorted(await relevant(posts), key=lambda p: -p["relevance"])[:c.REDDIT_DETAIL_CAP]
        read = await asyncio.gather(*(self.reader.read_reddit_post(p) for p in hits))
        return await relevant([p for p in read if p["content_state"] == "full_text"]) + [p for p in read if p["content_state"] == "title_only"]

    # --- a stored place, asked about for one purpose ------------------------------
    async def refocus(self, key: str, request: RefocusRequest) -> Json:
        """A brief for one visit purpose from stored reviews. Nothing is fetched, judged again or stored."""
        run = self._evidence(key, request.job)
        reviews = self.store.place_reviews(key, run["run_id"])
        model = verdict_model(request.verdict_provider, request.verdict_model)
        verdict_key = need_key(request.keys, request.verdict_provider)
        listings = {s["source"]: s for s in run["sources"]}
        numbers, evidence = build_evidence(reviews, listings, {}, datetime.now(UTC))
        brief, warnings = await synthesize(
            self.client, request.verdict_provider, model, verdict_key, place=run["place"], numbers=numbers, evidence=evidence, reviews=reviews,
            reddit=run["reddit"] or [], purpose=request.visit_purpose, retry_base=self.settings.retry_base_seconds)
        return {"place_key": key, "focused_brief": brief.model_dump(), "warnings": warnings}
