from app.persistence.files import queue_archive_refresh
from app.core.account_scope import current_account
from app.core.account_settings import integration_settings, save_integration_settings, pdf_page_limit
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete
from sqlmodel import func, select
from app.persistence.database import Session

from app.persistence.activity import log_application_activity as write_activity_log
from app.core.config import (
    ConfigurationError,
    EDITABLE_PARAMETER_DEFAULTS,
    SETTINGS,
)
from app.persistence.database import engine
from app.integrations.telegram import telegram_notifications_enabled
from app.core.locking import file_lock
from app.persistence.models import ActivityLog, AppSetting, CardBankName, NotificationOutbox, Statement
from app.web.schemas import (
    AccountSettingsRequest,
    CardBankDeleteRequest,
    ParameterSettingsRequest,
    StatementBankUpdateRequest,
    StatementDeleteRequest,
)
from app.statements.banks import bank_key, selectable_bank
from app.statements.card_status import closed_card_statuses
from app.statements.ingestion import update_card_bank_mapping
from app.statements.validation import (
    bank_name_is_unknown,
    format_card_display_name,
    format_datetime_display,
    is_valid_iso_date,
    normalize_bank_name,
    statement_deduplication_key,
    statement_warning_list,
)
from app.statements.changes import record_changes
from app.statements.editing import check_card_change
from app.statements.management import StatementConflictError, delete_statements_locked, refresh_created_notification
from app.web.dependencies import require_csrf, require_page_login as require_login


router = APIRouter()


def _settings_sort_order(sort_by, direction, columns, id_column):
    if sort_by not in columns:
        raise HTTPException(status_code=400, detail="Geçersiz sıralama seçeneği.")
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=400, detail="Geçersiz sıralama yönü.")
    sort_column = columns[sort_by]
    primary = sort_column.asc() if direction == "asc" else sort_column.desc()
    return (primary,) if sort_by == "id" else (primary, id_column.desc())


