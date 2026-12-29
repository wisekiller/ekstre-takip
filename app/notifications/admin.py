from sqlmodel import func, select

from app.core.locking import file_lock
from app.integrations.telegram import (
    NOTIFICATIONS_DISABLED,
    telegram_is_configured,
    telegram_notifications_enabled,
    telegram_target,
)
from app.persistence.database import Session
from app.persistence.models import NotificationOutbox, TelegramNotification

REVIEW_STATUSES = ("dead", "uncertain")


def list_dead_notifications(engine, limit: int = 20, offset: int = 0):
    with Session(engine) as session:
        records = session.exec(
            select(NotificationOutbox)
            .where(NotificationOutbox.status.in_(REVIEW_STATUSES))
            .order_by(NotificationOutbox.failed_at.desc(), NotificationOutbox.intended_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [
            {
                "key": item.notification_key,
                "status": item.status,
                "message": item.message,
                "attempts": item.attempts,
                "intended_at": item.intended_at,
                "failed_at": item.failed_at,
                "last_error": item.last_error or "Bilinmeyen hata",
            }
            for item in records
        ]


def count_dead_notifications(engine) -> int:
    with Session(engine) as session:
        return session.exec(
            select(func.count())
            .select_from(NotificationOutbox)
            .where(NotificationOutbox.status.in_(REVIEW_STATUSES))
        ).one()


def retry_dead_notifications(engine, keys: list[str]) -> int:
    with file_lock("notification-outbox"), Session(engine) as session:
        if not telegram_notifications_enabled(session):
            raise ValueError(NOTIFICATIONS_DISABLED)
        if not telegram_is_configured():
            raise ValueError("Önce Telegram entegrasyonunu yapılandırın.")
        records = session.exec(
            select(NotificationOutbox).where(
                NotificationOutbox.notification_key.in_(keys),
                NotificationOutbox.status.in_(REVIEW_STATUSES),
            )
        ).all()
        for item in records:
            if item.target is None:
                item.target = telegram_target()
            item.status = "pending"
            item.attempts = 0
            item.next_attempt = 0
            item.locked_until = 0
            item.last_error = None
            item.failed_at = None
            session.add(item)
        session.commit()
        return len(records)


def delete_dead_notifications(engine, keys: list[str]) -> int:
    with file_lock("notification-outbox"), Session(engine) as session:
        records = session.exec(
            select(NotificationOutbox).where(
                NotificationOutbox.notification_key.in_(keys),
                NotificationOutbox.status.in_(REVIEW_STATUSES),
            )
        ).all()
        for item in records:
            session.delete(item)
        session.commit()
        return len(records)


def confirm_uncertain_notifications(engine, keys: list[str]) -> int:
    with file_lock("notification-outbox"), Session(engine) as session:
        records = session.exec(
            select(NotificationOutbox).where(
                NotificationOutbox.notification_key.in_(keys),
                NotificationOutbox.status == "uncertain",
            )
        ).all()
        for item in records:
            if not session.get(TelegramNotification, item.notification_key):
                session.add(
                    TelegramNotification(
                        notification_key=item.notification_key, statement_id=item.statement_id
                    )
                )
            session.delete(item)
        session.commit()
        return len(records)
