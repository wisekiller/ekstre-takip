import hashlib
import logging
import time
from datetime import UTC, datetime

from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from app.core.config import TURKEY_TIMEZONE
from app.core.locking import file_lock
from app.core.retry import retry_delay
from app.core.system_log import elapsed_ms, event
from app.integrations.telegram import (
    TelegramDeliveryUncertain,
    send_telegram_message_detailed,
    telegram_access_current,
    telegram_is_configured,
    telegram_target,
)
from app.notifications.delayed import query_delayed_mail_warnings
from app.notifications.messages import build_delayed_mail_message, due_reminder_message
from app.persistence.activity import log_application_activity
from app.persistence.activity_events import notification_type, summary
from app.persistence.database import Session, engine
from app.persistence.models import (
    NotificationOutbox,
    Statement,
    TelegramMessage,
    TelegramNotification,
)

MAX_ATTEMPTS = 8
CLAIM_SECONDS = 120
LATE_TOLERANCE_SECONDS = 120


def telegram_result_datetime(value) -> datetime:
    return (
        datetime.fromtimestamp(value, UTC) if isinstance(value, (int, float)) else datetime.now(UTC)
    )


def build_outgoing_telegram_message(result: dict | None, text: str) -> TelegramMessage:
    result = result if isinstance(result, dict) else {}
    chat = result.get("chat") or {}
    return TelegramMessage(
        chat_id=str(chat.get("id", "")),
        telegram_message_id=result.get("message_id"),
        direction="outgoing",
        text=text,
        sent_at=telegram_result_datetime(result.get("date")),
    )


def record_outgoing_message(session, result, text):
    message = build_outgoing_telegram_message(result, text)
    session.exec(
        sqlite_insert(TelegramMessage)
        .values(**message.model_dump(exclude={"id"}))
        .on_conflict_do_nothing(index_elements=["chat_id", "direction", "telegram_message_id"])
    )


def store_outgoing_message(result: dict | None, text: str):
    try:
        with Session(engine) as session:
            record_outgoing_message(session, result, text)
            session.commit()
    except SQLAlchemyError:
        logging.getLogger(__name__).exception(
            "Gönderilen Telegram mesajı yerel geçmişe yazılamadı."
        )
        return


def cancel_pending_notifications(db):
    db.exec(
        delete(NotificationOutbox).where(NotificationOutbox.status.in_(("pending", "collecting")))
    )


def enqueue_notification_in_session(db, statement_id, key, message, intended_at=None):
    target = telegram_target()
    if not target or not telegram_access_current():
        return False
    if db.get(TelegramNotification, key):
        return True
    command = (
        sqlite_insert(NotificationOutbox)
        .values(
            notification_key=key,
            target=target,
            statement_id=statement_id,
            message=message,
            intended_at=float(intended_at if intended_at is not None else time.time()),
            next_attempt=0,
            attempts=0,
            status="pending",
            locked_until=0,
        )
        .on_conflict_do_nothing(index_elements=["notification_key"])
    )
    db.exec(command)
    return True


def enqueue_notification(statement_id, key, message, intended_at=None):
    with file_lock("notification-outbox"), Session(engine) as db:
        queued = enqueue_notification_in_session(
            db, statement_id, key, message, intended_at=intended_at
        )
        db.commit()
    return queued


def _claim_pending():
    now = time.time()
    with file_lock("notification-outbox"), Session(engine) as db:
        if not telegram_access_current():
            return None
        for item in db.exec(
            select(NotificationOutbox).where(
                NotificationOutbox.status == "processing",
                NotificationOutbox.locked_until <= now,
            )
        ).all():
            item.status = "uncertain"
            item.failed_at = now
            item.last_error = "Gönderim sırasında işlem kesildi. Telegram sohbetini kontrol edin."
            item.locked_until = 0
        item = db.exec(
            select(NotificationOutbox)
            .where(
                NotificationOutbox.status == "pending",
                NotificationOutbox.next_attempt <= now,
                NotificationOutbox.attempts < MAX_ATTEMPTS,
            )
            .order_by(NotificationOutbox.intended_at)
            .limit(1)
        ).first()
        key = None
        if item:
            key = item.notification_key
            item.status = "processing"
            item.locked_until = now + CLAIM_SECONDS
        db.commit()
        return key


def flush_outbox():
    if not telegram_is_configured():
        return
    for _ in range(20):
        with file_lock("notification-delivery", blocking=False) as acquired:
            if not acquired:
                break
            key = _claim_pending()
            if key is None:
                break
            _deliver(key)


