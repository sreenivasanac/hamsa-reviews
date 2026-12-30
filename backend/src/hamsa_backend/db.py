"""SQLite store: cached briefs and reviews, the photo index, jobs, fetch cache, Pangram receipts and daily call caps.

Every write goes through `write()` (BEGIN IMMEDIATE), so check-then-update steps such as the daily caps are atomic
across threads and processes. No table has a column for a visitor's key.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import config as c
from .errors import DailyCapExceeded

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS daily_call_ledger (
  day_utc TEXT, service TEXT, call_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day_utc, service));
CREATE TABLE IF NOT EXISTS briefs (
  place_key TEXT PRIMARY KEY, schema_version INTEGER, name TEXT, address TEXT, city TEXT, category TEXT, verdict_tier TEXT,
  headline_recommendation TEXT, listed_rating REAL, calibrated_rating REAL, inflation_gap REAL, reviews_total INTEGER,
  genuine_count INTEGER, noise_filtered_count INTEGER, sources_json TEXT, place_json TEXT, brief_json TEXT, numbers_json TEXT,
  evidence_json TEXT, reddit_json TEXT, warnings_json TEXT, generated_at TEXT);
CREATE INDEX IF NOT EXISTS briefs_city ON briefs (city);
CREATE INDEX IF NOT EXISTS briefs_category ON briefs (category);
CREATE INDEX IF NOT EXISTS briefs_tier ON briefs (verdict_tier);
CREATE INDEX IF NOT EXISTS briefs_gap ON briefs (inflation_gap);
CREATE INDEX IF NOT EXISTS briefs_generated ON briefs (generated_at DESC);
CREATE TABLE IF NOT EXISTS reviews (
  review_id TEXT, place_key TEXT, run_id TEXT NOT NULL DEFAULT '', source TEXT, date TEXT, time_iso TEXT, stars INTEGER, title TEXT, text TEXT, word_count INTEGER,
  has_photos INTEGER, fetch_bucket TEXT, verdict TEXT, weight REAL, reports_problem REAL, likes INTEGER, link TEXT, author_json TEXT,
  photos_json TEXT, owner_reply_json TEXT, facts_json TEXT, forensics_json TEXT, scores_json TEXT, pangram_json TEXT,
  PRIMARY KEY (place_key, run_id, review_id));
CREATE TABLE IF NOT EXISTS focused_runs (
  job_id TEXT PRIMARY KEY, place_key TEXT, place_json TEXT, sources_json TEXT, reddit_json TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS focused_runs_place ON focused_runs (place_key, created_at DESC);
CREATE INDEX IF NOT EXISTS reviews_verdict ON reviews (place_key, verdict);
CREATE INDEX IF NOT EXISTS reviews_bucket ON reviews (place_key, fetch_bucket);
CREATE INDEX IF NOT EXISTS reviews_source ON reviews (place_key, source, stars);
CREATE INDEX IF NOT EXISTS reviews_date ON reviews (place_key, date DESC);
CREATE TABLE IF NOT EXISTS photos (
  photo_id TEXT PRIMARY KEY, place_key TEXT, review_id TEXT, source_url TEXT UNIQUE, local_path TEXT, mime_type TEXT,
  byte_size INTEGER, status TEXT, fetched_at TEXT);
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, place_key TEXT, stage TEXT, label TEXT, done INTEGER, total INTEGER, error TEXT, place_json TEXT,
  sources_json TEXT, searching_json TEXT, unsearched_json TEXT, sample_json TEXT, ident_json TEXT, warnings_json TEXT,
  created_at REAL, updated_at REAL);
CREATE INDEX IF NOT EXISTS jobs_place ON jobs (place_key, updated_at DESC);
CREATE TABLE IF NOT EXISTS source_cache (cache_key TEXT PRIMARY KEY, payload_json TEXT, complete INTEGER, fetched_at REAL);
CREATE TABLE IF NOT EXISTS pangram_jobs (
  resume_token_hash TEXT PRIMARY KEY, bulk_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, job_id TEXT, place_key TEXT,
  content_hash TEXT, model TEXT, units INTEGER, status TEXT, results_json TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS pangram_cache (
  review_content_hash TEXT, model TEXT, result_json TEXT, cached_at REAL, PRIMARY KEY (review_content_hash, model));
"""
JOB_JSON = ("place", "sources", "searching", "unsearched", "sample", "ident", "warnings")
BRIEF_JSON = ("sources", "place", "brief", "numbers", "evidence", "reddit", "warnings")
RUN_JSON = ("place", "sources", "reddit")  # what a private run keeps besides its reviews; never its purpose
REVIEW_JSON = ("author", "photos", "owner_reply", "facts", "forensics", "scores", "pangram")
CARD_COLUMNS = (
    "place_key, name, address, city, category, verdict_tier, headline_recommendation, listed_rating, calibrated_rating, "
    "inflation_gap, reviews_total, genuine_count, noise_filtered_count, sources_json, generated_at"
)
DIRECTORY_SORTS = {
    "recent": "generated_at DESC", "gap": "inflation_gap DESC", "rating": "calibrated_rating DESC", "name": "name COLLATE NOCASE",
}
REVIEW_SORTS = {
    "newest": "date DESC", "oldest": "date", "stars_low": "stars, date DESC", "stars_high": "stars DESC, date DESC",
    "weight": "weight DESC, date DESC", "problem": "reports_problem DESC, date DESC",
}


