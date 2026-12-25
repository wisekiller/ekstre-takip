import logging
import re
import unicodedata
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import delete, func, or_
from sqlmodel import select

from app.core.account_scope import current_account
from app.core.config import SETTINGS, TURKEY_TIMEZONE
from app.core.log_store import cutoff
from app.persistence.activity_events import CATEGORIES, EVENTS, LEGACY, summary
from app.persistence.database import Session
from app.persistence.database import engine as application_engine
from app.persistence.models import ActivityLog, AppSetting
from app.statements.validation import format_datetime_display


def get_client_ip(request) -> str:
    forwarded = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def device_label(request):
    # Ham tarayıcı başlığını saklamadan tanınabilen platform ve tarayıcıyı göster.
    agent = request.headers.get("user-agent", "").lower()[:1024]
    platforms = (
        ("ipad", "iPad"),
        ("iphone", "iPhone"),
        ("android", "Android"),
        ("windows", "Windows"),
        ("macintosh", "macOS"),
        ("linux", "Linux"),
    )
    browsers = (
        ("edg", "Edge"),
        ("opr/", "Opera"),
        ("samsungbrowser/", "Samsung Internet"),
        ("firefox/", "Firefox"),
        ("fxios/", "Firefox"),
        ("crios/", "Chrome"),
        ("chrome/", "Chrome"),
        ("safari/", "Safari"),
    )
    parts = [
        next((label for key, label in group if key in agent), "") for group in (platforms, browsers)
    ]
    return " · ".join(filter(None, parts)) or "Bilinmiyor"


def log_entry(code, details="", *, username=None, request=None):
    return ActivityLog(
        event_code=code,
        device=device_label(request) if request and code in {"login.ok", "login.failed"} else None,
        action=EVENTS[code][1],
        details=summary(details),
        username=(username or "Sistem")[:100],
        client_ip=get_client_ip(request) if request else None,
    )


def log_application_activity(code, details="", request=None, username=None):
    actor = current_account.get()
    try:
        user = username or (actor.username if actor else SETTINGS.app_user)
        with Session(application_engine) as session:
            session.add(log_entry(code, details, username=user, request=request))
            session.commit()
        return True
    except Exception:
        logging.getLogger(__name__).exception("Aktivite kaydı yazılamadı: %s", code)
        return False


def login_failure():
    return or_(
        ActivityLog.event_code == "login.failed",
        ActivityLog.event_code.is_(None) & (ActivityLog.action == "Başarısız giriş"),
    )


def _category_filter(category):
    codes = [code for code, (group, _) in EVENTS.items() if group == category]
    legacy = or_(*(ActivityLog.action.startswith(prefix) for prefix in LEGACY[category]))
    if category == "statement":
        legacy = legacy & ~ActivityLog.action.startswith("Ekstre takibi")
    return or_(ActivityLog.event_code.in_(codes), ActivityLog.event_code.is_(None) & legacy)


def _day_start(day):
    return datetime.combine(day, time.min, TURKEY_TIMEZONE).astimezone(UTC)


def search_text(value):
    text = unicodedata.normalize("NFD", value.lower().replace("ı", "i"))
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def search_terms(value):
    return re.findall(r"[^\W_]+", search_text(value))


def _search_activity(query, search):
    terms = search_terms(search)
    if not terms:
        return query.where(False)
    fields = (ActivityLog.action, ActivityLog.details, ActivityLog.username, ActivityLog.client_ip)
    text = func.coalesce(fields[0], "")
    for field in fields[1:]:
        text = text + " " + func.coalesce(field, "")
    for char in "ÇĞİÖŞÜıçğöşü":
        text = func.replace(text, char, search_text(char))
    return query.where(*(func.instr(func.lower(text), term) > 0 for term in terms))


def activity_log_page(
    engine, offset: int, category: str, limit: int = 10, *, search="", start=None, end=None
):
    if category not in CATEGORIES:
        raise ValueError("Geçersiz log kategorisi.")
    with Session(engine) as session:
        records_query = select(ActivityLog)
        if category != "all":
            records_query = records_query.where(_category_filter(category))
        if start:
            records_query = records_query.where(ActivityLog.created_at >= _day_start(start))
        if end:
            records_query = records_query.where(
                ActivityLog.created_at < _day_start(end + timedelta(days=1))
            )
        if search:
            records_query = _search_activity(records_query, search)
        total = session.exec(select(func.count()).select_from(records_query.subquery())).one()
        records = session.exec(
            records_query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .offset(offset)
            .limit(limit + 1)
        ).all()
    return {
        "total": total,
        "logs": [
            {
                "action": record.action,
                "details": record.details,
                "username": record.username or "-",
                "client_ip": record.client_ip or "-",
                "created_at": format_datetime_display(record.created_at),
                "time": record.created_at.replace(tzinfo=UTC)
                .astimezone(TURKEY_TIMEZONE)
                .strftime("%H:%M:%S"),
            }
            for record in records[:limit]
        ],
        "has_more": len(records) > limit,
    }


def purge_activity(now):
    boundary = _day_start(cutoff(now.date()))
    expired = ActivityLog.created_at < boundary
    removed = 0
    with Session(application_engine) as db:
        last = db.exec(
            select(ActivityLog.created_at)
            .where(expired, login_failure())
            .order_by(ActivityLog.created_at.desc())
        ).first()
        if last:
            db.merge(AppSetting(key="last_expired_login", value=format_datetime_display(last)))
        while True:
            ids = db.exec(select(ActivityLog.id).where(expired).limit(500)).all()
            if not ids:
                break
            db.exec(delete(ActivityLog).where(ActivityLog.id.in_(ids)))
            db.commit()
            removed += len(ids)
    return removed
