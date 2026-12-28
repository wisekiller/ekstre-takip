from datetime import date
from uuid import uuid4

from sqlmodel import Field, SQLModel


class Reminder(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    title: str
    due: date = Field(index=True)
    clock: str
    repeat: str
    anchor: int
    stop: date | None = None  # Exclusive end of a series.
    version: int = 1
    telegram: bool = True
    paused: bool = False  # Preserve disabled legacy schedules until explicitly edited.


class ReminderOccurrence(SQLModel, table=True):
    reminder_id: str = Field(primary_key=True, foreign_key="reminder.id")
    day: date = Field(primary_key=True, index=True)
    status: str
    delivery_key: str | None = None
