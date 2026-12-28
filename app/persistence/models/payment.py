from datetime import date
from uuid import uuid4

from sqlmodel import Field, SQLModel


class PaymentReminder(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    title: str
    amount: int | None = None  # kuruş
    due: date = Field(index=True)
    clock: str
    repeat: str
    anchor: int
    days: str  # Empty for a direct alert, otherwise offsets from a payment due date.
    telegram: bool
    version: int = 1
    paid: bool = False
    paused: bool = False
    until: date | None = None
    notified: date | None = None
    unread: bool = False
