import json
import secrets
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlmodel import select

from app.core import log_store
from app.core.account_scope import current_account, feature_allowed
from app.core.account_settings import gemini_service_key, integration_settings, pdf_page_limit
from app.core.config import APP_USER, PROJECT_ROOT, SETTINGS, UPLOADS_DIR
from app.core.permissions import Feature
from app.core.system_log import LEVELS, MODULES
from app.integrations.telegram import telegram_notifications_enabled
from app.notifications.delayed import get_delayed_mail_warnings, query_delayed_mail_warnings
from app.notifications.history import (
    notification_page,
    scan_history_items,
    unread_notification_total,
)
from app.notifications.messages import REMINDER_DAYS, reminder_days
from app.persistence.activity import activity_log_page
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.activity_events import CATEGORIES
from app.persistence.database import Session, dashboard_revision, engine
from app.persistence.disk_usage import disk_usage_summary
from app.persistence.log_maintenance import last_run
from app.persistence.models import (
    AppSetting,
    DashboardNotification,
    MonthPanel,
    NotificationRead,
    ScanHistory,
)
from app.statements.card_status import closed_card_statuses
from app.statements.validation import format_datetime_display
from app.web.dashboard_data import (
    card_year_history,
    dashboard_statements,
    group_statements_by_month,
)
from app.web.dependencies import CsrfCheck, DbSession, PageLogin, require_admin, require_api_login
from app.web.templates import templates

router = APIRouter()


@router.get("/statements/{statement_id}/year-history", dependencies=[Depends(require_api_login)])
def year_history(
    statement_id: int, session: DbSession, start: str | None = None, end: str | None = None
):
    last, count = None, 12
    if start is not None or end is not None:
        try:
            first, last = (date.fromisoformat(f"{key}-01") for key in (start, end))
            count = (last.year - first.year) * 12 + last.month - first.month + 1
            if (
                not 1 <= count <= 24
                or first.isoformat()[:7] != start
                or last.isoformat()[:7] != end
            ):
                raise ValueError
        except ValueError:
            raise HTTPException(
                status_code=400, detail="1 ile 24 ay arasında geçerli bir dönem seçin."
            ) from None
    result = card_year_history(
        session, statement_id, datetime.now(SETTINGS.timezone).date(), last, count
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Doğrulanmış kart ekstresi bulunamadı.")
    return result


@router.get("/")
def dashboard(
    request: Request,
    year: str | None = None,
    password_error: int = 0,
    *,
    session: DbSession,
    _: PageLogin,
):
    statements = dashboard_statements(session)
    month_panels = session.exec(select(MonthPanel)).all()
    card_statuses = closed_card_statuses(session, statements)
    visible_delayed_mail_warnings = get_delayed_mail_warnings(
        statements, card_statuses=card_statuses
    )
    revision = dashboard_revision(session)
    grouped, available_years, active_year = group_statements_by_month(
        statements,
        month_panels=month_panels,
        selected_year=year,
        session=session,
        extra_month_keys={warning["target_month_key"] for warning in visible_delayed_mail_warnings},
        card_statuses=card_statuses,
    )
    read_warning_keys = {
        record.notification_key
        for record in session.exec(select(NotificationRead)).all()
        if record.notification_key.startswith("delayed-mail:")
    }
    unread_delayed_mail_warnings = [
        warning
        for warning in visible_delayed_mail_warnings
        if warning["notification_key"] not in read_warning_keys
    ]
    last_mail_scan = session.exec(
        select(ScanHistory).order_by(ScanHistory.scanned_at.desc())
    ).first()
    current_user = current_account.get()
    is_admin = bool(current_user and current_user.role == "admin")
    mail = integration_settings() if not statements and feature_allowed(Feature.MAIL_PDF) else {}
    unread_count = unread_notification_total(session)
    telegram_chat_setting = session.get(AppSetting, "telegram_chat_enabled")
    telegram_chat_enabled = (
        telegram_chat_setting is None
        or telegram_chat_setting.value.strip().casefold() in {"1", "true", "yes", "on"}
    )
    notification_csrf_token = request.session.get("notification_csrf_token")
    if not notification_csrf_token:
        notification_csrf_token = secrets.token_urlsafe(32)
        request.session["notification_csrf_token"] = notification_csrf_token
    password_csrf_token = request.session.get("password_csrf_token")
    if not password_csrf_token:
        password_csrf_token = secrets.token_urlsafe(32)
        request.session["password_csrf_token"] = password_csrf_token
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "pdf_max_pages": pdf_page_limit(),
            "grouped_statements": grouped,
            "available_years": available_years,
            "current_year": datetime.now(SETTINGS.timezone).year,
            "selected_year": active_year,
            "last_mail_scan": last_mail_scan,
            "last_mail_scan_display": format_datetime_display(
                last_mail_scan.scanned_at if last_mail_scan else None
            ),
            "password_csrf_token": password_csrf_token,
            "password_error": password_error,
            "notification_csrf_token": notification_csrf_token,
            "current_username": current_user.username if current_user else APP_USER,
            "is_admin": is_admin,
            "log_activity_url": request.url_for("activities").path,
            "log_system_url": request.url_for("system_logs").path if is_admin else None,
            "activity_categories": list(CATEGORIES.items()),
            "log_levels": LEVELS if is_admin else (),
            "log_modules": sorted(MODULES) if is_admin else (),
            "needs_gemini_key": (is_admin or not statements) and not gemini_service_key(),
            "can_upload_pdf": feature_allowed(Feature.MANUAL_PDF),
            "can_scan_mail": feature_allowed(Feature.MAIL_PDF),
            "unread_notification_count": unread_count,
            "visible_delayed_mail_warnings": visible_delayed_mail_warnings,
            "unread_delayed_mail_warnings": unread_delayed_mail_warnings,
            "telegram_chat_enabled": telegram_chat_enabled,
            "reminder_options": REMINDER_DAYS,
            "telegram_reminder_days": reminder_days(session),
            "first_use": not statements,
            "mail_ready": bool(
                mail.get("email_user", "").strip() and mail.get("email_password", "").strip()
            ),
            "telegram_notifications_enabled": telegram_notifications_enabled(session),
            "dashboard_state": revision,
            "login_arrival": request.session.pop("login_arrival", False),
        },
    )


