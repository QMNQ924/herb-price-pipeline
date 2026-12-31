"""Read-only metrics for the local SQLite market database."""

from sqlalchemy import text

CATALOG = """
SELECT s.id AS series_id, s.series_code AS code, h.id AS herb_id, h.name AS herb, m.name AS market,
       r.name AS origin, sp.name AS specification, d.code AS source, s.unit_status,
       s.id=c.primary_series_id AS is_primary
FROM price_series s JOIN herb_display_config c ON c.herb_id=s.herb_id
JOIN herb h ON h.id=s.herb_id JOIN market m ON m.id=s.market_id
JOIN herb_specification sp ON sp.id=s.specification_id AND sp.herb_id=h.id
JOIN data_source d ON d.id=s.source_id JOIN region r ON r.id=s.origin_region_id
WHERE c.public_visible=1 AND h.enabled=1 AND m.enabled=1 AND d.enabled=1 AND s.enabled=1
"""


def catalog(session):
    rows = session.execute(text(CATALOG + " ORDER BY h.name, m.name, s.id"))
    columns = tuple(rows.keys())
    return [dict(zip(columns, row, strict=True)) for row in rows]


def quality(session):
    coverage = (
        session.execute(
            text("""
        SELECT s.id, s.enabled, count(p.id) n, count(distinct p.quote_date) days,
               min(p.quote_date) first_day, max(p.quote_date) last_day, s.unit_status
        FROM price_series s LEFT JOIN price_observation p ON p.series_id=s.id
        GROUP BY s.id
    """)
        )
        .mappings()
        .all()
    )
    from datetime import date

    expected = session.scalar(text("SELECT count(*) FROM herb_display_config WHERE public_visible=1"))
    # Archived quotes count towards coverage but have no daily refresh deadline.
    last = max((r.last_day for r in coverage if r.enabled and r.n), default=None)
    return dict(
        observations=sum(r.n for r in coverage),
        series=len(coverage),
        latest=last,
        unknown_units=sum(r.unit_status == "unknown" for r in coverage),
        empty=sum(not r.n for r in coverage),
        behind=sum(bool(r.enabled and r.n and r.last_day != last) for r in coverage),
        duplicates=sum(r.n - r.days for r in coverage),
        missing_days=sum(
            (date.fromisoformat(r.last_day) - date.fromisoformat(r.first_day)).days + 1 - r.days
            for r in coverage
            if r.n
        ),
        invalid_primary=expected - sum(r["is_primary"] for r in catalog(session)),
        revisions=session.scalar(text("SELECT count(*) FROM price_revision")),
    )