def today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO schema_meta VALUES ('schema_version', ?)", (str(c.SCHEMA_VERSION),))

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _all(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    # --- daily call caps --------------------------------------------------------
    def consume_call(self, service: str, cap: int) -> int:
        """Count one server-paid call, or refuse it. The count never passes the cap."""
        day = today_utc()
        with self.write() as db:
            db.execute("INSERT OR IGNORE INTO daily_call_ledger VALUES (?, ?, 0)", (day, service))
            row = db.execute(
                "UPDATE daily_call_ledger SET call_count = call_count + 1 WHERE day_utc = ? AND service = ? AND call_count < ? "
                "RETURNING call_count", (day, service, cap)).fetchone()
        if row is None:
            raise DailyCapExceeded("This server has reached its daily limit for reading reviews. Try again tomorrow.")
        return row["call_count"]

    def calls_today(self, service: str) -> int:
        row = self._one("SELECT call_count FROM daily_call_ledger WHERE day_utc = ? AND service = ?", (today_utc(), service))
        return row["call_count"] if row else 0

    # --- fetch cache ------------------------------------------------------------
    def cache_get(self, key: str, max_age: float = c.CACHE_SECONDS) -> Any | None:
        row = self._one("SELECT payload_json FROM source_cache WHERE cache_key = ? AND complete = 1 AND fetched_at > ?", (key, time.time() - max_age))
        return json.loads(row["payload_json"]) if row else None

    def cache_put(self, key: str, payload: Any) -> None:
        """Only for complete fetches: callers must not store a failed or partial one."""
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO source_cache VALUES (?, ?, 1, ?)", (key, _dump(payload), time.time()))

    # --- jobs -------------------------------------------------------------------
    def save_job(self, job: dict[str, Any]) -> None:
        row = {k: job.get(k) for k in ("job_id", "place_key", "stage", "label", "done", "total", "error", "created_at")}
        row |= {f"{k}_json": _dump(job.get(k)) for k in JOB_JSON} | {"updated_at": time.time()}
        with self.write() as db:
            db.execute(f"INSERT OR REPLACE INTO jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    def _job(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        job = {k: row[k] for k in row.keys() if not k.endswith("_json")}
        return job | {k: json.loads(row[f"{k}_json"] or "null") for k in JOB_JSON}

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._job(self._one("SELECT * FROM jobs WHERE job_id = ? AND created_at > ?", (job_id, time.time() - c.JOB_TTL_SECONDS)))

    def recover_jobs(self) -> int:
        """Jobs that were running when the process died can never finish: say so, and keep what they had found."""
        with self.write() as db:
            return db.execute(
                "UPDATE jobs SET stage = 'error', error = 'The server restarted during this run. Start it again; reviews already read are reused.', "
                "searching_json = '[]', updated_at = ? WHERE stage IN ('matching', 'working')", (time.time(),)).rowcount

    # --- briefs and reviews -----------------------------------------------------
    def save_run(self, place_key: str, reviews: list[dict[str, Any]], result: dict[str, Any]) -> None:
        """Store a purpose-neutral run as the place's public brief, replacing the earlier one and its reviews in one transaction."""
        with self.write() as db:
            db.execute("DELETE FROM reviews WHERE place_key = ? AND run_id = ''", (place_key,))
            self._insert_reviews(db, place_key, "", reviews)
            place, brief, numbers = result["place"], result["brief"], result["numbers"]
            row = {
                "place_key": place_key, "schema_version": c.SCHEMA_VERSION, "name": place.get("name"), "address": place.get("address"),
                "city": place.get("city"), "category": place.get("category"), "verdict_tier": brief["verdict_tier"],
                "headline_recommendation": brief["headline_recommendation"], "listed_rating": numbers["listed_rating"],
                "calibrated_rating": brief["calibrated_rating"], "inflation_gap": numbers["inflation_gap"],
                "reviews_total": numbers["reviews_total"], "genuine_count": numbers["genuine_count"],
                "noise_filtered_count": numbers["noise_filtered_count"], "generated_at": result["generated_at"],
                **{f"{k}_json": _dump(result[k]) for k in BRIEF_JSON},
            }
            db.execute(f"INSERT OR REPLACE INTO briefs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    def save_focused_run(self, job_id: str, place_key: str, reviews: list[dict[str, Any]], run: dict[str, Any]) -> None:
        """Store what a private run read (narrowed to a visit purpose, or an incomplete brief), apart from the public brief's reviews. Old private runs go,
        except the latest of each place."""
        now = time.time()
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO focused_runs VALUES (?, ?, ?, ?, ?, ?)", (job_id, place_key, *(_dump(run[k]) for k in RUN_JSON), now))
            db.execute("DELETE FROM focused_runs WHERE created_at < ? AND EXISTS (SELECT 1 FROM focused_runs AS later "
                       "WHERE later.place_key = focused_runs.place_key AND later.created_at > focused_runs.created_at)", (now - c.JOB_TTL_SECONDS,))
            db.execute("DELETE FROM reviews WHERE run_id = ? OR (run_id != '' AND run_id NOT IN (SELECT job_id FROM focused_runs))", (job_id,))
            self._insert_reviews(db, place_key, job_id, reviews)

    @staticmethod
    def _insert_reviews(db: sqlite3.Connection, place_key: str, run_id: str, reviews: list[dict[str, Any]]) -> None:
        for r in reviews:
            scores = r.get("scores") or {}
            row = {
                "review_id": r["id"], "place_key": place_key, "run_id": run_id, "source": r["source"], "date": r["date"], "time_iso": r.get("time"),
                "stars": r["stars"], "title": r.get("title"), "text": r.get("text"), "word_count": len((r.get("text") or "").split()),
                "has_photos": int(bool(r.get("photos"))), "fetch_bucket": r["fetch_bucket"], "verdict": r["verdict"],
                "weight": scores.get("weight"), "reports_problem": scores.get("reports_problem"), "likes": r.get("likes") or 0,
                "link": r.get("link"), **{f"{k}_json": _dump(r.get(k)) for k in REVIEW_JSON},
            }
            db.execute(f"INSERT OR REPLACE INTO reviews ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    def get_result(self, place_key: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM briefs WHERE place_key = ? AND schema_version = ?", (place_key, c.SCHEMA_VERSION))
        if row is None:
            return None
        return {"place_key": place_key, "generated_at": row["generated_at"], **{k: json.loads(row[f"{k}_json"]) for k in BRIEF_JSON}}

    def directory(self, *, q: str = "", city: str = "", category: str = "", verdict: str = "", min_gap: float | None = None,
                  max_gap: float | None = None, sort: str = "recent", page: int = 1, page_size: int = 20) -> dict[str, Any]:
        where, args = ["schema_version = ?"], [c.SCHEMA_VERSION]
        if q:
            where.append("(name LIKE ? ESCAPE '\\' OR address LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')")
            args += [_like(q)] * 3
        for column, value in (("city", city), ("category", category), ("verdict_tier", verdict)):
            if value:
                where.append(f"{column} = ? COLLATE NOCASE")
                args.append(value)
        for op, value in ((">=", min_gap), ("<=", max_gap)):
            if value is not None:
                where.append(f"inflation_gap {op} ?")
                args.append(value)
        clause = " AND ".join(where)
        total = self._one(f"SELECT COUNT(*) AS n FROM briefs WHERE {clause}", args)["n"]
        rows = self._all(f"SELECT {CARD_COLUMNS} FROM briefs WHERE {clause} ORDER BY {DIRECTORY_SORTS[sort]}, place_key LIMIT ? OFFSET ?",
                         [*args, page_size, (page - 1) * page_size])
        cards = [{**{k: r[k] for k in r.keys() if k != "sources_json"}, "sources": [s["source"] for s in json.loads(r["sources_json"])]} for r in rows]
        facets = {name: [r[column] for r in self._all(f"SELECT DISTINCT {column} FROM briefs WHERE schema_version = ? AND {column} != '' ORDER BY {column}",
                                                      (c.SCHEMA_VERSION,))] for name, column in (("cities", "city"), ("categories", "category"))}
        return {"results": cards, "total": total, "page": page, "page_size": page_size, "facets": facets}

    def _review(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["review_id"], "source": row["source"], "date": row["date"], "time": row["time_iso"], "stars": row["stars"],
            "title": row["title"], "text": row["text"], "fetch_bucket": row["fetch_bucket"], "verdict": row["verdict"],
            "likes": row["likes"], "link": row["link"], **{k: json.loads(row[f"{k}_json"] or "null") for k in REVIEW_JSON},
        }

    def evidence_run(self, place_key: str, job_id: str | None = None) -> dict[str, Any] | None:
        """{run_id, place, sources, reddit} of the run whose reviews answer for a place: the given finished job's own, for as long as its link works; without a
        job the public brief's (run_id ''), or the latest private run's while there is no public one."""
        if job_id:
            row = self._one("SELECT * FROM focused_runs WHERE job_id = ? AND place_key = ? AND created_at > ?",
                            (job_id, place_key, time.time() - c.JOB_TTL_SECONDS))
            job = self.get_job(job_id) if row is None else None
            if row is None and not (job and job["place_key"] == place_key and job["stage"] == "done"):
                return None
        else:
            row = None
        if row is None:
            if public := self.get_result(place_key):
                return {"run_id": "", **{k: public[k] for k in RUN_JSON}}
            if not job_id:
                row = self._one("SELECT * FROM focused_runs WHERE place_key = ? ORDER BY created_at DESC LIMIT 1", (place_key,))
        return {"run_id": row["job_id"], **{k: json.loads(row[f"{k}_json"]) for k in RUN_JSON}} if row else None

    def place_reviews(self, place_key: str, run_id: str = "") -> list[dict[str, Any]]:
        return [self._review(r) for r in self._all("SELECT * FROM reviews WHERE place_key = ? AND run_id = ? ORDER BY date DESC, review_id", (place_key, run_id))]

    def list_reviews(self, place_key: str, run_id: str = "", *, verdict: str | None = None, source: str | None = None, stars: int | None = None,
                     has_photos: bool | None = None, fetch_bucket: str | None = None, q: str = "", review_ids: list[str] | None = None, sort: str = "newest",
                     page: int = 1, page_size: int = 20) -> dict[str, Any] | None:
        """One page of the reviews one run read, or None when nothing is stored for it. `verdict=genuine` covers both genuine tags,
        `verdict=filtered` every judged review that has neither, and `verdict=judged` all the models gave an answer for."""
        if self._one("SELECT 1 FROM reviews WHERE place_key = ? AND run_id = ? LIMIT 1", (place_key, run_id)) is None:
            return None
        where, args = ["place_key = ?", "run_id = ?"], [place_key, run_id]
        if verdict == "genuine":
            where.append("verdict IN (?, ?)")
            args += c.GENUINE_VERDICTS
        elif verdict == "filtered":
            where.append("verdict NOT IN (?, ?, ?)")
            args += (*c.GENUINE_VERDICTS, c.UNSCORED)
        elif verdict == "judged":
            where.append("verdict != ?")
            args.append(c.UNSCORED)
        elif verdict:
            where.append("verdict = ?")
            args.append(verdict)
        for column, value in (("source", source), ("stars", stars), ("fetch_bucket", fetch_bucket),
                              ("has_photos", None if has_photos is None else int(has_photos))):
            if value is not None:
                where.append(f"{column} = ?")
                args.append(value)
        if q:
            where.append("(text LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')")
            args += [_like(q)] * 2
        if review_ids:
            where.append(f"review_id IN ({','.join('?' * len(review_ids))})")
            args += review_ids
        clause = " AND ".join(where)
        total = self._one(f"SELECT COUNT(*) AS n FROM reviews WHERE {clause}", args)["n"]
        rows = self._all(f"SELECT * FROM reviews WHERE {clause} ORDER BY {REVIEW_SORTS[sort]}, review_id LIMIT ? OFFSET ?",
                         [*args, page_size, (page - 1) * page_size])
        return {"results": [self._review(r) for r in rows], "total": total, "page": page, "page_size": page_size}

    # --- photos -----------------------------------------------------------------
    def save_photo(self, row: dict[str, Any]) -> None:
        with self.write() as db:
            db.execute(f"INSERT OR REPLACE INTO photos ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM photos WHERE photo_id = ? AND status = 'cached'", (photo_id,))
        return dict(row) if row else None

    # --- Pangram ----------------------------------------------------------------
    def pangram_cached(self, hashes: list[str], model: str) -> dict[str, Any]:
        found = {}
        for h in hashes:
            row = self._one("SELECT result_json FROM pangram_cache WHERE review_content_hash = ? AND model = ?", (h, model))
            if row:
                found[h] = json.loads(row["result_json"])
        return found

    def pangram_receipt(self, token_hash: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM pangram_jobs WHERE resume_token_hash = ?", (token_hash,))
        return dict(row) if row else None

    def save_pangram_receipt(self, row: dict[str, Any], status: str = "submitted") -> None:
        now = time.time()
        row = {**row, "status": status, "created_at": now, "updated_at": now}
        with self.write() as db:
            db.execute(f"INSERT OR REPLACE INTO pangram_jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    def finish_pangram(self, token_hash: str, status: str, model: str = "", results: dict[str, Any] | None = None) -> None:
        now, results = time.time(), results or {}
        with self.write() as db:
            db.executemany("INSERT OR REPLACE INTO pangram_cache VALUES (?, ?, ?, ?)", [(h, model, _dump(v), now) for h, v in results.items()])
            db.execute("UPDATE pangram_jobs SET status = ?, results_json = ?, updated_at = ? WHERE resume_token_hash = ?",
                       (status, _dump(results), now, token_hash))
