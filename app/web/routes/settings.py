from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from sqlmodel import func, select
from starlette.concurrency import run_in_threadpool

from app.core.account_scope import current_account, feature_allowed
from app.core.account_settings import (
    integration_settings,
    save_integration_settings,
)
from app.core.config import (
    EDITABLE_PARAMETER_DEFAULTS,
    SETTINGS,
    ConfigurationError,
)
from app.core.locking import file_lock
from app.core.permissions import Feature
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.activity_events import setting_detail, summary
from app.persistence.card_owners import (
    active_card_owners,
    resolve_pending_owner,
    set_owner,
    verified_cards,
)
from app.persistence.database import Session, engine
from app.persistence.models import (
    CardBankName,
    CardClosure,
    Statement,
)
from app.persistence.statement_files import queue_archive_refresh
from app.statements.bank_logos import bank_icon
from app.statements.card_status import closed_card_statuses
from app.statements.management import delete_statements_locked
from app.statements.validation import (
    bank_identity,
    card_owner_name,
    format_datetime_display,
    format_period,
    is_valid_iso_date,
    lower_tr,
    statement_needs_review,
)
from app.web.dashboard_data import year_statistics
from app.web.dependencies import (
    ApiLogin,
    CsrfCheck,
    PageLogin,
    require_telegram,
)
from app.web.schemas import (
    CardBankDeleteRequest,
    CardOwnerRequest,
    ParameterSettingsRequest,
    StatementDeleteRequest,
)

router = APIRouter()


def _settings_sort_order(sort_by, direction, columns, id_column):
    if sort_by not in columns:
        raise HTTPException(status_code=400, detail="Geçersiz sıralama seçeneği.")
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=400, detail="Geçersiz sıralama yönü.")
    sort_column = columns[sort_by]
    primary = sort_column.asc() if direction == "asc" else sort_column.desc()
    secondary = id_column.asc() if direction == "asc" else id_column.desc()
    return (primary,) if sort_by == "id" else (primary.nulls_last(), secondary)


_PAGE_SIZE = 10


def _settings_page(total, page, sort_by, direction):
    if page < 1:
        raise HTTPException(status_code=400, detail="Geçersiz sayfa numarası.")
    pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    page = min(page, pages)
    return {
        "sort_by": sort_by,
        "direction": direction,
        "page": page,
        "pages": pages,
        "total": total,
    }, (page - 1) * _PAGE_SIZE


def _protected_mappings(session, verified):
    protected = dict.fromkeys(verified, "Bu kartın doğrulanmış ekstreleri var.")
    for closure in session.exec(select(CardClosure)):
        protected[f"{closure.bank_key}:{closure.card_last_4}"] = "Bu kartın kapanış kaydı var."
        if closure.replacement_bank_key and closure.replacement_card_last_4:
            target = f"{closure.replacement_bank_key}:{closure.replacement_card_last_4}"
            protected[target] = "Bu kart ekstre aktarımında kullanılıyor."
    return protected


def _card_rows(session):
    verified = verified_cards(session)
    protected = _protected_mappings(session, verified)
    owners = active_card_owners()
    statuses = closed_card_statuses(session)
    # Eşlemesi silinen kartı göstermeye devam et, silinen eşlemeyi yeniden oluşturma.
    mappings = {
        f"{row.bank_key}:{row.card_last_4}": row for row in session.exec(select(CardBankName))
    }
    cards = verified.copy()
    for key, row in mappings.items():
        cards.setdefault(key, (bank_identity(row.bank_name)[0], row.bank_key, row.card_last_4))
    for key, (bank, slug, card) in cards.items():
        record = mappings.get(key)
        status = statuses.get((slug, card))
        closed = status.closed_at if status else None
        yield {
            "id": record.id if record else None,
            "key": key,
            "card_last_4": card,
            "bank_name": bank,
            "bank_icon": bank_icon(slug),
            "editable": key in verified,
            "delete_blocked": protected.get(key),
            "owner": card_owner_name(bank, card, owners) if key in verified else "",
            "status": status.status if status else "active",
            "closed_date": format_datetime_display(closed) if closed else None,
            "closed_at_sort": closed.isoformat() if closed else "",
        }


