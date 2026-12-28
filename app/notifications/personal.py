"""Account-local payments independent of statement totals and card schedules."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta

from sqlmodel import select

from app.core.config import TURKEY_TIMEZONE
from app.core.locking import file_lock
from app.integrations.telegram import telegram_is_configured
from app.persistence.database import Session
from app.persistence.models import PaymentReminder
from app.statements.validation import format_money


def local_now():
    return datetime.now(TURKEY_TIMEZONE)


def next_due(due: date, repeat: str, anchor: int):
    if repeat == "daily":
        return due + timedelta(days=1)
    if repeat == "weekly":
        return due + timedelta(days=7)
    if repeat == "monthly":
        year, month = due.year + due.month // 12, due.month % 12 + 1
    else:
        year, month = due.year + 1, due.month
    return date(year, month, min(anchor, monthrange(year, month)[1]))


def planned_days(item):
    if not item.days:
        return [item.until or item.due]
    dates = [item.due - timedelta(days=int(n)) for n in item.days.split(",")]
    if item.until:
        dates = [item.until, *(day for day in dates if day > item.until)]
    return dates


def reminder_message(item):
    if not item.days:
        return f"🔔 Hatırlatma\n\n{item.title}\n{item.notified:%d/%m/%Y} · {item.clock}"
    amount = f"\n{format_money(item.amount / 100)}" if item.amount is not None else ""
    return f"⏰ Ödeme hatırlatması\n\n{item.title}{amount}\nSon ödeme tarihi: {item.due:%d/%m/%Y}"


def delivery_key(item):
    return f"payment:{item.id}:{item.version}:{item.notified}"


def payment_message(db, key):
    item = db.get(PaymentReminder, key.split(":")[1])
    if not item or item.paused or item.paid or not item.telegram or key != delivery_key(item):
        return None
    return reminder_message(item)


def advance_schedule(item, today):
    """Advance direct reminders without drifting from their original calendar day."""
    if item.days or item.repeat == "once":
        return
    while item.due <= today:
        item.due = next_due(item.due, item.repeat, item.anchor)
    item.until = None
    item.version += 1


def run_personal_reminders(now=None):
    from app.notifications.outbox import enqueue_notification_in_session

    now = now or local_now()
    today = now.date()
    with file_lock("personal-reminders"), Session() as db:
        items = db.exec(
            select(PaymentReminder).where(
                PaymentReminder.paid.is_(False),
                PaymentReminder.paused.is_(False),
                PaymentReminder.clock <= now.strftime("%H:%M"),
                (PaymentReminder.due.between(today, today + timedelta(days=7)))
                | (PaymentReminder.until == today)
                | (
                    (PaymentReminder.days == "")
                    & (PaymentReminder.repeat != "once")
                    & (PaymentReminder.due < today)
                ),
            )
        ).all()
        for item in items:
            if not item.days and (item.until or item.due) < today:
                advance_schedule(item, today - timedelta(days=1))
        ready = [item for item in items if item.notified != today and today in planned_days(item)]
        if not ready:
            if db.dirty:
                db.commit()
            return
        connected = any(item.telegram for item in ready) and telegram_is_configured()
        for item in ready:
            item.notified = today
            item.unread = False
            advance_schedule(item, today)
            if connected and item.telegram:
                planned = datetime.combine(today, time.fromisoformat(item.clock), TURKEY_TIMEZONE)
                enqueue_notification_in_session(
                    db,
                    None,
                    delivery_key(item),
                    reminder_message(item),
                    intended_at=planned.timestamp(),
                )
        db.commit()