@router.get("/dashboard-state")
def dashboard_state(
    session: DbSession,
    _: PageLogin,
):
    return {"signature": dashboard_revision(session)}


@router.post("/delayed-mail-warnings/read")
def mark_delayed_mail_warnings_read(
    request: Request,
    warning_keys: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()],
    _: PageLogin,
):
    expected_token = request.session.get("notification_csrf_token")
    if not expected_token or not secrets.compare_digest(
        csrf_token.encode(), expected_token.encode()
    ):
        raise HTTPException(status_code=400, detail="Geçersiz istek.")
    try:
        keys = json.loads(warning_keys)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Geçersiz uyarı listesi.") from None
    if not isinstance(keys, list) or any(
        not isinstance(key, str) or len(key) > 300 or not key.startswith("delayed-mail:")
        for key in keys
    ):
        raise HTTPException(status_code=400, detail="Geçersiz uyarı listesi.")
    if len(keys) > 100:
        raise HTTPException(status_code=400, detail="Çok fazla uyarı anahtarı gönderildi.")

    with Session(engine) as session:
        valid_keys = {
            warning["notification_key"] for warning in query_delayed_mail_warnings(session)
        }
        if not set(keys).issubset(valid_keys):
            raise HTTPException(
                status_code=400, detail="Geçersiz veya güncel olmayan uyarı anahtarı."
            )
        existing = {
            record.notification_key for record in session.exec(select(NotificationRead)).all()
        }
        for key in set(keys) - existing:
            session.add(NotificationRead(notification_key=key))
        session.commit()
    return {"ok": True}


@router.get("/activity-logs")
def activity_logs(
    offset: int = 0,
    category: str = "all",
    *,
    _: PageLogin,
):
    if offset < 0 or offset > 10000:
        raise HTTPException(status_code=400, detail="Geçersiz log başlangıcı.")
    try:
        return activity_log_page(engine, offset, category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/disk-usage")
def disk_usage(_: Annotated[None, Depends(require_admin)]):
    summary = disk_usage_summary(engine, PROJECT_ROOT, UPLOADS_DIR)
    if summary is None:
        raise HTTPException(status_code=503, detail="Sunucu disk yolu okunamadı.")
    try:
        summary["logs"] = {**log_store.summary(), "last_run": format_datetime_display(last_run())}
    except OSError:
        summary["logs"] = None
    return summary


@router.get("/upload-settings")
def upload_settings(_: PageLogin):
    return {
        "max_upload_mb": SETTINGS.max_upload_mb,
        "pdf_max_pages": pdf_page_limit(),
        "pdf_timeout_seconds": SETTINGS.pdf_timeout_seconds,
    }


@router.get("/scan-history")
def scan_history_page(offset: int = 0, *, _: PageLogin):
    if offset < 0 or offset > 10000:
        raise HTTPException(status_code=400, detail="Geçersiz başlangıç değeri.")
    with Session(engine) as session:
        limit = 10
        records = session.exec(
            select(ScanHistory)
            .order_by(ScanHistory.scanned_at.desc(), ScanHistory.id.desc())
            .offset(offset)
            .limit(limit + 1)
        ).all()
        return {
            "items": scan_history_items(session, records[:limit]),
            "has_more": len(records) > limit,
        }


@router.get("/notifications")
def notifications_page(offset: int = 0, *, _: PageLogin):
    if offset < 0 or offset > 10000:
        raise HTTPException(status_code=400, detail="Geçersiz başlangıç değeri.")
    with Session(engine) as session:
        page, has_more = notification_page(session, offset=offset)
    return {"items": page, "has_more": has_more}


@router.get("/notifications/unread-count")
def notifications_unread_count(_: PageLogin):
    with Session(engine) as session:
        count = unread_notification_total(session)
    return {"count": count, "label": "9+" if count > 9 else str(count)}


@router.post("/notifications/read")
def mark_notifications_read(
    request: Request,
    notification_keys: Annotated[str, Form()],
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        keys = json.loads(notification_keys)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Geçersiz bildirim listesi.") from None
    if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
        raise HTTPException(status_code=400, detail="Geçersiz bildirim listesi.")
    if len(keys) > 100 or any(len(key) > 100 for key in keys):
        raise HTTPException(status_code=400, detail="Geçersiz bildirim listesi.")

    with Session(engine) as session:
        records = session.exec(
            select(DashboardNotification).where(
                DashboardNotification.notification_key.in_(set(keys))
            )
        ).all()
        if len(records) != len(set(keys)):
            raise HTTPException(status_code=400, detail="Bildirime ait olmayan anahtar gönderildi.")
        unread = sum(record.read_at is None for record in records)
        now = datetime.now(UTC)
        for record in records:
            record.read_at = now
            session.add(record)
        session.commit()
    if unread:
        write_activity_log("notice.read", f"{unread} bildirim", request)
    return {"ok": True}
