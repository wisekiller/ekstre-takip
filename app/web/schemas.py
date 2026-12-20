import re

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class AccountSettingsRequest(BaseModel):
    telegram_chat_enabled: bool
    telegram_notifications_enabled: bool | None = None


class ParameterSettingsRequest(BaseModel):
    mail_scan_time: str
    due_reminder_time: str
    delayed_mail_notification_time: str
    pdf_max_pages: int | None = Field(default=None, ge=1)

    @field_validator("mail_scan_time", "due_reminder_time", "delayed_mail_notification_time")
    @classmethod
    def validate_clock(cls, value):
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Saat HH:MM biçiminde olmalı.")
        return value


class CardBankChange(BaseModel):
    id: int = Field(gt=0)
    bank_name: str = Field(min_length=1, max_length=100)

    @field_validator("bank_name")
    @classmethod
    def clean_bank_name(cls, value):
        return value.strip()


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


class StatementBankUpdateRequest(BaseModel):
    changes: list[CardBankChange] = Field(min_length=1, max_length=50)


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
