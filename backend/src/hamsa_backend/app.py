"""The HTTP surface. `create_app` takes its settings, HTTP transport and Pangram client so tests run without a network."""
from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config as c
from . import spa
from .db import DIRECTORY_SORTS, REVIEW_SORTS, Store
from .errors import SourceFetchError, UserError
from .inputs import Finder
from .jobs import JobManager, Live, need_key
from .pangram_client import balance, default_factory
from .photos import PhotoCache
from .schemas import RUN_ONLY, AnalyzeRequest, BalanceRequest, EstimateRequest, Keys, PlaceRequest, RefocusRequest, ReviewVerdict, Source, VerdictTier
from .sources import Reader, Upstream

PlaceKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,250}$")]
PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=200)]


def review_ids(ids: Annotated[str | None, Query(max_length=2_000, description="Comma-separated review ids, for the reviews behind one claim")] = None) -> list[str] | None:
    """A bounded list of review ids, or None when the filter is not used."""
    if ids is None:
        return None
    found = list(dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()))
    if not 1 <= len(found) <= c.MAX_REVIEW_ID_FILTER or any(len(i) > c.MAX_REVIEW_ID_CHARS for i in found):
        raise UserError("That list of reviews could not be read.", 422)
    return found


class Guard:
    """Security headers on every answer, and a size limit on every body before it is read."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in c.SECURITY_HEADERS.items():
                    headers[name] = value
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        if scope["method"] in ("POST", "PUT", "PATCH"):
            length = Headers(scope=scope).get("content-length", "")
            if not length.isdigit() or int(length) > c.MAX_BODY_BYTES:
                refusal = JSONResponse({"error": "That request is too large."}, 413 if length.isdigit() else 411)
                return await refusal(scope, receive, send_with_headers)
        await self.app(scope, receive, send_with_headers)


async def live_job(job_id: str, request: Request) -> Live:
    """A dependency, so that an unknown job is a 404 and not a stream that breaks after it started."""
    return request.app.state.jobs.get(job_id)


JobInPath = Annotated[Live, Depends(live_job)]


def create_app(settings: c.Settings | None = None, transport: httpx.AsyncBaseTransport | None = None,
               pangram_factory: Callable[[str], Any] = default_factory) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = settings or c.Settings.from_env()
        store = Store(s.database)
        store.recover_jobs()
        async with httpx.AsyncClient(transport=transport) as client:
            up = Upstream(client, store, s)
            reader, photos = Reader(up), PhotoCache(store, client, s.photo_dir)
            finder = Finder(up, reader, store)
            app.state.settings, app.state.store, app.state.photos, app.state.reader, app.state.finder = s, store, photos, reader, finder
            app.state.jobs = JobManager(store, client, up, reader, finder, photos, s, pangram_factory)
            yield
            await app.state.jobs.close()
        store.close()

    app = FastAPI(title=c.APP_NAME, version=str(c.SCHEMA_VERSION), lifespan=lifespan)
    app.add_middleware(Guard)

    def jobs() -> JobManager:
        return app.state.jobs

    def store() -> Store:
        return app.state.store

    # --- errors: never the input that caused them, which may hold a key ---------
    @app.exception_handler(UserError)
    async def on_user_error(_: Request, e: UserError) -> JSONResponse:
        return JSONResponse({"error": str(e)}, e.status)

    @app.exception_handler(SourceFetchError)
    async def on_source_error(_: Request, e: SourceFetchError) -> JSONResponse:
        return JSONResponse({"error": "The review site did not answer just now. Try again in a minute."}, 502)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(p) for p in x["loc"][1:]) for x in e.errors()} - {""})
        return JSONResponse({"error": f"Check these fields: {', '.join(fields)}." if fields else "That request could not be read.", "fields": fields}, 422)

    @app.exception_handler(HTTPException)
    async def on_http_error(request: Request, e: HTTPException) -> Response:
        """The app's pages and files are served here, after every route had its turn, so none is ever hidden by them."""
        if e.status_code != 404:
            return await http_exception_handler(request, e)
        found = spa.page(app.state.settings.frontend_dist, request.url.path, store().get_result) if request.method in ("GET", "HEAD") else None
        return found or JSONResponse({"error": "Not found."}, 404)

    # --- finding a business -----------------------------------------------------
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        s, db = app.state.settings, store()
        return {"ok": True, "schema_version": c.SCHEMA_VERSION, "treg_remaining": max(0, s.treg_daily_cap - db.calls_today("treg")),
                "places_remaining": max(0, s.places_daily_cap - db.calls_today("places"))}

    @app.get("/api/suggest")
    async def suggest(q: Search, near: Search = "", st: Search = "") -> dict[str, Any]:
        return {"results": await app.state.finder.suggest(q, near, st)}

    @app.post("/api/place")
    async def place(body: PlaceRequest) -> dict[str, Any]:
        return jobs().snapshot(await jobs().place(body))

    # --- price, balance, run ------------------------------------------------------
    @app.post("/api/estimate")
    async def price(body: EstimateRequest) -> dict[str, Any]:
        if body.place_key:
            if extra := sorted(RUN_ONLY & body.model_fields_set):
                raise UserError(f"place_key prices a new question to a stored brief, which takes no {', '.join(extra)}. Leave out place_key to price a run.")
            return jobs().estimate_refocus(body)
        live = jobs().get(body.job) if body.job else None
        return jobs().estimate(body, live, body.sources, body.sample.model_dump() if body.sample else None)

    @app.post("/api/pangram/balance")
    async def pangram_balance(body: BalanceRequest) -> dict[str, Any]:
        available = await balance(pangram_factory(need_key(Keys(pangram=body.key), "pangram")))
        return {"available_balance_usd": float(available), "sufficient_for_estimate": available >= Decimal(str(body.estimate_usd)),
                "note": "This is Pangram API credit. Credits bought for the Pangram website are separate and cannot be used here."}

    @app.post("/api/analyze")
    async def analyze(body: AnalyzeRequest) -> dict[str, Any]:
        return jobs().snapshot(await jobs().analyze(body))

    @app.get("/api/job/{job_id}")
    async def job(live: JobInPath) -> dict[str, Any]:
        return jobs().snapshot(live)

    @app.get("/api/job/{job_id}/events", response_class=EventSourceResponse)
    async def events(live: JobInPath) -> AsyncIterator[ServerSentEvent]:
        stream = jobs().events(live)
        try:
            async for name, data in stream:
                yield ServerSentEvent(event=name, data=data)
        finally:
            await stream.aclose()

    # --- stored briefs ------------------------------------------------------------
    @app.get("/api/directory")
    @app.get("/api/recent")
    async def directory(q: Search = "", city: Search = "", category: Search = "", verdict: VerdictTier | None = None,
                        min_inflation_gap: float | None = None, max_inflation_gap: float | None = None,
                        sort: Literal[*DIRECTORY_SORTS] = "recent", page: PageNumber = 1, page_size: PageSize = 20) -> dict[str, Any]:
        return store().directory(q=q, city=city, category=category, verdict=verdict or "", min_gap=min_inflation_gap, max_gap=max_inflation_gap,
                                 sort=sort, page=page, page_size=page_size)

    @app.get("/api/result/{key}")
    async def result(key: PlaceKey) -> dict[str, Any]:
        found = store().get_result(key)
        if not found:
            raise UserError("There is no brief for this business yet.", 404)
        return found

    @app.get("/api/result/{key}/reviews")
    async def reviews(key: PlaceKey, verdict: Literal["genuine", "filtered", "judged"] | ReviewVerdict | None = None, source: Source | None = None,
                      stars: Annotated[int | None, Query(ge=1, le=5)] = None, has_photos: bool | None = None,
                      fetch_bucket: Literal["recent", "low_star"] | None = None, q: Search = "", sort: Literal[*REVIEW_SORTS] = "newest",
                      page: PageNumber = 1, page_size: PageSize = 20, ids: Annotated[list[str] | None, Depends(review_ids)] = None,
                      job: Annotated[str | None, Query(max_length=32, description="A private run's own evidence")] = None) -> dict[str, Any]:
        run = store().evidence_run(key, job)
        found = run and store().list_reviews(key, run["run_id"], verdict=verdict, source=source, stars=stars, has_photos=has_photos, fetch_bucket=fetch_bucket, q=q,
                                     review_ids=ids, sort=sort, page=page, page_size=page_size)
        if found is None:
            raise UserError("There are no stored reviews for this business.", 404)
        return found

    @app.post("/api/result/{key}/refocus")
    async def refocus(key: PlaceKey, body: RefocusRequest) -> dict[str, Any]:
        return await jobs().refocus(key, body)

    @app.get("/api/reviewer")
    async def reviewer(id: Annotated[str, Query(pattern=r"^\d{10,32}$")], source: Literal["google"] = "google") -> dict[str, Any]:
        return await app.state.reader.reviewer(id)

    @app.get("/api/photos/{photo_id}")
    async def photo(photo_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]) -> FileResponse:
        found = app.state.photos.open(photo_id)
        if not found:
            raise UserError("That photo is not stored here.", 404)
        return FileResponse(found[0], media_type=found[1], headers={"Cache-Control": "public, max-age=86400"})

    return app


app = create_app()
