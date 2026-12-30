"""Optional Pangram 4.2 bulk check of long reviews, on the visitor's own Pangram credit.

A bulk job is paid when it is submitted. Its receipt is therefore stored before it is sent ("pending") and again with the job's
id before the first poll, under the hash of a resume token only that visitor holds, so an interrupted run picks the same job up
instead of paying twice. A run that brings an open receipt only ever collects that check: a new one is bought only by a run without
one, priced and checked against the credit. Finished scores are
cached per review text and shared: they reveal nothing about whose key paid.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from pangram import Pangram

from . import config as c
from .db import Store
from .errors import ProviderError, UserError
from .estimator import pangram_units, words
from .system1 import provider_message

Factory = Callable[[str], Any]
POLL_TRIES = 4  # a paid job outlives a few dropped polls
SDK_STATUS = re.compile(r"Error returned by API: \[(\d{3})\]")  # how the SDK's bulk calls report an HTTP status
# A receipt is kept while its job may still be collected. "unavailable": the key last used could not open it.
# What the visitor can do about it is told by `open_check`, never in a warning: warnings are published with the brief.
OPEN = ("submitted", "unavailable")
PENDING = "pending"  # sent, but no answer arrived: Pangram returns the same job for the same key and texts
REFUSED = (400, 401, 402, 403, 413, 422, 429)
FINISHED = ("succeeded", "failed", "partial")
UNAVAILABLE = "The Pangram check could not be opened, so this brief was written without it."
STOPPED = "Pangram stopped answering, so this brief was written without it."
SLOW = "Pangram had not finished, so this brief was written without it."
RECEIPT_FIELDS = ("resume_token_hash", "bulk_id", "idempotency_key", "job_id", "place_key", "content_hash", "model", "units")
RESULT_FIELDS = ("prediction_short", "headline", "prediction", "fraction_ai", "fraction_ai_assisted", "fraction_human")
UNSURE_CONFIDENCE = ("Low", "Medium")
UNSURE_WORDS = ("possibly", "short")  # Pangram's own wording for a result it is not sure of
SHORT_TEXT_CAVEAT = "Pangram is less certain about this text: it is short, or Pangram did not report high confidence."


def default_factory(key: str) -> Pangram:
    return Pangram(api_key=key)


def _kept(result: dict[str, Any]) -> dict[str, Any]:
    """What is stored of one result: Pangram's own labels, shares and confidences, without the text it repeats."""
    return {**{k: result.get(k) for k in RESULT_FIELDS}, "window_confidences": [w.get("confidence") for w in result.get("windows") or []]}


def described(result: dict[str, Any], word_count: int) -> dict[str, Any]:
    """A result with its word count and, where Pangram is unsure or the text is short, a plain note saying so. Nothing is judged here."""
    said = f"{result.get('prediction_short') or ''} {result.get('headline') or ''}".casefold()
    unsure = (word_count < c.PANGRAM_SHORT_WORDS or any(x in UNSURE_CONFIDENCE for x in result.get("window_confidences") or [])
              or any(w in said for w in UNSURE_WORDS))
    return {**result, "word_count": word_count, **({"short_text_caveat": SHORT_TEXT_CAVEAT} if unsure else {})}


