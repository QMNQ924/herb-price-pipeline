import asyncio

import httpx
from starlette.responses import JSONResponse

from herb_price_pipeline.api.live_reads import LiveReads


def service(tmp_path, app, **settings):
    db = tmp_path / "market.sqlite3"
    db.write_bytes(b"old")
    return LiveReads(app, database=db, publication=tmp_path/"monthly.json",
                     prediction=tmp_path/"weekly.json", **settings)


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def test_same_key_collapse_dependencies_change_and_bypass(tmp_path):
    calls = 0

    async def backend(scope, receive, send):
        nonlocal calls
        calls += 1
        await asyncio.sleep(.005)
        await JSONResponse({"calls": calls})(scope, receive, send)

    async def run():
        app = service(tmp_path, backend, entries=1)
        url = "/api/v1/dashboard?herb_id=9"
        async with client(app) as c:
            results = await asyncio.gather(*(c.get(url) for _ in range(30)))
            assert all(r.json() == {"calls": 1} for r in results)
            assert calls == 1
            for file in ("market.sqlite3", "monthly.json", "weekly.json"):
                n = calls
                (tmp_path/file).write_bytes(b"replacement")
                await c.get(url)
                await c.get(url)
                assert calls == n+1
            await c.get(url+"&trend_range=1m")
            await c.get(url)
            assert calls == 6 and len(app.cache) == 1
            for headers in ({"Cookie":"session=abc"}, {"Authorization":"test"}, {"Cache-Control":"no-cache"}):
                await c.get(url, headers=headers)
            assert calls == 9
            (tmp_path/"market.sqlite3-wal").touch()
            await c.get(url)
            await c.get(url)
            assert calls == 11
            for other in ("/api/v1/workspace", "/api/v1/profile/2/analysis", "/api/v1/prices"):
                await c.get(other)
                await c.get(other)
            assert calls == 17

    asyncio.run(run())


def test_bounded_queue_timeout_and_recovery(tmp_path):
    async def run():
        start, finish = asyncio.Event(), asyncio.Event()
        calls = 0

        async def backend(scope, receive, send):
            nonlocal calls
            calls += 1
            start.set()
            await finish.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        app = service(tmp_path, backend, workers=1, capacity=2, wait_seconds=.05)
        async with client(app) as c:
            owner = asyncio.create_task(c.get("/api/v1/profile/1"))
            await start.wait()
            queued = asyncio.create_task(c.get("/api/v1/research"))
            await asyncio.sleep(0)
            assert app.active == 2
            overflow = await c.get("/api/v1/prices")
            assert not queued.done()
            for rejected in [overflow, await queued, await c.get("/api/v1/profile/1")]:
                assert rejected.status_code == 503
                assert rejected.headers["Retry-After"] == "1"
                assert rejected.json()["error"]["code"] == "SERVICE_BUSY"
            assert calls == 1
            finish.set()
            assert (await owner).status_code == 200
            assert (await c.get("/api/v1/research")).status_code == 200
            assert calls == 2 and app.active == 0 and not app.pending

    asyncio.run(run())


def test_errors_private_responses_and_expiration(tmp_path):
    async def run():
        count = 0

        async def backend(scope, receive, send):
            nonlocal count
            count += 1
            if count == 1:
                raise RuntimeError("test")
            result = JSONResponse(count, status_code=503 if count == 2 else 200)
            if count == 3:
                result.headers["Cache-Control"] = "private"
            await result(scope, receive, send)

        app = service(tmp_path, backend, workers=1, ttl=.05)
        async with client(app) as c:
            url = "/api/v1/research"
            try:
                await c.get(url)
            except RuntimeError:
                pass
            assert not app.pending and not app.active
            for value in [2,3,4,4]:
                assert (await c.get(url)).json() == value
            await asyncio.sleep(.06)
            assert (await c.get(url)).json() == 5
    asyncio.run(run())


