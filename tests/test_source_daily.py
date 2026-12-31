from datetime import date
import sqlite3

import pytest

from scripts import update_source_quotes as update

DAY = date(2026, 12, 28)


def test_cached_batch_can_resume_without_contacting_source(monkeypatch, tmp_path):
    monkeypatch.setattr(update, "BASE", tmp_path)
    monkeypatch.setattr(update, "EXPECTED", {"kmzyw": 1})
    folder = tmp_path / "runs" / str(DAY) / "kmzyw"
    folder.mkdir(parents=True)
    (folder / "test.meta").touch()
    monkeypatch.setattr(
        update.PublicClient, "fetch", lambda *a, **k: pytest.fail("network")
    )
    monkeypatch.setattr(update, "fetch", lambda *a: ({}, [{"price": "3"}]))
    specs = {
        "test": (
            {"source": "kmzyw", "frequency": "daily"},
            {"url": "https://www.kmzyw.com.cn/"},
        )
    }
    assert update.collect("kmzyw", specs, DAY)["completed"] == 1


def test_stop_is_respected_on_same_batch_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "BASE", tmp_path)
    folder = tmp_path / "runs" / str(DAY) / "kmzyw"
    update.write(
        folder / "collection.json",
        {"stopped": True, "errors": {"test": "source access control"}},
    )
    monkeypatch.setattr(
        update.PublicClient, "fetch", lambda *a, **k: pytest.fail("network")
    )
    with pytest.raises(ValueError, match="source access control"):
        update.collect("kmzyw", {}, DAY)


def test_morning_catchup_does_not_replace_evening_collection(monkeypatch):
    with sqlite3.connect(":memory:") as db:
        db.execute("""CREATE TABLE ingest_run(id INTEGER PRIMARY KEY,run_code TEXT UNIQUE,
            task_type,status,started_at,requested_series_count,success_count,failed_count,
            skipped_count,inserted_observation_count,revised_observation_count,finished_at)""")
        monkeypatch.setattr(update, "setup_monthly", lambda db: None)
        monkeypatch.setattr(update, "apply_series", lambda *args: None)
        args = db, "kmzyw", DAY, {"one": ({}, [])}
        assert update.ingest(*args, backfill=True)["status"] == "success"
        assert update.ingest(*args, backfill=True)["status"] == "already_complete"
        assert update.ingest(*args)["status"] == "success"
        assert update.ingest(*args)["status"] == "already_complete"
        assert db.execute("SELECT count(*) FROM ingest_run").fetchone()[0] == 2
        with pytest.raises(ValueError, match="newer batch"):
            update.ingest(db, "kmzyw", date(2026, 12, 27), {}, backfill=True)
        other = db, "yt1998", DAY, {"other": ({}, [])}
        update.ingest(*other)
        with pytest.raises(ValueError, match="newer batch"):
            update.ingest(*other, backfill=True)


def test_successful_publication_requires_matching_day_host_and_snapshot(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(update, "BASE", tmp_path)
    snapshot = tmp_path / "public.sqlite3"
    snapshot.write_bytes(b"test")
    digest = update.sha(b"test")
    report = dict(
        day=str(DAY),
        host="server",
        errors={},
        sources={
            k: {"completed": n, "requested": n} for k, n in update.EXPECTED.items()
        },
        snapshot={"sha256": digest, "remote": {"mode": "apply", "sha256": digest}},
    )
    update.write(tmp_path / "latest.json", report)
    assert update.published(DAY, "server")
    assert not update.published(DAY, "other")
    assert not update.published(date(2026, 12, 29), "server")
    snapshot.write_bytes(b"changed")
    assert not update.published(DAY, "server")


@pytest.mark.parametrize(
    "period,added,issue",
    [
        ("2026-10-29", ["2026-12-27"], "missing 58"),
        ("2026-12-25", ["2026-12-25"], "stale"),
        ("2026-10", ["2026-12-01"], "missing 1"),
        ("2026-10", ["2026-10-01"], "stale"),
        ("2026-12-27", ["2026-12-26"], "regressed"),
    ],
)
def test_incomplete_extension_is_detected(period, added, issue):
    with pytest.raises(ValueError, match=issue):
        update.check_extension(
            "sample", period, [{"quote_date": d} for d in added], DAY
        )


def test_extension_across_calendar_boundaries():
    new_year = date(2027, 1, 1)
    update.check_extension(
        "test", "2026-12-30", [{"quote_date": "2026-12-31"}], new_year
    )
    update.check_extension("test", "2026-11", [{"quote_date": "2026-12-01"}], new_year)
    update.check_extension("test", "2026-12", [{"quote_date": "2027-01-01"}], new_year)


def test_orphaned_body_is_not_replaced_on_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "ROOT", tmp_path)
    raw = tmp_path / "one.json"
    raw.write_bytes(b"original")
    with pytest.raises(ValueError, match="missing receipt"):
        update.fetch(None, {"series_id": "one"}, {}, DAY, tmp_path)
    assert raw.read_bytes() == b"original"