@router.post("/settings/card-bank-names/owner")
def update_card_owner(body: CardOwnerRequest, request: Request, _: ApiLogin, csrf: CsrfCheck):
    key = body.key
    name = body.owner.strip()
    username = current_account.get().username
    with file_lock("pdf-processing"), Session(engine) as session:
        card = verified_cards(session, key.rpartition(":")[2]).get(key)
        if not card:
            raise HTTPException(400, "Bu kart için doğrulanmış ekstre bulunamadı.")
        owners = active_card_owners()
        if body.previous is not None and body.previous != owners.get(key, username):
            raise HTTPException(
                409, "Kart sahibi değişti. Kart Yönetimi’ni yeniden açıp güncel adı kontrol edin."
            )
        custom = name if name and name != username else None
        if owners.get(key) == custom:
            return {"owner": custom or username}
        resolve_pending_owner(session, card[2], discard=True)
        set_owner(session, card[1], card[2], custom)
        queue_archive_refresh(session)
        session.commit()
    write_activity_log("card.owner", summary(card[0], f"•••• {card[2]}"), request)
    return {"owner": custom or username}


@router.get("/settings/card-bank-names")
def card_bank_names(*, _: PageLogin):
    with Session(engine) as session:
        items = sorted(_card_rows(session), key=lambda row: row["id"] or 0, reverse=True)
    return {"items": items, "default_owner": current_account.get().username}


@router.get("/settings/statements")
def statement_settings(
    sort_by: str = "id",
    direction: str = "desc",
    page: int = 1,
    all_records: bool = False,
    year: str = "",
    search: str = "",
    include_years: bool = True,
    *,
    _: PageLogin,
):
    period = func.statement_period(Statement.statement_date)
    filters = []
    if year:
        filters.append(func.substr(period, 1, 4) == year)
    if search.strip():
        text = func.record_text(Statement.id, Statement.bank_name, Statement.card_last_4, Statement.statement_date)
        filters.append(func.instr(text, lower_tr(search.strip())) > 0)
    order = _settings_sort_order(
        sort_by,
        direction,
        {
            "id": Statement.id,
            "bank": func.bank_order(Statement.bank_name),
            "period": period,
            "amount": Statement.total_debt_kurus,
            "card": Statement.card_last_4,
            "created_at": Statement.created_at,
        },
        Statement.id,
    )
    with Session(engine) as session:
        query = select(
            Statement.id,
            Statement.notification_id,
            Statement.bank_name,
            Statement.card_last_4,
            Statement.created_at,
            Statement.statement_date,
            Statement.total_debt_kurus,
            Statement.due_date,
            Statement.next_statement_date,
            Statement.extraction_warnings,
            Statement.manually_reviewed,
        ).where(*filters).order_by(*order)
        # Toplu seçimde aynı listeyi tekrar saymak için ikinci bir sorgu çalıştırma.
        records = session.exec(query).all() if all_records else None
        total = (
            len(records)
            if all_records
            else session.exec(select(func.count()).select_from(Statement).where(*filters)).one()
        )
        result, offset = _settings_page(total, page, sort_by, direction)
        if not all_records:
            records = session.exec(query.offset(offset).limit(_PAGE_SIZE)).all()
        if include_years:
            dates = session.exec(select(Statement.statement_date).distinct())
            result["years"] = sorted({d[:4] for d in dates if is_valid_iso_date(d)}, reverse=True)
    result["items"] = [
        {
            "id": record.id,
            "identity": record.notification_id,
            "bank_name": bank,
            "bank_icon": bank_icon(slug) if slug else "",
            "card_last_4": record.card_last_4 or "-",
            "period": format_period(record.statement_date) if valid else "Dönem bilinmiyor",
            "year": record.statement_date[:4] if valid else "",
            "amount": record.total_debt_kurus,
            "needs_review": statement_needs_review(record),
            "created_at": format_datetime_display(record.created_at),
        }
        for record in records
        for bank, slug in [bank_identity(record.bank_name)]
        for valid in [is_valid_iso_date(record.statement_date)]
    ]
    return result


