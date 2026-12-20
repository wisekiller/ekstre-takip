from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow


class BackgroundJob(SQLModel, table=True):
    id: str = Field(primary_key=True)
    kind: str
    payload: str = "{}"
    status: str = Field(default="queued", index=True)
    result: Optional[str] = None
    error: Optional[str] = None
    cancel_requested: bool = False
    created: float = Field(index=True)
    next_attempt: float = Field(default=0, index=True)
    attempts: int = 0
    finished: Optional[float] = None


class ScheduledRun(SQLModel, table=True):
    key: str = Field(primary_key=True)
    completed_at: datetime = Field(default_factory=utcnow)


class ProcessedMail(SQLModel, table=True):
    mail_identity: str = Field(primary_key=True)
    file_hashes: Optional[str] = None
    completed_at: datetime = Field(default_factory=utcnow, index=True)
