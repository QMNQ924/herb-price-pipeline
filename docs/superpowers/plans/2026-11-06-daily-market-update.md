# Daily Market Update Implementation Plan

> **For agentic workers:** Execute the delegated daily update unit in the existing checkout. Preserve unrelated changes.

**Goal:** Keep the website working SQLite database current through repeatable collection and verified imports without requiring development work.

**Architecture:** Derive enabled ZYCTD series from an existing working database, validate optional configuration against its stored identities, then reuse the collector and transactional importer. A database-scoped OS lock prevents concurrent updates, atomic daily checkpoints recover interrupted imports, and completed series are not recollected on a same-day retry.

**Tech Stack:** Python, SQLite, SQLAlchemy, existing ZYCTD collector, pytest.

---

- [x] Add `tests/test_daily_market_update.py` covering real collection/import provenance, same-day idempotence, partial retries, import recovery, configuration identity rejection, and released process locks. The first isolated run failed with nine explicit missing-module assertions.
- [x] Add `src/herb_price_pipeline/daily_market.py` with the verified orchestration and `scripts/update_daily_market.py` with explicit database/configuration/data/state paths and a conservative request interval.
- [x] Run `.venv/Scripts/python.exe -m pytest tests/test_daily_market_update.py tests/test_db_importer.py tests/test_runner.py tests/test_client.py --basetemp .tmp-daily-market-final -p no:cacheprovider --tb=short`: 111 passed. Two additional regressions cover force-cycle overlap and recovery after a total source outage.
- [x] Check CLI help and offline configuration export against the actual working-database copy: 132 enabled series, 30 herbs, complete request IDs. The parent agent owns creating that copy, live collection, scheduling, and prediction refresh.

The updater only accepts existing databases outside archive/worktree directories. It preserves source dates, raw SHA-256 evidence, unchanged prices, and importer revision behavior. A successful collection does not assert that the source has published today's quote; the summary records actual source coverage.