@router.post("/settings/statements/delete")
async def delete_statement_settings(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = StatementDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(400, "En fazla 50 ekstre seçin. Liste eskiyse sayfayı yenileyin.") from None
    return await run_in_threadpool(_delete_records, body, request)


def _delete_records(body, request):
    with file_lock("pdf-processing"), Session(engine) as session:
        conflicts = delete_statements_locked(body.records, request, session)
        if conflicts:
            raise HTTPException(409, detail={
                "message": "Bazı ekstreler değişti. Hiçbir kayıt silinmedi. Seçiminizi kontrol edin.",
                "conflicts": conflicts,
            })
    return {
        "ok": True,
        "deleted": len(body.records),
        "message": f"{len(body.records)} ekstre başarıyla silindi.",
    }


@router.get("/settings/statistics")
def settings_statistics(_: PageLogin, year: int | None = None):
    with Session(engine) as session:
        return year_statistics(session, year, datetime.now(SETTINGS.timezone).date())


def _parameter_settings_payload():
    settings = integration_settings()
    env_values = {key: settings[key.lower()] for key in EDITABLE_PARAMETER_DEFAULTS}
    editable = [
        {
            "key": "MAIL_SCAN_TIME",
            "label": "Otomatik mail tarama saati",
            "description": "Günlük otomatik mail kontrolünün başlayacağı saat.",
        },
        {
            "key": "DUE_REMINDER_TIME",
            "label": "Son ödeme hatırlatma saati",
            "description": "Vadesi gelen ekstreler için Telegram hatırlatma saati.",
        },
        {
            "key": "DELAYED_MAIL_NOTIFICATION_TIME",
            "label": "Geciken ekstre bildirim saati",
            "description": "Beklenen mail gelmediğinde günlük bildirim saati.",
        },
    ]
    if not feature_allowed(Feature.MAIL_PDF):
        editable = [item for item in editable if item["key"] != "MAIL_SCAN_TIME"]
    if not feature_allowed(Feature.TELEGRAM):
        editable = [item for item in editable if item["key"] == "MAIL_SCAN_TIME"]
    for item in editable:
        defaults = EDITABLE_PARAMETER_DEFAULTS
        item["value"] = env_values.get(item["key"], defaults[item["key"]])
        item["default"] = defaults[item["key"]]
    return {"editable": editable}


@router.get("/settings/parameters")
def get_parameter_settings(_: PageLogin):
    try:
        return _parameter_settings_payload()
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/settings/parameters")
async def save_parameter_settings(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = ParameterSettingsRequest.model_validate(await request.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=400, detail="Çalışma tercihlerinden biri geçersiz."
        ) from exc
    return await run_in_threadpool(_save_times, body, request)


def _save_times(body, request):
    updated = body.model_dump(exclude_none=True)
    if updated.keys() - {"mail_scan_time"}:
        require_telegram()
    if "mail_scan_time" in updated and not feature_allowed(Feature.MAIL_PDF):
        raise HTTPException(403, "Mail tarama yetkiniz yok.")
    if not updated:
        raise HTTPException(400, "En az bir saat seçin.")
    try:
        with file_lock("auth-users"):
            personal = integration_settings()
            before = personal.copy()
            personal.update(updated)
            save_integration_settings(personal)
    except (ConfigurationError, OSError, TimeoutError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if detail := setting_detail(before, updated):
        write_activity_log("settings.parameters", detail, request)
    return {
        "ok": True,
        "message": "Çalışma tercihleri kaydedildi.",
        **_parameter_settings_payload(),
    }


@router.post("/settings/card-bank-names/delete")
async def delete_card_bank_names(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = CardBankDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(400, "Silmek için 1 ile 50 arasında kart eşlemesi seçin.") from None
    return await run_in_threadpool(_delete_mappings, body, request)


def _delete_mappings(body, request):
    cards = body.cards
    with file_lock("pdf-processing"), Session(engine) as session:
        protected = _protected_mappings(session, verified_cards(session))
        records = session.exec(select(CardBankName).where(CardBankName.id.in_(cards))).all()
        for record in records:
            reason = protected.get(f"{record.bank_key}:{record.card_last_4}")
            if reason:
                raise HTTPException(409, f"{reason} Seçilen eşlemeler silinmedi.")
        for record in records:
            session.delete(record)
        session.commit()
    if records:
        write_activity_log("card.mapping", f"{len(records)} eşleme", request)
    return {"ok": True, "deleted": len(records)}