class ReceiptUnavailable(Exception):
    """Pangram knows no such job for this key."""


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def _call(method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """One blocking SDK call off the event loop. The SDK's own error text can quote the request, so it is dropped."""
    try:
        return await asyncio.to_thread(method, *args, **kwargs)
    except Exception as e:  # noqa: BLE001 - the SDK raises ValueError, requests errors and its own types
        found = SDK_STATUS.match(str(e))
        status = getattr(e, "status_code", None) or (int(found[1]) if found else None)
        problem = ProviderError(provider_message("pangram", status))
        problem.upstream_status = status
        raise problem from None


async def balance(client: Any) -> Decimal:
    """Live API credit in USD; also the cheapest check that a key works."""
    found = await _call(client.get_balance)
    try:
        return Decimal(str(found["available_balance_usd"]))
    except (KeyError, TypeError, InvalidOperation):
        raise ProviderError(provider_message("pangram", None)) from None


def _receipt_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def resume_token(store: Store, supplied: str | None) -> str:
    """The visitor's token while its job is still open or was never submitted, otherwise a new one."""
    if supplied and len(supplied) >= 32:
        receipt = store.pangram_receipt(_receipt_hash(supplied))
        if receipt is None or receipt["status"] in (*OPEN, PENDING):
            return supplied
    return secrets.token_urlsafe(32)


def open_check(store: Store, token: str | None) -> dict[str, Any] | None:
    """The token's check while a run can still collect it: its status and its whole price. A "pending" one is billed once: when it
    was first sent, or on collection if Pangram never got it."""
    receipt = store.pangram_receipt(_receipt_hash(token)) if token else None
    if not receipt or receipt["status"] not in (*OPEN, PENDING):
        return None
    return {"status": receipt["status"], "usd": round(receipt["units"] * c.PANGRAM_USD_PER_UNIT, 2)}


class PangramCheck:
    def __init__(self, store: Store, client: Any, token: str, poll_seconds: float, timeout: float = c.PANGRAM_TIMEOUT_SECONDS) -> None:
        self.store, self.client, self.poll_seconds, self.timeout = store, client, poll_seconds, timeout
        self.token_hash = _receipt_hash(token)

    async def run(self, reviews: list[dict[str, Any]], budget_usd: float, job_id: str, place_key: str,
                  progress: Callable[[int, int], None]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """({review id: detector result}, warnings) for reviews of 50 words or more."""
        warnings: list[str] = []
        hashes = {r["id"]: content_hash(r["text"]) for r in reviews if words(r) >= c.PANGRAM_MIN_WORDS}
        receipt = self.store.pangram_receipt(self.token_hash)
        resumed = bool(receipt and receipt["status"] in (*OPEN, PENDING))
        if resumed and receipt["status"] == PENDING:  # the very same texts again, whatever this run reads: Pangram then returns the first job
            row = {k: receipt[k] for k in RECEIPT_FIELDS}
            warnings += await self._send(json.loads(receipt["results_json"]), row, progress, replay=True)
        elif resumed:
            try:
                warnings += await self._finish(receipt["bulk_id"], progress)
            except ReceiptUnavailable:
                self.store.finish_pangram(self.token_hash, "unavailable")
                warnings.append(UNAVAILABLE)
        else:
            known = self.store.pangram_cached(list(hashes.values()), c.PANGRAM_MODEL)
            items, units, skipped = self._affordable(reviews, hashes, known, budget_usd)
            if skipped:
                warnings.append(f"Pangram stopped at the quoted price; {skipped} long reviews were not checked.")
            if items:
                warnings += await self._buy(items, units, job_id, place_key, progress)
        found = self.store.pangram_cached(list(hashes.values()), c.PANGRAM_MODEL)
        if resumed and (missing := len(set(hashes.values()) - found.keys())) and not warnings:
            warnings.append(f"{missing} long reviews were not part of the Pangram check.")
        counts = {r["id"]: words(r) for r in reviews}
        return {rid: described(found[h], counts[rid]) for rid, h in hashes.items() if h in found}, warnings

    @staticmethod
    def _affordable(reviews: list[dict[str, Any]], hashes: dict[str, str], known: dict[str, Any], budget_usd: float) -> tuple[list[dict[str, str]], int, int]:
        """(items to submit, their billed units, reviews left out), newest first, inside the budget."""
        items, units, skipped, seen = [], 0, 0, set(known)
        for r in sorted(reviews, key=lambda r: r["date"], reverse=True):
            h = hashes.get(r["id"])
            if not h or h in seen:
                continue
            seen.add(h)
            if (units + pangram_units(r)) * c.PANGRAM_USD_PER_UNIT > budget_usd + 1e-9:
                skipped += 1
                continue
            units += pangram_units(r)
            items.append({"id": h, "text": r["text"]})
        return items, units, skipped

    async def _buy(self, items: list[dict[str, str]], units: int, job_id: str, place_key: str, progress: Callable[[int, int], None]) -> list[str]:
        price = Decimal(units) * Decimal(str(c.PANGRAM_USD_PER_UNIT))
        available = await balance(self.client)
        if available < price:
            raise UserError(f"Your Pangram API credit is ${available:.2f}, and checking these reviews needs ${price:.2f}. "
                            "Add API credit (website credits do not count) or run without Pangram.")
        batch = content_hash("\n".join(sorted(i["id"] for i in items)))
        key = hashlib.sha256(f"{batch}:{self.token_hash}".encode()).hexdigest()[:32]
        row = dict(zip(RECEIPT_FIELDS, (self.token_hash, "", key, job_id, place_key, batch, c.PANGRAM_MODEL, units), strict=True))
        # until Pangram answers, the row holds the texts sent in place of results: only the same texts are recognized as the same job
        self.store.save_pangram_receipt({**row, "results_json": json.dumps(items)}, PENDING)
        return await self._send(items, row, progress, replay=False)

    async def _send(self, items: list[dict[str, str]], row: dict[str, Any], progress: Callable[[int, int], None], *, replay: bool) -> list[str]:
        try:
            sent = await _call(self.client.submit_bulk, items=items, model=row["model"], idempotency_key=row["idempotency_key"])
        except ProviderError as e:
            if e.upstream_status in REFUSED and not replay:  # nothing was started, so the next run checks the credit again
                self.store.finish_pangram(self.token_hash, "failed")
            raise
        if not isinstance(sent, dict) or not sent.get("bulk_id"):
            raise ProviderError(provider_message("pangram", None))
        self.store.save_pangram_receipt({**row, "bulk_id": sent["bulk_id"]})
        try:
            return await self._finish(sent["bulk_id"], progress, len(items))
        except ReceiptUnavailable:  # paid a moment ago: keep the receipt open for the next run
            return [STOPPED]

    async def _finish(self, bulk_id: str, progress: Callable[[int, int], None], sent: int = 0) -> list[str]:
        """Wait for a submitted job of `sent` texts (0 when resumed) and cache its scores. A job that is merely slow keeps its receipt open."""
        deadline, misses = time.monotonic() + self.timeout, 0
        try:
            while True:
                try:
                    status, misses = await _call(self.client.get_bulk_status, bulk_id), 0
                except ProviderError as e:
                    misses += 1
                    if e.upstream_status == 404 or misses >= POLL_TRIES:
                        raise
                    await asyncio.sleep(self.poll_seconds)
                    continue
                total = int(status.get("total_items") or 0)
                progress(int(status.get("completed_items") or 0), total)
                if status["status"] in FINISHED:
                    break
                if time.monotonic() >= deadline:
                    return [SLOW]
                await asyncio.sleep(self.poll_seconds)
            if status["status"] == "failed":
                self.store.finish_pangram(self.token_hash, "failed")
                return ["Pangram could not check these reviews, so this brief was written without it."]
            got = await _call(self.client.get_bulk_results, bulk_id)
            results = {i["id"]: _kept(i["result"]) for i in got["items"] if i.get("result")}
            slots = max(sent, total, int(got.get("total_items") or 0), len(got["items"]) + len(got.get("failed_items") or []))
        except (ProviderError, KeyError, TypeError, ValueError) as e:
            if getattr(e, "upstream_status", None) == 404:
                raise ReceiptUnavailable from None
            return [STOPPED]
        self.store.finish_pangram(self.token_hash, "completed", c.PANGRAM_MODEL, results)
        lost = slots - len(results)
        return [f"Pangram could not read {lost} of the long reviews."] if lost else []
