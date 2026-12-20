from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow


class AppUser(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True)
    password_hash: str
    session_version: int = Field(default=0)
    role: str = Field(default="user")
    active: bool = Field(default=True)
    disabled_features: str = Field(default="[]")


class AppSetting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str
    updated_at: datetime = Field(default_factory=utcnow)


class AccountIntegration(SQLModel, table=True):
    user_id: int = Field(primary_key=True, foreign_key="appuser.id")
    encrypted_settings: str


class NotificationRead(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    read_at: datetime = Field(default_factory=utcnow)


class DelayedMailIgnore(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    created_at: datetime = Field(default_factory=utcnow)


class ActivityLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    action: str = Field(index=True)
    details: str
    username: Optional[str] = None
    client_ip: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow, index=True)


class LoginAttempt(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    client_ip: str = Field(index=True)
    attempted_at: datetime = Field(default_factory=utcnow, index=True)
    account_key: Optional[str] = Field(default=None, index=True)


class AuthSession(SQLModel, table=True):
    token_hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="appuser.id", index=True, ondelete="CASCADE")
    session_version: int
    last_activity: float
    expires_at: float = Field(index=True)
    remember: bool = False
