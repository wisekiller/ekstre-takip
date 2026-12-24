import json
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import and_, delete
from sqlmodel import func, select
from starlette.concurrency import run_in_threadpool

from app.core.account_scope import current_account
from app.core.account_settings import (
    integration_settings,
    pdf_page_limit,
    save_integration_settings,
)
from app.core.config import (
    DEFAULTS,
    EDITABLE_PARAMETER_DEFAULTS,
    SETTINGS,
    ConfigurationError,
)
from app.core.locking import file_lock
from app.integrations.telegram import telegram_notifications_enabled
from app.notifications.messages import reminder_days
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.activity import login_failure
from app.persistence.activity_events import setting_detail
from app.persistence.database import Session, engine
from app.persistence.models import (
    ActivityLog,
    AppSetting,
    CardBankName,
    CardClosure,
    NotificationOutbox,
    Statement,
)
from app.statements.bank_logos import bank_icon
from app.statements.card_status import closed_card_statuses
from app.statements.management import delete_statements_locked
from app.statements.validation import (
    format_datetime_display,
    is_valid_iso_date,
    normalize_bank_name,
    statement_needs_review,
)
from app.web.dependencies import CsrfCheck, PageLogin
from app.web.schemas import (
    AccountSettingsRequest,
    CardBankDeleteRequest,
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
    return (primary,) if sort_by == "id" else (primary, id_column.desc())


def _settings_page(session, model, query, page, all_records, page_size=10):
    if page < 1:
        raise HTTPException(status_code=400, detail="Geçersiz sayfa numarası.")
    records = session.exec(query).all() if all_records else None
    total = (
        len(records) if all_records else session.exec(select(func.count()).select_from(model)).one()
    )
    pages = max(1, (total + page_size - 1) // page_size)
    current_page = min(page, pages)
    if not all_records:
        records = session.exec(query.offset((current_page - 1) * page_size).limit(page_size)).all()
    return records, current_page, pages, total


@router.get("/settings/card-bank-names")
def card_bank_names(
    sort_by: str = "id",
    direction: str = "desc",
    page: int = 1,
    all_records: bool = False,
    *,
    _: PageLogin,
):
    order = _settings_sort_order(
        sort_by,
        direction,
        {
            "id": CardBankName.id,
            "bank": func.lower(CardBankName.bank_name),
            "card": CardBankName.card_last_4,
            "status": CardClosure.bank_key.is_not(None),
            "closed_at": CardClosure.closed_at,
        },
        CardBankName.id,
    )
    query = select(CardBankName)
    if sort_by in ("status", "closed_at"):
        query = query.outerjoin(
            CardClosure,
            and_(
                CardClosure.bank_key == CardBankName.bank_key,
                CardClosure.card_last_4 == CardBankName.card_last_4,
            ),
        )
    if sort_by == "closed_at":
        order = (CardClosure.closed_at.is_(None), *order)
    with Session(engine) as session:
        records, page, pages, total = _settings_page(
            session, CardBankName, query.order_by(*order), page, all_records
        )
        statuses = closed_card_statuses(session)
    items = []
    for record in records:
        card_status = statuses.get((record.bank_key, record.card_last_4))
        closed_at = card_status.closed_at if card_status else None
        items.append(
            {
                "id": record.id,
                "card_last_4": record.card_last_4,
                "bank_name": normalize_bank_name(record.bank_name),
                "bank_icon": bank_icon(record.bank_key),
                "status": card_status.status if card_status else "active",
                "closed_date": format_datetime_display(closed_at) if closed_at else None,
                "closed_at_sort": closed_at.isoformat() if closed_at else "",
            }
        )
    return {
        "items": items,
        "sort_by": sort_by,
        "direction": direction,
        "page": page,
        "pages": pages,
        "total": total,
    }


@router.get("/settings/statements")
def statement_settings(
    sort_by: str = "id",
    direction: str = "desc",
    page: int = 1,
    all_records: bool = False,
    *,
    _: PageLogin,
):
    order = _settings_sort_order(
        sort_by,
        direction,
        {
            "id": Statement.id,
            "bank": func.lower(Statement.bank_name),
            "card": Statement.card_last_4,
            "created_at": Statement.created_at,
        },
        Statement.id,
    )
    with Session(engine) as session:
        records, page, pages, total = _settings_page(
            session,
            Statement,
            select(
                Statement.id, Statement.bank_name, Statement.card_last_4, Statement.created_at
            ).order_by(*order),
            page,
            all_records,
        )
    return {
        "items": [
            {
                "id": record[0],
                "bank_name": normalize_bank_name(record[1]),
                "card_last_4": record[2] or "-",
                "created_at": format_datetime_display(record[3]),
                "created_at_sort": record[3].isoformat() if record[3] else "",
            }
            for record in records
        ],
        "sort_by": sort_by,
        "direction": direction,
        "page": page,
        "pages": pages,
        "total": total,
    }


@router.post("/settings/statements/delete")
async def delete_statement_settings(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = StatementDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Silinecek ekstreleri seçin.") from None
    return await run_in_threadpool(_delete_records, body, request)


def _delete_records(body, request):
    with file_lock("pdf-processing"), Session(engine) as session:
        if not delete_statements_locked(body.ids, request, session):
            raise HTTPException(404, detail="Bazı ekstreler bulunamadı. Hiçbir kayıt silinmedi.")
    return {
        "ok": True,
        "deleted": len(body.ids),
        "message": f"{len(body.ids)} ekstre başarıyla silindi.",
    }


@router.get("/settings/statistics")
def settings_statistics(_: PageLogin):
    with Session(engine) as session:
        statements = session.exec(select(Statement)).all()
        older = session.get(AppSetting, "last_expired_login")
        failed_login = session.exec(
            select(ActivityLog).where(login_failure()).order_by(ActivityLog.created_at.desc())
        ).first()
    totals_by_year = {}
    review_required = 0
    for statement in statements:
        if statement_needs_review(statement):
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
            else (
                {"attempted_at": older.value, "username": "-", "client_ip": "-"} if older else None
            )
        ),
    }


@router.post("/settings/account")
async def save_account_settings(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = AccountSettingsRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Telegram tercihleri geçersiz.") from None
    return await run_in_threadpool(_save_telegram_preferences, body, request)


def _save_telegram_preferences(body, request):
    preferences = body.model_dump(exclude_none=True)
    with (
        file_lock("notification-delivery"),
        file_lock("telegram-send"),
        file_lock("notification-outbox"),
        Session(engine) as session,
    ):
        chat = session.get(AppSetting, "telegram_chat_enabled")
        before = {
            "telegram_chat_enabled": chat is None
            or chat.value.strip().casefold() in {"1", "true", "yes", "on"},
            "telegram_notifications_enabled": telegram_notifications_enabled(session),
            "telegram_reminder_days": reminder_days(session),
        }
        for key, value in preferences.items():
            setting = session.get(AppSetting, key) or AppSetting(key=key, value="")
            setting.value = json.dumps(value)
            setting.updated_at = datetime.now(UTC)
            session.add(setting)
        if body.telegram_notifications_enabled is False:
            session.exec(
                delete(NotificationOutbox).where(
                    NotificationOutbox.status.in_(("pending", "collecting"))
                )
            )
        session.commit()
        preferences["telegram_notifications_enabled"] = telegram_notifications_enabled(session)
        preferences["telegram_reminder_days"] = reminder_days(session)
    if detail := setting_detail(before, preferences):
        write_activity_log("settings.account", detail, request)
    return {"ok": True, **preferences}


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
    for item in editable:
        defaults = EDITABLE_PARAMETER_DEFAULTS
        item["value"] = env_values.get(item["key"], defaults[item["key"]])
        item["default"] = defaults[item["key"]]
    if current_account.get().role == "admin":
        editable.append(
            {
                "key": "PDF_MAX_PAGES",
                "label": "PDF sayfa sınırı",
                "type": "number",
                "description": "Tüm hesaplarda yeni yüklemeler ve mail ekleri için geçerlidir.",
                "value": str(pdf_page_limit()),
                "default": str(SETTINGS.pdf_max_pages),
            }
        )
    readonly = [
        {"label": "Model", "value": SETTINGS.gemini_model},
        {
            "label": "Zaman dilimi",
            "value": SETTINGS.timezone_name,
            "default": DEFAULTS["APP_TIMEZONE"],
        },
        {
            "label": "Mail sunucusu",
            "value": f"{SETTINGS.imap_server}:{SETTINGS.imap_port}",
            "default": f"{DEFAULTS['IMAP_SERVER']}:{DEFAULTS['IMAP_PORT']}",
        },
    ]
    return {
        "editable": editable,
        "readonly": readonly if current_account.get().role == "admin" else [],
    }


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
            status_code=400, detail="Parametre değerlerinden biri geçersiz."
        ) from exc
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
            before = personal.copy()
            updated = {key.lower(): value for key, value in values.items()}
            personal.update(updated)
            if body.pdf_max_pages is not None:
                before["pdf_max_pages"] = pdf_page_limit()
                updated["pdf_max_pages"] = body.pdf_max_pages
            save_integration_settings(personal, pdf_limit=body.pdf_max_pages)
    except (ConfigurationError, OSError, TimeoutError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if detail := setting_detail(before, updated):
        write_activity_log("settings.parameters", detail, request)
    return {"ok": True, "message": "Parametreler kaydedildi.", **_parameter_settings_payload()}


@router.post("/settings/card-bank-names/delete")
async def delete_card_bank_names(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        body = CardBankDeleteRequest.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Silinecek kart eşlemesini seçin.") from None
    return await run_in_threadpool(_delete_mappings, body, request)


def _delete_mappings(body, request):
    cards = body.cards
    with Session(engine) as session:
        records = session.exec(select(CardBankName).where(CardBankName.id.in_(cards))).all()
        for record in records:
            session.delete(record)
        session.commit()
    if records:
        write_activity_log("card.mapping", f"{len(records)} eşleme", request)
    return {"ok": True, "deleted": len(records)}
