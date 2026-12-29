from calendar import monthrange
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select

from app.core.account_scope import feature_allowed
from app.core.locking import file_lock
from app.core.permissions import Feature
from app.integrations.telegram import telegram_is_configured, telegram_notifications_enabled
from app.notifications.personal_reminders import ONE_DAY, local_now, occurs, planned_time, schedules
from app.persistence.database import Session
from app.persistence.models import (
    NotificationOutbox,
    Reminder,
    ReminderOccurrence,
    Statement,
    TelegramNotification,
)
from app.statements.validation import statement_needs_review
from app.web.dependencies import require_api_login, require_csrf, require_telegram

router = APIRouter(prefix="/reminders", dependencies=[Depends(require_api_login)])
protected = [Depends(require_csrf), Depends(require_telegram)]


class ReminderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    version: int | None = None
    occurrence: date | None = None
    following: bool = False
    title: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n\x00]+$")
    due: date
    clock: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    repeat: Literal["once", "daily", "weekly", "monthly", "yearly"]


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occurrence: date
    version: int
    following: bool = False


def _deadlines(db, first, last):
    fields = (
        Statement.bank_name,
        Statement.card_last_4,
        Statement.statement_date,
        Statement.due_date,
        Statement.next_statement_date,
        Statement.total_debt_kurus,
        Statement.extraction_warnings,
        Statement.manually_reviewed,
    )
    rows = db.exec(
        select(*fields)
        .where(Statement.due_date.between(first.isoformat(), last.isoformat()))
        .order_by(Statement.due_date, Statement.bank_name, Statement.id)
    )
    return [
        {"due": row.due_date, "bank": row.bank_name, "card": row.card_last_4}
        for row in rows
        if not statement_needs_review(row)
    ]


def _history(db, first, last):
    rows = db.exec(
        select(ReminderOccurrence, NotificationOutbox.status, TelegramNotification.notification_key)
        .outerjoin(
            NotificationOutbox,
            NotificationOutbox.notification_key == ReminderOccurrence.delivery_key,
        )
        .outerjoin(
            TelegramNotification,
            TelegramNotification.notification_key == ReminderOccurrence.delivery_key,
        )
        .where(ReminderOccurrence.day.between(first, last))
    )
    result = {}
    for entry, pending, sent in rows:
        fallback = "cancelled" if entry.status == "queued" else entry.status
        result[entry.reminder_id, entry.day] = (
            "removed" if entry.status == "removed" else "sent" if sent else pending or fallback
        )
    return result


def _status(item, day, delivery, now):
    if delivery:
        return delivery
    if item.paused:
        return "paused"
    return "expired" if planned_time(day, item.clock) < now - ONE_DAY else "scheduled"


@router.get("")
def listing(month: str | None = None):
    now = local_now()
    try:
        first = date.fromisoformat(month + "-01") if month else now.date().replace(day=1)
        if not 1000 <= first.year <= 9998 or (month and month != first.isoformat()[:7]):
            raise ValueError
    except ValueError as exc:
        raise HTTPException(400, "Geçerli bir ay seçin.") from exc
    dates = [first + timedelta(days=n) for n in range(monthrange(first.year, first.month)[1])]
    last = dates[-1]
    with Session() as db:
        history = _history(db, first, last)
        items = []
        for item in db.exec(schedules(first, last)):
            for day in dates:
                status = history.get((item.id, day))
                if status == "removed" or not occurs(item, day):
                    continue
                items.append(
                    {
                        "id": item.id,
                        "version": item.version,
                        "title": item.title,
                        "repeat": item.repeat,
                        "clock": item.clock,
                        "due": day,
                        "status": _status(item, day, status, now),
                    }
                )
        return {
            "items": items,
            "statements": _deadlines(db, first, last),
            "can_telegram": feature_allowed(Feature.TELEGRAM),
            "telegram": telegram_is_configured() and telegram_notifications_enabled(db),
            "now": now.isoformat(timespec="seconds"),
        }


def _current(db, key, change):
    item = db.get(Reminder, key)
    day = change.occurrence
    if not item or not day or item.version != change.version or not occurs(item, day):
        raise HTTPException(409, "Hatırlatma değişti. Takvimi yenileyin.")
    entry = db.get(ReminderOccurrence, (key, day))
    if entry and entry.status == "removed":
        raise HTTPException(409, "Bu hatırlatma kaldırıldı.")
    return item, entry


def _exclude(db, item, change, entry):
    item.version += 1
    if change.following or item.repeat == "once":
        item.stop = change.occurrence
    elif entry:
        entry.status = "removed"
    else:
        db.add(ReminderOccurrence(reminder_id=item.id, day=change.occurrence, status="removed"))


def _copy_exceptions(db, previous_id, item):
    # Keep exceptions so a series edit cannot restore deleted or replaced dates.
    exceptions = select(ReminderOccurrence.day).where(
        ReminderOccurrence.reminder_id == previous_id,
        ReminderOccurrence.status == "removed",
        ReminderOccurrence.day >= item.due,
    )
    for day in db.exec(exceptions).all():
        if occurs(item, day):
            db.add(ReminderOccurrence(reminder_id=item.id, day=day, status="removed"))


@router.post("", dependencies=protected)
def save(data: ReminderInput):
    with file_lock("personal-reminders"), Session() as db:
        now = local_now()
        today = now.date()
        current = (today, now.strftime("%H:%M"))
        repeat = data.repeat
        anchor = data.due.day
        stop = None
        if data.id:
            previous, entry = _current(db, data.id, data)
            if entry or (data.occurrence, previous.clock) < current:
                raise HTTPException(409, "Zamanı geçmiş hatırlatma düzenlenemez.")
            if previous.repeat != "once":
                if not data.following:
                    repeat = "once"
                else:
                    stop = previous.stop
                    if data.due == data.occurrence and repeat == previous.repeat:
                        anchor = previous.anchor
                    if data.due < data.occurrence or (stop and data.due >= stop):
                        raise HTTPException(400, "Yeni başlangıç bu tekrar aralığında olmalı.")
            _exclude(db, previous, data, entry)
        if not today <= data.due <= date(9998, 12, 31):
            raise HTTPException(400, "Geçerli bir bildirim tarihi seçin.")
        if (data.due, data.clock) < current:
            raise HTTPException(400, "Geçmiş bir saat seçtiniz.")
        item = Reminder(
            title=data.title,
            due=data.due,
            repeat=repeat,
            clock=data.clock,
            anchor=anchor,
            stop=stop,
        )
        db.add(item)
        if data.id and data.following and repeat != "once":
            _copy_exceptions(db, data.id, item)
        db.commit()
        return {"id": item.id}


@router.post("/{key}", dependencies=protected)
def remove(key: str, data: Removal):
    with (
        file_lock("personal-reminders"),
        file_lock("notification-delivery"),
        file_lock("notification-outbox"),
        Session() as db,
    ):
        item, entry = _current(db, key, data)
        now = local_now()
        if data.following and (
            entry or (data.occurrence, item.clock) < (now.date(), now.strftime("%H:%M"))
        ):
            raise HTTPException(409, "Geçmiş bir tarihten sonraki tekrarlar silinemez.")
        if entry and entry.delivery_key:
            pending = db.get(NotificationOutbox, entry.delivery_key)
            if pending:
                db.delete(pending)
        _exclude(db, item, data, entry)
        db.commit()
    return {"ok": True}
