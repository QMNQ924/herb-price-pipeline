"""Bounded admission and versioned JSON reuse for the local SQLite web service."""
import asyncio
import os
import re
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import monotonic

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_CHINA = timezone(timedelta(hours=8))

# Only public, parameterized reads. Do not share workspace or assistant responses.
_SHARED = re.compile(
    r"/api/v1/(?:dashboard|rankings|profile/[0-9]+|research|herbs(?:/[0-9]+/filters)?|"
    r"prices(?:/summary|/trend)?|market-comparison|anomalies|predictions/(?:status|[0-9]+))"
)
_READS = re.compile(
    r"/api/v1/(?:herbs|prices(?:/.*)?|anomalies(?:/.*)?|market-comparison|"
    r"predictions(?:/.*)?|mining|research/lab|profile/[0-9]+/analysis)"
)


def bypass_cache(headers):
    return any("no-cache" in field.lower() or "no-store" in field.lower()
               for field in headers.getlist("cache-control"))


def anonymous_read(headers):
    return "authorization" not in headers and "cookie" not in headers and not bypass_cache(headers)


def database_version(database):
    """Only share a read when the SQLite main file alone represents the snapshot."""
    try:
        stat = database.stat()
        for suffix in ("-wal", "-journal"):
            try:
                os.stat(str(database) + suffix)
            except FileNotFoundError:
                continue
            return None
        return stat.st_ino, stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


class PublicStats:
    """Reuse quote-derived results in sync handlers, never sessions or personalized fields."""

    def __init__(self, database, *, entries=1, ttl=30.0):
        self.database = Path(database)
        self.entries = entries
        self.ttl = ttl
        self.cache = OrderedDict()
        self.lock = Lock()

    def read(self, key, compute):
        # Each instance owns one kind of statistic. A simultaneous miss for the
        # same quote snapshot should trigger only one scan in the thread pool.
        with self.lock:
            version = database_version(self.database)
            if version is None:
                self.cache.clear()
            else:
                day = datetime.now(_CHINA).date()
                identity = version, day, key
                hit = self.cache.get(identity)
                if hit and hit[0] > monotonic():
                    self.cache.move_to_end(identity)
                    return hit[1]
                result = compute()
                if version == database_version(self.database):
                    self.cache[identity] = monotonic() + self.ttl, result
                    self.cache.move_to_end(identity)
                    if len(self.cache) > self.entries:
                        self.cache.popitem(last=False)
                return result
        return compute()


class LiveReads:
    def __init__(self, app, *, database, publication, prediction,
                 mining=None, lab=None, workers=5, capacity=128, wait_seconds=2.0, ttl=30.0, entries=128):
        self.app = app
        self.database = Path(database)
        self.files = Path(publication), Path(prediction)
        self.publications = {
            route: Path(filename)
            for route, filename in (("/api/v1/mining", mining), ("/api/v1/research/lab", lab))
            if filename
        }
        self.slots = asyncio.Semaphore(workers)
        self.capacity = capacity
        self.wait_seconds = wait_seconds
        self.ttl = ttl
        self.entries = entries
        self.active = 0
        self.pending = {}
        self.cache = OrderedDict()

    def version(self, route):
        db = database_version(self.database)
        if db is None:
            return None
        # The weekly stale flag and research actuals change at midnight in China.
        result = [db, datetime.now(_CHINA).date()]
        if route in self.publications:
            files = (self.publications[route],)
        elif route.startswith("/api/v1/predictions/"):
            files = self.files[1:]
        elif route.startswith("/api/v1/profile/") or route in (
                "/api/v1/dashboard", "/api/v1/rankings", "/api/v1/research"):
            files = self.files
        else:
            files = ()
        for path in files:
            try:
                stat = path.stat()
            except FileNotFoundError:
                if route in self.publications:
                    return None
                result.append(None)
            except OSError:
                return None
            else:
                result.append((stat.st_ino, stat.st_size, stat.st_mtime_ns))
        return tuple(result)

    @staticmethod
    async def busy(scope, receive, send):
        response = JSONResponse(
            {"error": {"code": "SERVICE_BUSY", "message": "查询繁忙，请稍后重试", "details": {}}},
            status_code=503, headers={"Retry-After": "1", "Cache-Control": "no-store"},
        )
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET":
            return await self.app(scope, receive, send)
        path = scope["path"]
        shared = _SHARED.fullmatch(path) or path in self.publications
        if not shared and not _READS.fullmatch(path):
            return await self.app(scope, receive, send)
        if self.active >= self.capacity:
            return await self.busy(scope, receive, send)

        self.active += 1
        try:
            headers = Headers(scope=scope)
            reusable = (shared and len(scope["query_string"]) <= 512 and anonymous_read(headers)
                        and (path != "/api/v1/prices" or scope["query_string"]))
            started = monotonic()
            deadline = started + self.wait_seconds
            key = None
            while reusable:
                version = self.version(path)
                if version is None:
                    break
                key = path, scope["query_string"], version
                hit = self.cache.get(key)
                if hit and hit[0] > monotonic():
                    self.cache.move_to_end(key)
                    return await Response(hit[1], media_type="application/json")(scope, receive, send)
                event = self.pending.get(key)
                if event is None:
                    self.pending[key] = asyncio.Event()
                    break
                try:
                    await asyncio.wait_for(event.wait(), deadline - monotonic())
                except TimeoutError:
                    return await self.busy(scope, receive, send)
                key = None

            try:
                try:
                    await asyncio.wait_for(self.slots.acquire(), deadline - monotonic())
                except TimeoutError:
                    return await self.busy(scope, receive, send)
                try:
                    # These GET routes have no body. Skip queued work abandoned by the browser.
                    if monotonic() - started > 0.01 and await Request(scope, receive).is_disconnected():
                        return
                    if key is None:
                        return await self.app(scope, receive, send)
                    await self._produce(key, scope, receive, send)
                finally:
                    self.slots.release()
            finally:
                if key is not None:
                    self.pending.pop(key).set()
        finally:
            self.active -= 1

    async def _produce(self, key, scope, receive, send):
        eligible = False

        async def capture(message):
            nonlocal eligible
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                eligible = (message["status"] == 200
                            and headers.get("content-type") == "application/json"
                            and set(headers.keys()) <= {"content-length", "content-type"})
            elif message["type"] == "http.response.body" and eligible:
                body = message.get("body", b"")
                if (not message.get("more_body") and 0 < len(body) <= 256 * 1024
                        and self.version(key[0]) == key[-1]):
                    self.cache[key] = monotonic() + self.ttl, body
                    self.cache.move_to_end(key)
                    if len(self.cache) > self.entries:
                        self.cache.popitem(last=False)
                eligible = False
            await send(message)

        await self.app(scope, receive, capture)
