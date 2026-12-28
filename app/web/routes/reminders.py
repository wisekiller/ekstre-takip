from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, literal_column, update
from sqlmodel import select

from app.core.locking import file_lock
from app.integrations.telegram import telegram_is_configured, telegram_notifications_enabled
from app.notifications.personal import local_now, next_due
from app.persistence.database import Session
from app.persistence.models import NotificationOutbox, PaymentReminder
from app.web.dependencies import require_api_login, require_csrf

router = APIRouter(prefix="/reminders", dependencies=[Depends(require_api_login)])
protected = [Depends(require_csrf)]


class PaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    version: int | None = None
    title: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n\x00]+$")
    amount: int | None = Field(default=None, strict=True, gt=0, le=99999999999)
    due: date | None = None
    clock: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    repeat: Literal["once", "daily", "weekly", "monthly", "yearly"]
    days: list[Literal[7, 3, 1, 0]] | None = Field(default=None, min_length=1, max_length=4)
    telegram: bool = True


class Action(BaseModel):
    action: Literal["paid", "snooze", "pause", "resume", "delete"]
    version: int
    until: date | None = None


def _current(db, key, version):
    item = db.get(PaymentReminder, key)
    if not item or item.version != version:
        raise HTTPException(409, "Hatırlatma değişti. Listeyi yenileyin.")
    db.exec(
        delete(NotificationOutbox).where(
            NotificationOutbox.notification_key.startswith(f"payment:{item.id}:"),
            NotificationOutbox.status == "pending",
        )
    )
    item.version += 1
    item.unread = False
    return item


@router.get("")
def listing():
    with Session() as db:
        rows = db.exec(select(PaymentReminder).order_by(literal_column("rowid").desc())).all()
        return {
            "items": [
                dict(item.model_dump(), days=[int(n) for n in item.days.split(",") if n])
                for item in rows
            ],
            "telegram": telegram_is_configured() and telegram_notifications_enabled(db),
            "now": local_now().isoformat(timespec="seconds"),
        }


@router.post("/read", dependencies=protected)
def read(notices: dict[str, date]):
    with file_lock("personal-reminders"), Session() as db:
        for key, day in notices.items():
            db.exec(
                update(PaymentReminder)
                .where(PaymentReminder.id == key, PaymentReminder.notified == day)
                .values(unread=False)
            )
        db.commit()
    return {"ok": True}


@router.post("", dependencies=protected)
def save(data: PaymentInput):
    now = local_now()
    today = now.date()
    with file_lock("personal-reminders"), Session() as db:
        item = _current(db, data.id, data.version) if data.id else PaymentReminder()
        if data.repeat == "daily":
            if data.days:
                raise HTTPException(400, "Günlük hatırlatmalarda gün aralığı seçilemez.")
            tomorrow = data.clock < now.strftime("%H:%M") or item.notified == today
            data.due = today + timedelta(days=int(tomorrow))
        if (
            not data.due
            or item.paid
            or data.due.year > 9998
            or (data.due < today and data.due != item.due)
        ):
            raise HTTPException(400, "Geçerli bir bildirim tarihi seçin.")
        due_changed = not data.id or item.due != data.due
        clock_changed = due_changed or item.clock != data.clock
        if (
            not data.days
            and clock_changed
            and data.due == today
            and data.clock < now.strftime("%H:%M")
        ):
            raise HTTPException(400, "Geçmiş bir saat seçtiniz.")
        if data.days and due_changed and data.due - timedelta(days=min(data.days)) < today:
            raise HTTPException(400, "Seçtiğiniz bildirim günleri geçmiş.")
        if due_changed or (clock_changed and not data.days):
            item.until = None
            item.notified = None
        if due_changed or item.repeat != data.repeat:
            item.anchor = data.due.day
        item.title = data.title
        item.amount = data.amount
        item.due = data.due
        item.repeat = data.repeat
        item.clock = data.clock
        item.days = ",".join(str(n) for n in sorted(set(data.days or []), reverse=True))
        item.telegram = data.telegram
        db.add(item)
        db.commit()
        return {"id": item.id}


@router.post("/{key}", dependencies=protected)
def apply(key: str, data: Action):
    with file_lock("personal-reminders"), Session() as db:
        item = _current(db, key, data.version)
        today = local_now().date()
        if data.action == "delete":
            db.delete(item)
        elif item.paid:
            raise HTTPException(409, "Bu ödeme zaten tamamlandı.")
        elif data.action == "paid":
            item.paid = True
            item.paused = False
            if item.repeat != "once":
                due = next_due(item.due, item.repeat, item.anchor)
                if due.year > 9998:
                    raise HTTPException(400, "Tekrar tarihi geçersiz.")
                db.add(
                    PaymentReminder(
                        title=item.title,
                        amount=item.amount,
                        due=due,
                        clock=item.clock,
                        repeat=item.repeat,
                        anchor=item.anchor,
                        days=item.days,
                        telegram=item.telegram,
                    )
                )
        elif data.action == "snooze":
            if not data.until or not today < data.until <= today + timedelta(days=365):
                raise HTTPException(400, "Ertelemek için önümüzdeki bir yıldan bir gün seçin.")
            item.until = data.until
            item.paused = False
        else:
            item.paused = data.action == "pause"
        db.commit()
    return {"ok": True}
