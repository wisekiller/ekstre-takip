from datetime import datetime
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow


class NotificationOutbox(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    statement_id: Optional[int] = Field(
        default=None, foreign_key="statement.id", index=True, ondelete="CASCADE"
    )
    message: str
    intended_at: float = Field(default=0, index=True)
    next_attempt: float = Field(default=0, index=True)
    attempts: int = 0
    status: str = Field(default="pending", index=True)
    locked_until: float = Field(default=0, index=True)
    last_error: Optional[str] = None
    failed_at: Optional[float] = Field(default=None, index=True)


class TelegramNotification(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    statement_id: Optional[int] = Field(
        default=None, foreign_key="statement.id", index=True, ondelete="CASCADE"
    )
    sent_at: datetime = Field(default_factory=utcnow, index=True)


class TelegramMessage(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint(
            "direction", "telegram_message_id", name="ux_telegrammessage_direction_message"
        ),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    telegram_message_id: Optional[int] = Field(default=None, index=True)
    direction: str = Field(index=True)
    text: str
    sent_at: datetime = Field(default_factory=utcnow, index=True)
