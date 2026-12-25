import re

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from app.notifications.messages import REMINDER_DAYS


class AccountSettingsRequest(BaseModel):
    telegram_chat_enabled: bool
    telegram_notifications_enabled: bool | None = None
    telegram_reminder_days: list[StrictInt] | None = None

    @field_validator("telegram_reminder_days")
    @classmethod
    def validate_reminders(cls, days):
        if days is None:
            return None
        if any(day not in REMINDER_DAYS for day in days):
            raise ValueError("Hatırlatma günü geçersiz.")
        return [day for day in REMINDER_DAYS if day in days]


class ParameterSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mail_scan_time: str | None = None
    due_reminder_time: str | None = None
    delayed_mail_notification_time: str | None = None

    @field_validator("mail_scan_time", "due_reminder_time", "delayed_mail_notification_time")
    @classmethod
    def validate_clock(cls, value):
        if value is None or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Saat HH:MM biçiminde olmalı.")
        return value


class CardOwnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=6, max_length=256)
    previous: str | None = None
    owner: str = Field(max_length=100, pattern=r"^[^\r\n]*$")


class CardBankDeleteRequest(BaseModel):
    cards: list[int] = Field(min_length=1, max_length=50)


class StatementEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=120)

    bank_name: str
    card_last_4: str
    statement_date: str
    due_date: str
    next_statement_date: str
    total_debt: str
    manual_payment: str | None
    version: str
    confirmed: StrictBool = False


class StatementDeleteRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=50)

    @field_validator("ids")
    @classmethod
    def validate_ids(cls, values):
        if any(value <= 0 for value in values):
            raise ValueError("Geçersiz ekstre kimliği.")
        return list(dict.fromkeys(values))


class OutboxKeysRequest(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=50)

    @field_validator("keys")
    @classmethod
    def validate_keys(cls, values):
        if any(not value or len(value) > 300 for value in values):
            raise ValueError("Geçersiz bildirim anahtarı.")
        return list(dict.fromkeys(values))