def _settings_page(session, model, query, page, all_records, page_size=10):
    if page < 1:
        raise HTTPException(status_code=400, detail="Geçersiz sayfa numarası.")
    total = session.exec(select(func.count()).select_from(model)).one()
    pages = max(1, (total + page_size - 1) // page_size)
    current_page = min(page, pages)
    if not all_records:
        query = query.offset((current_page - 1) * page_size).limit(page_size)
    return session.exec(query).all(), current_page, pages, total


@router.get("/settings/card-bank-names")
def card_bank_names(sort_by: str = "id", direction: str = "desc", page: int = 1, all_records: bool = False, _: None = Depends(require_login)):
    order = _settings_sort_order(
        sort_by,
        direction,
        {"id": CardBankName.id, "bank": func.lower(CardBankName.bank_name), "card": CardBankName.card_last_4},
        CardBankName.id,
    )
    with Session(engine) as session:
        records, page, pages, total = _settings_page(
            session, CardBankName, select(CardBankName).order_by(*order), page, all_records
        )
        statuses = closed_card_statuses(session)
    items = []
    for record in records:
        card_status = statuses.get((record.bank_key, record.card_last_4))
        closed_at = card_status.closed_at if card_status else None
        items.append({
            "id": record.id,
            "card_last_4": record.card_last_4,
            "bank_name": normalize_bank_name(record.bank_name),
            "status": card_status.status if card_status else "active",
            "closed_date": format_datetime_display(closed_at) if closed_at else None,
        })
    return {
        "items": items,
        "sort_by": sort_by, "direction": direction, "page": page, "pages": pages, "total": total,
    }


@router.get("/settings/statements")
def statement_settings(sort_by: str = "id", direction: str = "desc", page: int = 1, all_records: bool = False, _: None = Depends(require_login)):
    order = _settings_sort_order(
        sort_by,
        direction,
        {"id": Statement.id, "bank": func.lower(Statement.bank_name), "card": Statement.card_last_4},
        Statement.id,
    )
    with Session(engine) as session:
        records, page, pages, total = _settings_page(
            session,
            Statement,
            select(Statement.id, Statement.bank_name, Statement.card_last_4).order_by(*order),
            page,
            all_records,
        )
    return {
        "items": [
            {
                "id": record[0],
                "bank_name": normalize_bank_name(record[1]),
                "bank_option": selectable_bank(record[1]),
                "card_last_4": record[2] or "-",
            }
            for record in records
        ],
        "sort_by": sort_by,
        "direction": direction,
        "page": page,
        "pages": pages,
        "total": total,
    }


@router.post("/settings/statements/update")
async def update_statement_bank_names(
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    try:
        body = StatementBankUpdateRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Kaydedilecek geçerli bir değişiklik bulunamadı.")
    return await run_in_threadpool(_update_banks, body, request)


def _update_banks(body, request):
    seen_ids = set()
    normalized_changes = []
    for change in body.changes:
        clean_bank_name = selectable_bank(change.bank_name)
        if change.id in seen_ids or not clean_bank_name or bank_name_is_unknown(clean_bank_name):
            raise HTTPException(status_code=400, detail="Listeden bir banka seçin.")
        seen_ids.add(change.id)
        normalized_changes.append((change.id, normalize_bank_name(clean_bank_name)))
    log_details = []
    with file_lock("pdf-processing"), file_lock("notification-delivery"), Session(engine) as session:
        for statement_id, clean_bank_name in normalized_changes:
            statement = session.get(Statement, statement_id)
            if not statement:
                raise HTTPException(status_code=404, detail=f"#{statement_id} numaralı ekstre bulunamadı.")
            if statement.statement_date and statement.card_last_4:
                peers = session.exec(select(Statement.bank_name).where(
                    Statement.id != statement_id, Statement.card_last_4 == statement.card_last_4,
                    Statement.statement_date == statement.statement_date,
                ))
                if any(bank_key(name) == bank_key(clean_bank_name) for name in peers):
                    raise HTTPException(409, detail="Aynı kart ve dönem için zaten bir ekstre var.")
                update_card_bank_mapping(session, statement.card_last_4, clean_bank_name)
            old_bank_name = statement.bank_name
            try:
                check_card_change(session, statement, clean_bank_name, statement.card_last_4, statement.statement_date)
            except StatementConflictError as exc:
                raise HTTPException(409, detail=str(exc)) from exc
            record_changes(session, statement, {"Banka adı": old_bank_name.partition(" (*")[0]},
                           {"Banka adı": clean_bank_name})
            statement.bank_name = format_card_display_name(clean_bank_name, statement.card_last_4)
            statement.deduplication_key = statement_deduplication_key(
                statement.card_last_4,
                clean_bank_name,
                statement.statement_date,
                statement.total_debt,
            )
            session.add(statement)
            refresh_created_notification(session, statement)
            log_details.append(f"Ekstre #{statement_id}: '{old_bank_name}' → '{statement.bank_name}'")
        queue_archive_refresh(session)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail="Bu değişiklik mükerrer bir ekstre kaydı oluşturuyor.")
    write_activity_log("Ekstre banka adları güncellendi", "; ".join(log_details), request)
    return {"ok": True, "updated": len(normalized_changes)}


@router.post("/settings/statements/delete")
async def delete_statement_settings(
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    try:
        body = StatementDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Silinecek ekstreleri seçin.")
    return await run_in_threadpool(_delete_records, body, request)


def _delete_records(body, request):
    with file_lock("pdf-processing"), Session(engine) as session:
        if not delete_statements_locked(body.ids, request, session):
            raise HTTPException(404, detail="Bazı ekstreler bulunamadı. Hiçbir kayıt silinmedi.")
    return {"ok": True, "deleted": len(body.ids), "message": f"{len(body.ids)} ekstre başarıyla silindi."}


@router.get("/settings/statistics")
def settings_statistics(_: None = Depends(require_login)):
    with Session(engine) as session:
        statements = session.exec(select(Statement)).all()
        failed_login = session.exec(
            select(ActivityLog)
            .where(ActivityLog.action == "Başarısız giriş")
            .order_by(ActivityLog.created_at.desc())
        ).first()
    totals_by_year = {}
    review_required = 0
    for statement in statements:
        if bank_name_is_unknown(statement.bank_name) or bool(statement_warning_list(statement)):
            review_required += 1
            continue
        year = None
        if is_valid_iso_date(statement.statement_date):
            year = statement.statement_date[:4]
        elif is_valid_iso_date(statement.due_date):
            year = statement.due_date[:4]
        elif statement.created_at:
            year = str(statement.created_at.year)
        if year:
            totals_by_year[year] = totals_by_year.get(year, 0) + 1
    years = [
        {"year": year, "total": totals_by_year[year]}
        for year in sorted(totals_by_year, reverse=True)
    ]
    return {
        "total": sum(totals_by_year.values()),
        "review_required": review_required,
        "years": years,
        "last_failed_login": (
            {
                "attempted_at": format_datetime_display(failed_login.created_at),
                "username": failed_login.username or "-",
                "client_ip": failed_login.client_ip or "-",
            }
            if failed_login
            else None
        ),
    }


@router.post("/settings/account")
async def save_account_settings(
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    try:
        body = AccountSettingsRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Telegram tercihleri geçersiz.")
    return await run_in_threadpool(_save_telegram_preferences, body, request)


def _save_telegram_preferences(body, request):
    preferences = body.model_dump(exclude_none=True)
    with (
        file_lock("notification-delivery"),
        file_lock("telegram-send"),
        file_lock("notification-outbox"),
        Session(engine) as session,
    ):
        for key, enabled in preferences.items():
            setting = session.get(AppSetting, key) or AppSetting(key=key, value="")
            setting.value = "true" if enabled else "false"
            setting.updated_at = datetime.now(timezone.utc)
            session.add(setting)
        if body.telegram_notifications_enabled is False:
            session.exec(delete(NotificationOutbox).where(NotificationOutbox.status.in_(("pending", "collecting"))))
        session.commit()
        preferences["telegram_notifications_enabled"] = telegram_notifications_enabled(session)
    write_activity_log(
        "Hesap ayarları güncellendi",
        f"Telegram bildirimleri {'açık' if preferences['telegram_notifications_enabled'] else 'kapalı'}. "
        f"Sohbet balonu {'açık' if body.telegram_chat_enabled else 'kapalı'}.",
        request,
    )
    return {"ok": True, **preferences}


def _parameter_settings_payload():
    settings = integration_settings()
    env_values = {key: settings[key.lower()] for key in EDITABLE_PARAMETER_DEFAULTS}
    editable = [
        {"key": "MAIL_SCAN_TIME", "label": "Otomatik mail tarama saati", "description": "Günlük otomatik mail kontrolünün başlayacağı saat."},
        {"key": "DUE_REMINDER_TIME", "label": "Son ödeme hatırlatma saati", "description": "Vadesi gelen ekstreler için Telegram hatırlatma saati."},
        {"key": "DELAYED_MAIL_NOTIFICATION_TIME", "label": "Geciken ekstre bildirim saati", "description": "Beklenen mail gelmediğinde günlük bildirim saati."},
    ]
    for item in editable:
        defaults = EDITABLE_PARAMETER_DEFAULTS
        item["value"] = env_values.get(item["key"], defaults[item["key"]])
        item["default"] = defaults[item["key"]]
    if current_account.get().role == "admin":
        editable.append({
            "key": "PDF_MAX_PAGES", "label": "PDF sayfa sınırı", "type": "number",
            "description": "Tüm hesaplarda yeni yüklemeler ve mail ekleri için geçerlidir.",
            "value": str(pdf_page_limit()), "default": str(SETTINGS.pdf_max_pages),
        })
    readonly = [
        {"label": "Model", "value": SETTINGS.gemini_model},
        {"label": "Zaman dilimi", "value": SETTINGS.timezone_name, "default": "Europe/Istanbul"},
        {"label": "Mail sunucusu", "value": f"{SETTINGS.imap_server}:{SETTINGS.imap_port}", "default": "imap.gmail.com:993"},
    ]
    return {"editable": editable, "readonly": readonly if current_account.get().role == "admin" else []}


@router.get("/settings/parameters")
def get_parameter_settings(_: None = Depends(require_login)):
    try:
        return _parameter_settings_payload()
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/settings/parameters")
async def save_parameter_settings(
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    try:
        body = ParameterSettingsRequest.model_validate(await request.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=400, detail="Parametre değerlerinden biri geçersiz.") from exc
    return await run_in_threadpool(_save_times, body, request)


def _save_times(body, request):
    values = {
        "MAIL_SCAN_TIME": body.mail_scan_time,
        "DUE_REMINDER_TIME": body.due_reminder_time,
        "DELAYED_MAIL_NOTIFICATION_TIME": body.delayed_mail_notification_time,
    }
    if body.pdf_max_pages is not None and current_account.get().role != "admin":
        raise HTTPException(403, detail="PDF sınırını yalnız yöneticiler değiştirebilir.")
    try:
        with file_lock("auth-users"):
            personal = integration_settings()
            personal.update({key.lower(): value for key, value in values.items()})
            save_integration_settings(personal, pdf_limit=body.pdf_max_pages)
    except (ConfigurationError, OSError, TimeoutError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    write_activity_log("Parametre ayarları güncellendi", "Çalışma tercihleri kaydedildi.", request)
    return {"ok": True, "message": "Parametreler kaydedildi.", **_parameter_settings_payload()}


@router.post("/settings/card-bank-names/delete")
async def delete_card_bank_names(
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    try:
        body = CardBankDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Silinecek kart eşlemesini seçin.")
    return await run_in_threadpool(_delete_mappings, body, request)


def _delete_mappings(body, request):
    cards = body.cards
    with Session(engine) as session:
        records = session.exec(select(CardBankName).where(CardBankName.id.in_(cards))).all()
        for record in records:
            session.delete(record)
        session.commit()
    write_activity_log("Kart-banka eşlemesi silindi", f"{len(records)} kart-banka eşlemesi ayarlardan silindi.", request)
    return {"ok": True, "deleted": len(records)}
