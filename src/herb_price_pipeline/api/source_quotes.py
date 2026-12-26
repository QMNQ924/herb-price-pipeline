"""Read-only catalogue and quotes for verified public KM and YT series."""
from contextlib import contextmanager, closing
import os
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Path as Param

router = APIRouter(prefix="/api/v1/sources")
Source = Literal["kmzyw", "yt1998"]


@contextmanager
def snapshot():
    default = Path(__file__).resolve().parents[3] / "data/daily_sources/public.sqlite3"
    path = Path(os.environ.get("HERB_SOURCE_QUOTES", default)).resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            yield db
    except sqlite3.Error as exc:
        raise HTTPException(503, "来源行情暂不可用") from exc


@router.get("/{source}/catalog")
def list_series(source: Source):
    with snapshot() as db:
        return [dict(r) for r in db.execute("""
            SELECT code,herb,market,origin,specification,frequency,unit FROM catalog
            WHERE source=? ORDER BY herb,frequency,market,origin,specification,code
        """, (source,))]


@router.get("/{source}/quotes/{code}")
def series_quotes(source: Source, code: str = Param(pattern=r"^(kmzyw|yt1998)-[a-f0-9]{20}$")):
    with snapshot() as db:
        row = db.execute("SELECT * FROM catalog WHERE source=? AND code=?", (source,code)).fetchone()
        if not row:
            raise HTTPException(404, "未找到该来源的品规")
        return dict(source=source, code=code, unit=row["unit"], frequency=row["frequency"],
                    points=[dict(date=r[0], price=str(r[1]), partial=bool(r[2])) for r in db.execute(
                        "SELECT period,price,partial FROM quotes WHERE id=? ORDER BY period",(row["id"],))])
