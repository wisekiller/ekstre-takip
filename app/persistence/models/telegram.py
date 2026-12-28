from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow


class NotificationOutbox(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    statement_id: int | None = Field(
        default=None, foreign_key="statement.id", index=True, ondelete="CASCADE"
    )
    message: str
    target: str | None = None
    intended_at: float = Field(default=0, index=True)
    next_attempt: float = Field(default=0, index=True)
    attempts: int = 0
    status: str = Field(default="pending", index=True)
    locked_until: float = Field(default=0, index=True)
    last_error: str | None = None
    failed_at: float | None = Field(default=None, index=True)


class TelegramNotification(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    statement_id: int | None = Field(
        default=None, foreign_key="statement.id", index=True, ondelete="CASCADE"
    )
    sent_at: datetime = Field(default_factory=utcnow, index=True)


class TelegramMessage(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint(
            "chat_id",
            "direction",
            "telegram_message_id",
            name="ux_telegrammessage_chat_direction_message",
        ),
    )
    id: int | None = Field(default=None, primary_key=True)
    chat_id: str = ""
    telegram_message_id: int | None = Field(default=None, index=True)
    direction: str = Field(index=True)
    text: str
    sent_at: datetime = Field(default_factory=utcnow, index=True)
