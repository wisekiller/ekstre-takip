import json
import logging
from datetime import date, datetime, timedelta
from typing import Annotated
from zipfile import BadZipFile
from zlib import error as ZlibError

from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from app.core import log_store
from app.core.config import TURKEY_TIMEZONE
from app.core.system_log import LEVELS, MODULES, public_record
from app.persistence.activity import activity_log_page, search_terms, search_text
from app.persistence.database import engine
from app.web.dependencies import ApiLogin, CsrfCheck, require_admin

router = APIRouter()
Admin = Annotated[None, Depends(require_admin)]
PAGE = 10


class Filters(BaseModel):
    search: str = Field(default="", max_length=120)
    period: str = "all"
    start: date | None = None
    end: date | None = None
    offset: int = Field(default=0, ge=0)
    category: str = "all"
    level: str = ""
    module: str = ""
    revision: str = ""
    page_only: bool = False


def _dates(params):
    today = datetime.now(TURKEY_TIMEZONE).date()
    periods = {"today": 1, "week": 7, "month": 30, "year": 365}
    if params.period == "yesterday":
        day = today - timedelta(days=1)
        return day, day
    if params.period == "all":
        return None, None
    if params.period in periods:
        return today - timedelta(days=periods[params.period] - 1), today
    if (
        params.period == "custom"
        and params.start
        and params.end
        and date(1970, 1, 1) <= params.start <= params.end <= today
    ):
        return params.start, params.end
    raise HTTPException(422, "Tarih aralığını kontrol edin.")


@router.post("/activity-logs/search")
def activities(params: Filters, _: ApiLogin, csrf: CsrfCheck):
    start, end = _dates(params)
    try:
        return activity_log_page(
            engine,
            params.offset,
            params.category,
            search=params.search.strip(),
            start=start,
            end=end,
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(400, "İşlem filtresi geçersiz.") from exc


def _validate(params):
    if (params.level and params.level not in LEVELS) or (
        params.module and params.module not in MODULES
    ):
        raise HTTPException(422, "Log filtresi geçersiz.")
    return _dates(params)


def _matches(params, dates):
    start, end = dates
    terms = search_terms(params.search)
    if params.search.strip() and not terms:
        return
    for raw in log_store.records(start and start.isoformat(), end and end.isoformat()):
        item = public_record(raw)
        if not item or (params.module and item["module"] != params.module):
            continue
        if params.level and item["level"] != params.level:
            continue
        if terms:
            text = search_text(" ".join(map(str, item.values())))
            if not all(term in text for term in terms):
                continue
        yield item


@router.post("/system-logs")
def system_logs(params: Filters, _: Admin, csrf: CsrfCheck):
    dates = _validate(params)
    rows = []
    total = 0
    try:
        revision = log_store.revision()
        if params.revision == revision and params.period in ("today", "all"):
            return {"unchanged": True}
        for item in _matches(params, dates):
            if params.offset <= total < params.offset + PAGE:
                rows.append(item)
            total += 1
            if params.page_only and total > params.offset + PAGE:
                break
    except (OSError, BadZipFile, RuntimeError, EOFError, ZlibError) as exc:
        raise HTTPException(503, "Log dosyaları okunamadı.") from exc
    return {
        "logs": rows,
        "total": None if params.page_only and total > params.offset + PAGE else total,
        "has_more": total > params.offset + PAGE,
        "revision": revision,
    }


def _export(params, dates):
    try:
        for item in _matches(params, dates):
            yield json.dumps(item, ensure_ascii=False) + "\n"
    except (OSError, BadZipFile, RuntimeError, EOFError, ZlibError):
        logging.getLogger(__name__).exception("Log arşivi okunamadı.")
        yield '{"error":"Arşiv okunamadı. İndirme eksik."}\n'


@router.post("/system-logs/download")
def download(filters: Annotated[str, Form(max_length=2048)], _: Admin, csrf: CsrfCheck):
    try:
        params = Filters.model_validate_json(filters)
    except ValidationError as exc:
        raise HTTPException(422, "Log filtresi geçersiz.") from exc
    dates = _validate(params)
    return StreamingResponse(
        _export(params, dates),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="ekstre-logs.jsonl"',
            "Cache-Control": "no-store",
        },
    )