def test_cancelled_producer_does_not_strand_followers(tmp_path):
    async def run():
        entered = asyncio.Event()

        async def backend(scope, receive, send):
            if not entered.is_set():
                entered.set()
                await asyncio.Event().wait()
            await JSONResponse({"ok":True})(scope, receive, send)

        app = service(tmp_path, backend, workers=1)
        async with client(app) as c:
            first = asyncio.create_task(c.get("/api/v1/profile/2"))
            await entered.wait()
            second = asyncio.create_task(c.get("/api/v1/profile/2"))
            await asyncio.sleep(0)
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
            assert (await second).status_code == 200
            assert not app.pending and not app.active

    asyncio.run(run())


def test_update_during_response_is_not_cached(tmp_path):
    calls = 0

    async def backend(scope, receive, send):
        nonlocal calls
        calls += 1
        if calls == 1:
            (tmp_path/"market.sqlite3").write_bytes(b"updated")
        await JSONResponse(calls)(scope, receive, send)

    async def run():
        app = service(tmp_path, backend)
        async with client(app) as c:
            for expected in [1, 2, 2]:
                assert (await c.get("/api/v1/research")).json() == expected

    asyncio.run(run())


def test_disconnected_queued_query_is_not_executed(tmp_path):
    async def run():
        entered, finish = asyncio.Event(), asyncio.Event()
        calls = 0

        async def backend(scope, receive, send):
            nonlocal calls
            calls += 1
            entered.set()
            await finish.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        async def disconnected():
            return {"type": "http.disconnect"}

        async def unexpected(message):
            raise AssertionError(message)

        app = service(tmp_path, backend, workers=1)
        async with client(app) as c:
            first = asyncio.create_task(c.get("/api/v1/prices"))
            await entered.wait()
            scope = {"type": "http", "path": "/api/v1/research", "method":"GET",
                     "headers": [], "query_string": b""}
            queued = asyncio.create_task(app(scope, disconnected, unexpected))
            await asyncio.sleep(.03)
            finish.set()
            await asyncio.gather(first, queued)
            assert calls == 1 and not app.pending and not app.active

    asyncio.run(run())


def test_public_read_dependencies_and_private_bypass(tmp_path):
    calls = 0

    async def backend(scope, receive, send):
        nonlocal calls
        calls += 1
        await JSONResponse(calls)(scope, receive, send)

    async def run():
        lab, mining = tmp_path / "lab.json", tmp_path / "mining.json"
        lab.touch()
        mining.touch()
        app = service(tmp_path, backend, lab=lab, mining=mining)
        async with client(app) as c:
            for route in ("herbs", "herbs/1/filters", "prices?series_id=1",
                          "prices/trend?series_id=1", "prices/summary?series_id=1",
                          "market-comparison?herb_id=1", "predictions/1", "predictions/status",
                          "anomalies?series_id=1", "mining", "research/lab"):
                url = "/api/v1/" + route
                first = (await c.get(url)).json()
                assert (await c.get(url)).json() == first
                for headers in ({"Cookie": "test=1"}, {"Authorization": "token"},
                                {"Cache-Control": "no-store"},
                                [("Cache-Control", "max-age=0"), ("Cache-Control", "no-cache")]):
                    assert (await c.get(url, headers=headers)).json() != first
                assert (await c.get(url)).json() == first
            for route, source in (("research/lab", lab), ("mining", mining),
                                  ("predictions/1", tmp_path / "weekly.json"),
                                  ("prices?series_id=1", tmp_path / "market.sqlite3")):
                url = "/api/v1/" + route
                previous = (await c.get(url)).json()
                source.write_bytes(b"new version")
                assert (await c.get(url)).json() != previous
            for route in ("anomalies/report", "workspace", "profile/1/analysis",
                          "predictions/internal", "prices/other", "assistant"):
                url = "/api/v1/" + route
                assert (await c.get(url)).json() != (await c.get(url)).json()

    asyncio.run(run())


def test_no_reuse_when_publication_not_configured(tmp_path):
    count = 0

    async def backend(scope, receive, send):
        nonlocal count
        count += 1
        await JSONResponse(count)(scope, receive, send)

    async def run():
        async with client(service(tmp_path, backend)) as c:
            for url in ("/api/v1/research/lab", "/api/v1/mining"):
                assert (await c.get(url)).json() != (await c.get(url)).json()

    asyncio.run(run())
