"""Calendar dates and dispatch share the same immutable reminder schedules."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta

from sqlmodel import select

from app.core.config import TURKEY_TIMEZONE
from app.core.locking import file_lock
from app.integrations.telegram import telegram_is_configured
from app.persistence.database import Session
from app.persistence.models import Reminder, ReminderOccurrence

ONE_DAY = timedelta(days=1)


def local_now():
    return datetime.now(TURKEY_TIMEZONE)


def planned_time(day, clock):
    return datetime.combine(day, time.fromisoformat(clock), TURKEY_TIMEZONE)


def occurs(item, day):
    if day < item.due or (item.stop and day >= item.stop):
        return False
    if day == item.due or item.repeat == "daily":
        return True
    if item.repeat == "weekly":
        return (day - item.due).days % 7 == 0
    if item.repeat == "once" or (item.repeat == "yearly" and day.month != item.due.month):
        return False
    return day.day == min(item.anchor, monthrange(day.year, day.month)[1])


def schedules(first: date, last: date):
    return select(Reminder).where(
        Reminder.due <= last,
        (Reminder.stop.is_(None)) | (Reminder.stop > first),
        (Reminder.repeat != "once") | (Reminder.due >= first),
    )


def run_personal_reminders(now=None):
    from app.notifications.outbox import enqueue_notification_in_session

    now = now or local_now()
    today = now.date()
    yesterday = today - ONE_DAY
    with file_lock("personal-reminders"), file_lock("notification-outbox"), Session() as db:
        eligible = schedules(yesterday, today).where(Reminder.paused.is_(False))
        processed = set(
            db.exec(
                select(ReminderOccurrence.reminder_id, ReminderOccurrence.day).where(
                    ReminderOccurrence.day.between(yesterday, today)
                )
            ).all()
        )
        connected = None
        for item in db.exec(eligible):
            for day in (yesterday, today):
                if (item.id, day) in processed or not occurs(item, day):
                    continue
                planned = planned_time(day, item.clock)
                if not now - ONE_DAY <= planned <= now:
                    continue
                if connected is None:
                    connected = telegram_is_configured()
                key = f"payment:{item.id}:{day}"
                # Keep the original message even if the user edits the next occurrence.
                message = f"🔔 Hatırlatma\n\n{item.title}\n{day:%d/%m/%Y} · {item.clock}"
                queued = (
                    connected
                    and item.telegram
                    and enqueue_notification_in_session(
                        db, None, key, message, intended_at=planned.timestamp()
                    )
                )
                db.add(
                    ReminderOccurrence(
                        reminder_id=item.id,
                        day=day,
                        status="queued" if queued else "skipped",
                        delivery_key=key if queued else None,
                    )
                )
        db.commit()