def test_remote_rejects_missing_quotes_reverted_months_and_older_revisions():
    from scripts.sync_source_quotes import guard_replacement

    with sqlite3.connect(":memory:") as db:
        db.execute("ATTACH ':memory:' AS old")
        for schema in ("old", "main"):
            db.execute(f"CREATE TABLE {schema}.catalog(id,code)")
            db.execute(f"INSERT INTO {schema}.catalog VALUES(1,'kmzyw-1')")
            db.execute(f"CREATE TABLE {schema}.quotes(id,period,partial,price)")
            db.execute(f"INSERT INTO {schema}.quotes VALUES(1,'2026-11',0,50)")
        guard_replacement(db)  # previous release without batch metadata
        db.execute("UPDATE main.quotes SET partial=1")
        with pytest.raises(ValueError, match="finalized"):
            guard_replacement(db)
        db.execute("UPDATE main.quotes SET partial=0,price=51")
        for schema in ("old", "main"):
            db.execute(f"CREATE TABLE {schema}.batches(source,version)")
            db.execute(f"INSERT INTO {schema}.batches VALUES('kmzyw','2026-12-28-1')")
        db.execute("UPDATE main.batches SET version='2026-12-28-0'")
        with pytest.raises(ValueError, match="older"):
            guard_replacement(db)
        db.execute("UPDATE main.batches SET version='2026-12-29-1'")
        guard_replacement(db)
        db.execute("DELETE FROM main.quotes")
        with pytest.raises(ValueError, match="drop"):
            guard_replacement(db)


def test_server_checks_live_api_for_every_frequency():
    from scripts.sync_source_quotes import verify_api

    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE catalog(id,code,source,frequency)")
        db.execute("CREATE TABLE quotes(id,period,price,partial)")
        samples = {}
        for i, (source, frequency, period) in enumerate(
            [
                ("kmzyw", "daily", "2026-12-27"),
                ("kmzyw", "monthly", "2026-12"),
                ("yt1998", "daily", "2026-12-27"),
            ]
        ):
            code = f"{source}-{i}"
            db.execute(
                "INSERT INTO catalog VALUES(?,?,?,?)", (i, code, source, frequency)
            )
            db.execute(
                "INSERT INTO quotes VALUES(?,?,?,?)", (i, period, 10, int(i == 1))
            )
            samples[f"{source}/quotes/{code}"] = dict(
                source=source,
                code=code,
                frequency=frequency,
                points=[{"date": period, "price": "10.00", "partial": i == 1}],
            )
        assert len(verify_api(db, samples.__getitem__)) == 3
        samples["kmzyw/quotes/kmzyw-1"]["points"][0]["partial"] = False
        with pytest.raises(ValueError, match="API"):
            verify_api(db, samples.__getitem__)


def test_scheduled_retry_refreshes_comparison_even_after_daily_publication(
    tmp_path, monkeypatch
):
    import sys
    from scripts import source_comparison

    calls = []
    monkeypatch.setattr(update, "BASE", tmp_path)
    monkeypatch.setattr(update, "published", lambda *args: True)
    monkeypatch.setattr(
        update, "catalogue", lambda: pytest.fail("duplicate collection")
    )
    monkeypatch.setattr(
        sys, "argv", ["update_source_quotes.py", "--scheduled", "--host", "server"]
    )

    def run(host, *, fetch):
        calls.append((host, fetch))
        return {"origin_error": None}

    monkeypatch.setattr(source_comparison, "run", run, raising=False)
    assert update.main() == 0
    assert calls == [("server", True)]
