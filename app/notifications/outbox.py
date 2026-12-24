import logging
import time
from datetime import datetime

from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import select

from app.core.config import SETTINGS, TURKEY_TIMEZONE
from app.core.locking import file_lock
from app.integrations.telegram import (
    TelegramDeliveryUncertain,
    send_telegram_message_detailed,
    telegram_is_configured,
    telegram_notifications_enabled,
)
from app.notifications.delayed import query_delayed_mail_warnings
from app.notifications.history import build_outgoing_telegram_message
from app.notifications.messages import build_delayed_mail_message, due_reminder_message
from app.persistence.activity import write_activity_log
from app.persistence.database import Session, engine
from app.persistence.models import ActivityLog, NotificationOutbox, Statement, TelegramNotification

MAX_ATTEMPTS = 8
CLAIM_SECONDS = 120
RETRY_SECONDS = 3600
LATE_TOLERANCE_SECONDS = 120


def enqueue_notification_in_session(db, statement_id, key, message, intended_at=None):
    if not telegram_notifications_enabled(db):
        return False
    if db.get(TelegramNotification, key):
        return True
    command = (
        sqlite_insert(NotificationOutbox)
        .values(
            notification_key=key,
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
    if not telegram_is_configured():
        return False
    with file_lock("notification-outbox"), Session(engine) as db:
        queued = enqueue_notification_in_session(
            db, statement_id, key, message, intended_at=intended_at
        )
        db.commit()
    return queued


def _claim_pending():
    now = time.time()
    with file_lock("notification-outbox"), Session(engine) as db:
        if not telegram_notifications_enabled(db):
            return None
        db.exec(
            delete(NotificationOutbox).where(
                NotificationOutbox.status == "pending",
                NotificationOutbox.notification_key.like("statement:%:cycle-check"),
            )
        )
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
            (item.statement_id is not None and not statement)
            or (statement and ":due:" in item.notification_key and statement.is_paid)
            or db.get(TelegramNotification, key)
        ):
            db.delete(item)
            db.commit()
            return None
        message = item.message
        if key.startswith("delayed-mail-daily:"):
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


def _record_delivery(key, success, error, result, message):
    activity = None
    with file_lock("notification-outbox"), Session(engine) as db:
        item = db.get(NotificationOutbox, key)
        if not item:
            return None
        if success:
            if not db.get(TelegramNotification, key):
                db.add(TelegramNotification(notification_key=key, statement_id=item.statement_id))
                db.add(build_outgoing_telegram_message(result, message))
                activity = (
                    "Telegram bildirimi gönderildi",
                    "Bekleyen Telegram bildirimi başarıyla gönderildi.",
                )
            db.delete(item)
        else:
            item.attempts += 1
            item.last_error = (error or "Bilinmeyen Telegram hatası")[:500]
            item.locked_until = 0
            if item.attempts >= MAX_ATTEMPTS:
                item.status = "dead"
                item.failed_at = time.time()
                activity = (
                    "Telegram bildirimi kalıcı olarak başarısız",
                    f"Bildirim {key} {item.attempts} denemede gönderilemedi: {item.last_error}",
                )
            else:
                item.status = "pending"
                item.next_attempt = time.time() + RETRY_SECONDS
            db.add(item)
            logging.getLogger(__name__).warning("Telegram delivery deferred: %s", error)
        db.commit()
    return activity


def _deliver(key):
    message = _pending_message(key)
    if message is None:
        return

    try:
        success, error, result = send_telegram_message_detailed(message, track_delivery=True)
    except TelegramDeliveryUncertain as exc:
        with file_lock("notification-outbox"), Session(engine) as db:
            item = db.get(NotificationOutbox, key)
            if item:
                item.status = "uncertain"
                item.message = message
                item.attempts += 1
                item.last_error = str(exc)
                item.failed_at = time.time()
                item.locked_until = 0
                db.commit()
        return

    activity = _record_delivery(key, success, error, result, message)
    if activity:
        with Session(engine) as db:
            already_logged = db.exec(
                select(ActivityLog.id).where(
                    ActivityLog.action == activity[0],
                    ActivityLog.details == activity[1],
                )
            ).first()
        if not already_logged:
            write_activity_log(
                engine,
                activity[0],
                activity[1],
                default_username=SETTINGS.app_user,
            )