def _pending_message(key):
    with Session(engine) as db:
        item = db.get(NotificationOutbox, key)
        if not item or item.status != "processing":
            return None
        statement = db.get(Statement, item.statement_id) if item.statement_id is not None else None
        if (
            # Eski sürümden kalan dönem kontrolleri yeniden denense bile gönderilmez.
            (key.startswith("statement:") and key.endswith(":cycle-check"))
            or (item.statement_id is not None and not statement)
            or (statement and ":due:" in item.notification_key and statement.is_paid)
            or db.get(TelegramNotification, key)
        ):
            db.delete(item)
            db.commit()
            return None
        if not item.target or item.target != telegram_target():
            item.status = "dead"
            item.failed_at = time.time()
            item.locked_until = 0
            item.last_error = (
                "Telegram hedefi değişti. Yeniden göndermeden önce bağlı hesabı kontrol edin."
            )
            db.commit()
            return None
        message = item.message
        if key.startswith("delayed-mail-daily:"):
            day = datetime.now(TURKEY_TIMEZONE).date().isoformat()
            if (
                key.rsplit(":", 1)[-1] != day
                or db.exec(
                    select(TelegramNotification.notification_key).where(
                        TelegramNotification.notification_key.like(f"delayed-mail-daily:%{day}")
                    )
                ).first()
            ):
                db.delete(item)
                db.commit()
                return None
            warnings = query_delayed_mail_warnings(db)
            if not warnings:
                db.delete(item)
                db.commit()
                return None
            message = build_delayed_mail_message(warnings)
        if key.startswith("due-reminders:"):
            today = datetime.now(TURKEY_TIMEZONE).date()
            current_key = f"due-reminders:{today.isoformat()}"
            message = due_reminder_message(db, today) if key == current_key else None
            if not message:
                db.delete(item)
                db.commit()
                return None
        if item.intended_at > 0 and time.time() - item.intended_at > LATE_TOLERANCE_SECONDS:
            planned = datetime.fromtimestamp(item.intended_at, TURKEY_TIMEZONE).strftime(
                "%d/%m/%Y %H:%M"
            )
            message += f"\n\nℹ️ Planlanan bildirim zamanı: {planned}"
        return message


def _retry_delay(diagnostic, attempts):
    status = diagnostic.get("http_status")
    if status == 429:
        return diagnostic.get("retry_after_seconds", retry_delay(1))
    if status and 400 <= status < 500 and status not in (408, 425):
        return None
    return retry_delay(attempts)


def _record_delivery(key, success, error, result, message, diagnostic):
    activity = None
    with file_lock("notification-outbox"), Session(engine) as db:
        item = db.get(NotificationOutbox, key)
        if not item:
            return None
        diagnostic.update(attempt=item.attempts + 1, maximum=MAX_ATTEMPTS)
        if success:
            if not db.get(TelegramNotification, key):
                db.add(TelegramNotification(notification_key=key, statement_id=item.statement_id))
                record_outgoing_message(db, result, message)
                activity = (
                    "tg.sent",
                    notification_type(key),
                )
            db.delete(item)
        else:
            item.attempts += 1
            item.last_error = (error or "Bilinmeyen Telegram hatası")[:500]
            item.locked_until = 0
            delay = _retry_delay(diagnostic, item.attempts)
            if delay is None or item.attempts >= MAX_ATTEMPTS:
                item.status = "dead"
                item.failed_at = time.time()
                activity = (
                    "tg.failed",
                    summary(
                        notification_type(key),
                        f"{item.attempts} deneme",
                        "Kalıcı Telegram hatası" if delay is None else "Deneme sınırına ulaşıldı",
                    ),
                )
            else:
                item.status = "pending"
                item.next_attempt = time.time() + delay
            db.add(item)
            retry = item.status == "pending"
            diagnostic.update(
                state="deferred" if retry else "error",
                retry_after_seconds=delay if retry else None,
            )
        db.commit()
    if success:
        event("sent", state="done", **diagnostic)
    else:
        event("delivery", logging.WARNING if retry else logging.ERROR, **diagnostic)
    return activity


def _deliver(key):
    message = _pending_message(key)
    if message is None:
        return

    started = time.monotonic()
    diagnostic = {
        "delivery_id": hashlib.sha256(key.encode()).hexdigest()[:16],
        "operation": "sendMessage",
    }
    try:
        success, error, result = send_telegram_message_detailed(
            message, track_delivery=True, delivery=diagnostic
        )
    except TelegramDeliveryUncertain as exc:
        with file_lock("notification-outbox"), Session(engine) as db:
            item = db.get(NotificationOutbox, key)
            if item:
                item.status = "uncertain"
                item.attempts += 1
                diagnostic["attempt"] = item.attempts
                item.last_error = str(exc)
                item.failed_at = time.time()
                item.locked_until = 0
                db.commit()
        diagnostic.pop("exc", None)
        event("uncertain", logging.ERROR, exc=exc, duration_ms=elapsed_ms(started), **diagnostic)
        return

    diagnostic["duration_ms"] = elapsed_ms(started)
    activity = _record_delivery(key, success, error, result, message, diagnostic)
    if activity:
        # Teslim tekilliğini _record_delivery içinde bildirim anahtarı belirler.
        log_application_activity(*activity, username="Sistem")
