from app.core.account_scope import current_account
import logging

from sqlalchemy import or_
from sqlmodel import func, select
from app.persistence.database import Session

from app.core.config import SETTINGS
from app.persistence.database import engine as application_engine
from app.persistence.models import ActivityLog
from app.statements.validation import format_datetime_display


def get_client_ip(request) -> str:
    forwarded = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def write_activity_log(
    engine,
    action: str,
    details: str,
    *,
    default_username: str | None,
    request=None,
    username: str | None = None,
) -> bool:
    try:
        with Session(engine) as session:
            session.add(ActivityLog(
                action=action,
                details=details,
                username=(username or default_username or "-")[:100],
                client_ip=get_client_ip(request) if request else None,
            ))
            session.commit()
        return True
    except Exception:
        logging.getLogger(__name__).exception("Aktivite kaydı yazılamadı: %s", action)
        return False


def log_application_activity(action: str, details: str, request=None, username: str | None = None) -> None:
    actor = current_account.get()
    write_activity_log(
        application_engine, action, details, default_username=actor.username if actor else SETTINGS.app_user,
        request=request, username=username,
    )


def activity_log_page(engine, offset: int, category: str, limit: int = 10):
    category_prefixes = {
        "all": (),
        "login": ("Giriş", "Başarısız giriş", "Çıkış", "Şifre"),
        "telegram": ("Telegram",),
        "mail": ("Mail",),
        "statement": ("Ekstre", "PDF", "Ödeme"),
        "system": ("Bildirim",),
    }
    if category not in category_prefixes:
        raise ValueError("Geçersiz log kategorisi.")
    filters = [ActivityLog.action.startswith(prefix) for prefix in category_prefixes[category]]
    with Session(engine) as session:
        records_query = select(ActivityLog)
        count_query = select(func.count()).select_from(ActivityLog)
        if filters:
            condition = or_(*filters)
            records_query = records_query.where(condition)
            count_query = count_query.where(condition)
        records = session.exec(
            records_query.order_by(ActivityLog.created_at.desc()).offset(offset).limit(limit)
        ).all()
        total = session.exec(count_query).one()
    return {
        "logs": [
            {
                "action": record.action,
                "details": record.details,
                "username": record.username or "-",
                "client_ip": record.client_ip or "-",
                "created_at": format_datetime_display(record.created_at),
            }
            for record in records
        ],
        "has_more": offset + len(records) < total,
    }
