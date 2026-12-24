from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import PublicErrorEnvelope
from herb_price_pipeline.api.pricing import (
    PriceDetailItem,
    PriceRangeQuery,
    _ensure_public_series,
    _format_price,
    _public_price_rows_query,
    _validate_date_range,
)


router = APIRouter(prefix="/api/v1/exports")
CSV_HEADER = ("日期", "药材", "市场", "产地", "规格", "价格", "价格单位")
FORMULA_PREFIXES = ("=", "+", "-", "@")
CSV_STREAM_BATCH_SIZE = 500


def _safe_csv_text(value: str) -> str:
    return f"'{value}" if value.startswith(FORMULA_PREFIXES) else value


@router.get('/prices.xlsx')
def excel(query: Annotated[PriceRangeQuery, Query()], session: Session=Depends(get_db_session)):
    import xlsxwriter
    _ensure_public_series(session,query.series_id)
    _validate_date_range(query.start_date,query.end_date)
    buffer = io.BytesIO()
    with xlsxwriter.Workbook(buffer,{'in_memory':True,'strings_to_formulas':False,'strings_to_urls':False}) as book:
        sheet = book.add_worksheet('历史行情')
        header = book.add_format({'bold':True,'bg_color':'#154B72','font_color':'white'})
        day = book.add_format({'num_format':'yyyy-mm-dd'})
        price = book.add_format({'num_format':'0.0000'})
        sheet.freeze_panes(1,1)
        sheet.set_column(0,6,20)
        sheet.write_row(0,0,CSV_HEADER,header)
        rows = iter_public_price_rows(session,query)
        count = 0
        try:
            for count,row in enumerate(rows,1):
                sheet.write_datetime(count,0,row.date,day)
                sheet.write_row(count,1,[row.herb,row.market,row.origin,row.specification])
                sheet.write_number(count,5,float(row.price),price)
                sheet.write_string(count,6,row.display_unit)
        finally:
            rows.close()
        sheet.autofilter(0,0,count,6)
    return Response(buffer.getvalue(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':'attachment; filename="prices.xlsx"'})


def _csv_line(values: tuple[str, ...]) -> str:
    buffer = io.StringIO(newline="")
    csv.writer(buffer).writerow(values)
    return buffer.getvalue()


class _PublicPriceRowIterator(Iterator[PriceDetailItem]):
    def __init__(self, result) -> None:
        self._result = result
        self._rows = iter(result)
        self._closed = False

    def __next__(self) -> PriceDetailItem:
        if self._closed:
            raise StopIteration
        try:
            row = next(self._rows)
            return PriceDetailItem(
                date=row.quote_date,
                herb=row.herb,
                market=row.market,
                origin=row.origin,
                specification=row.specification,
                price=_format_price(row.source_price),
            )
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._result.close()


def iter_public_price_rows(
    session: Session,
    query: PriceRangeQuery,
) -> _PublicPriceRowIterator:
    statement = _public_price_rows_query(
        query.series_id,
        query.start_date,
        query.end_date,
    ).execution_options(
        stream_results=True,
        yield_per=CSV_STREAM_BATCH_SIZE,
    )
    result = session.execute(statement)
    return _PublicPriceRowIterator(result)


def _stream_csv(rows: Iterable[PriceDetailItem]) -> Iterator[str]:
    try:
        yield "\ufeff"
        yield _csv_line(CSV_HEADER)
        for row in rows:
            yield _csv_line(
                (
                    row.date.isoformat(),
                    _safe_csv_text(row.herb),
                    _safe_csv_text(row.market),
                    _safe_csv_text(row.origin),
                    _safe_csv_text(row.specification),
                    row.price,
                    row.display_unit,
                )
            )
    finally:
        close = getattr(rows, "close", None)
        if close is not None:
            close()


@router.get(
    "/prices.csv",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "text/csv": {
                    "schema": {"type": "string", "format": "binary"},
                }
            }
        },
        404: {"model": PublicErrorEnvelope},
        422: {"model": PublicErrorEnvelope},
        500: {"model": PublicErrorEnvelope},
        503: {"model": PublicErrorEnvelope},
    },
)
def export_prices_csv(
    query: Annotated[PriceRangeQuery, Query()],
    session: Session = Depends(get_db_session),
) -> StreamingResponse:
    herb_name = _ensure_public_series(session, query.series_id)
    _validate_date_range(query.start_date, query.end_date)
    rows = iter_public_price_rows(session, query)
    export_date = date.today().isoformat()
    utf8_filename = quote(f"{herb_name}-{export_date}.csv", safe="")
    disposition = (
        f'attachment; filename="prices-{export_date}.csv"; '
        f"filename*=UTF-8''{utf8_filename}"
    )
    return StreamingResponse(
        _stream_csv(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )
