from app.core.account_settings import account_clock
import secrets
from datetime import datetime

from app.persistence.database import Session

from app.core.config import TURKEY_TIMEZONE
from app.integrations.telegram import telegram_is_configured
from app.notifications.messages import build_delayed_mail_message, due_reminder_message
from app.notifications.outbox import enqueue_notification, enqueue_notification_in_session
from app.persistence.database import engine
from app.persistence.models import ScheduledRun, Statement




def send_tracked_notification(statement_id: int | None, notification_key: str, message: str, intended_at=None) -> bool:
    return enqueue_notification(statement_id, notification_key, message, intended_at=intended_at)


def notify_unreadable_statement(statement: Statement, detail: str):
    return send_tracked_notification(
        statement.id, f"statement:{statement.notification_id}:unreadable",
        f"⚠️ Ekstre okunamadı\n\n{detail}",
    )


def notify_mail_scan_error(scan_type: str, detail: str):
    return send_tracked_notification(
        None, f"mail-scan-error:{secrets.token_hex(16)}",
        f"🚨 Mail taraması başarısız oldu\n\nTarama türü: {scan_type}\nHata: {detail}",
    )


def run_due_date_notifications():
    if not telegram_is_configured():
        return
    local_now = datetime.now(TURKEY_TIMEZONE)
    today = local_now.date()
    reminder_time = account_clock("DUE_REMINDER_TIME")
    intended_at = datetime.combine(today, reminder_time, TURKEY_TIMEZONE)
    if local_now < intended_at:
        return
    with Session(engine) as session:
        message = due_reminder_message(session, today)
    if message:
        send_tracked_notification(
            None, f"due-reminders:{today.isoformat()}", message, intended_at=intended_at.timestamp()
        )


def run_delayed_mail_notifications(warnings: list[dict]):
    if not telegram_is_configured():
        return
    local_now = datetime.now(TURKEY_TIMEZONE)
    notification_time = account_clock("DELAYED_MAIL_NOTIFICATION_TIME")
    if (local_now.hour, local_now.minute) < (
        notification_time.hour, notification_time.minute
    ):
        return
    version = notification_time.strftime("%H%M-v1")
    run_key = f"delayed-mail-check:{version}:{local_now.date().isoformat()}"
    with Session(engine) as session:
        if session.get(ScheduledRun, run_key):
            return
        if warnings:
            enqueue_notification_in_session(
                session, None, f"delayed-mail-daily:{version}:{local_now.date().isoformat()}",
                build_delayed_mail_message(warnings),
                intended_at=local_now.replace(
                    hour=notification_time.hour,
                    minute=notification_time.minute,
                    second=0,
                    microsecond=0,
                ).timestamp(),
            )
        session.add(ScheduledRun(key=run_key))
        session.commit()
