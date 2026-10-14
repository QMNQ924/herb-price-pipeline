from herb_price_pipeline.models import PriceRecord


def build_quality(
    records: tuple[PriceRecord, ...],
    duplicate_count: int,
    conflict_count: int,
    isolated_count: int,
) -> dict:
    gaps = []
    missing_days = 0
    max_gap_days = 0

    for previous, following in zip(records, records[1:]):
        gap_days = (following.quote_date - previous.quote_date).days - 1
        if gap_days > 0:
            gaps.append(
                {
                    "from": previous.quote_date.isoformat(),
                    "to": following.quote_date.isoformat(),
                    "missing_days": gap_days,
                }
            )
            missing_days += gap_days
            max_gap_days = max(max_gap_days, gap_days)

    return {
        "record_count": len(records),
        "first_date": records[0].quote_date.isoformat() if records else None,
        "last_date": records[-1].quote_date.isoformat() if records else None,
        "missing_days": missing_days,
        "max_gap_days": max_gap_days,
        "gaps": gaps,
        "duplicate_count": duplicate_count,
        "conflict_count": conflict_count,
        "isolated_count": isolated_count,
        "distinct_prices": len({record.price for record in records}),
        "price_changes": sum(
            previous.price != following.price
            for previous, following in zip(records, records[1:])
        ),
    }
