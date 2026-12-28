import json
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import delete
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
from app.integrations.telegram import telegram_chat_enabled, telegram_notifications_enabled
from app.notifications.messages import reminder_days
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.activity_events import setting_detail, summary
from app.persistence.card_migration import resolve_pending_owner
from app.persistence.card_owners import active_card_owners, set_owner, verified_cards
from app.persistence.database import Session, engine
from app.persistence.models import (
    AppSetting,
    CardBankName,
    CardClosure,
    NotificationOutbox,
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
    statement_needs_review,
)
from app.web.dashboard_data import year_statistics
from app.web.dependencies import ApiLogin, CsrfCheck, PageLogin, feature_state, require_telegram
from app.web.schemas import (
    AccountSettingsRequest,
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
def card_bank_names(
    sort_by: str = "id",
    direction: str = "desc",
    page: int = 1,
    all_records: bool = False,
    *,
    _: PageLogin,
):
    fields = {
        "id": "id",
        "bank": "bank_name",
        "card": "card_last_4",
        "owner": "owner",
        "status": "status",
        "closed_at": "closed_at_sort",
    }
    if sort_by not in fields or direction not in {"asc", "desc"} or page < 1:
        raise HTTPException(400, "Geçersiz sıralama veya sayfa.")
    with Session(engine) as session:
        items = sorted(_card_rows(session), key=lambda row: row["id"] or 0, reverse=True)
    field = fields[sort_by]
    if sort_by == "id":
        if direction == "asc":
            items.reverse()
    else:
        items.sort(key=lambda row: row[field].casefold(), reverse=direction == "desc")
        if sort_by == "closed_at":
            items.sort(key=lambda row: not row[field])
    total = len(items)
    pages = max(1, (total + 9) // 10)
    page = min(page, pages)
    if not all_records:
        items = items[(page - 1) * 10 : page * 10]
    return {
        "items": items,
        "default_owner": current_account.get().username,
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
                Statement.id,
                Statement.bank_name,
                Statement.card_last_4,
                Statement.created_at,
                Statement.statement_date,
                Statement.total_debt_kurus,
                Statement.due_date,
                Statement.next_statement_date,
                Statement.extraction_warnings,
                Statement.manually_reviewed,
            ).order_by(*order),
            page,
            all_records,
        )
    return {
        "items": [
            {
                "id": record.id,
                "bank_name": bank,
                "bank_icon": bank_icon(slug) if slug else "",
                "card_last_4": record.card_last_4 or "-",
                "period": format_period(record.statement_date)
                if is_valid_iso_date(record.statement_date)
                else "Dönem bilinmiyor",
                "period_sort": record.statement_date[:7]
                if is_valid_iso_date(record.statement_date)
                else "",
                "year": record.statement_date[:4]
                if is_valid_iso_date(record.statement_date)
                else "",
                "amount": record.total_debt_kurus,
                "needs_review": statement_needs_review(record),
                "created_at": format_datetime_display(record.created_at),
                "created_at_sort": record.created_at.isoformat() if record.created_at else "",
            }
            for record in records
            for bank, slug in [bank_identity(record.bank_name)]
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
def settings_statistics(_: PageLogin, year: int | None = None):
    with Session(engine) as session:
        return year_statistics(session, year, datetime.now(SETTINGS.timezone).date())


@router.post("/settings/account")
async def save_account_settings(
    request: Request,
    _: PageLogin,
    csrf: CsrfCheck,
):
    require_telegram()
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
        before = {
            "telegram_chat_enabled": telegram_chat_enabled(session),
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
        features = feature_state(session)
    if detail := setting_detail(before, preferences):
        write_activity_log("settings.account", detail, request)
    return {"ok": True, "features": features, **preferences}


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
    readonly = [
        {"label": "Model", "value": SETTINGS.gemini_model},
        {
            "label": "Zaman dilimi",
            "value": SETTINGS.timezone_name,
        },
        {
            "label": "Mail sunucusu",
            "value": f"{SETTINGS.imap_server}:{SETTINGS.imap_port}",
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
        raise HTTPException(status_code=400, detail="Silinecek kart eşlemesini seçin.") from None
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
