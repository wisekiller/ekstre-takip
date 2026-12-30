import json
import uuid
from datetime import datetime
from hashlib import sha256

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow
from app.statements.money import as_tl, to_kurus


class Statement(SQLModel, table=True):
    def review_version(self):
        state = (
            self.notification_id, self.bank_name, self.card_last_4, self.statement_date,
            self.due_date, self.next_statement_date, self.total_debt_kurus,
            self.manual_payment_total_kurus, self.payment_transactions,
            self.extraction_warnings, self.manually_reviewed,
        )
        return sha256(json.dumps(state).encode()).hexdigest()

    id: int | None = Field(default=None, primary_key=True)
    bank_name: str
    card_last_4: str | None = Field(default=None, index=True)
    statement_date: str | None = None
    due_date: str | None = None
    next_statement_date: str | None = None
    total_debt_kurus: int | None = None

    def __init__(self, **data):
        if "total_debt" in data:
            data["total_debt_kurus"] = to_kurus(data.pop("total_debt"))
        super().__init__(**data)

    @property
    def total_debt(self):
        return as_tl(self.total_debt_kurus)

    @total_debt.setter
    def total_debt(self, amount):
        self.total_debt_kurus = to_kurus(amount)

    payment_transactions: str | None = None
    manual_payment_total_kurus: int | None = None
    is_paid: bool = Field(default=False)
    source: str | None = None
    mail_uid: str | None = Field(default=None, index=True)
    source_type: str | None = None
    archive_hash: str | None = None
    file_hash: str | None = Field(default=None, index=True)
    raw_text: str | None = None
    extraction_warnings: str | None = None
    manually_reviewed: bool = Field(default=False)
    manual_review_changes: str | None = None
    deduplication_key: str | None = Field(default=None, index=True, unique=True)
    notification_id: str = Field(default_factory=lambda: uuid.uuid4().hex, index=True, unique=True)
    created_at: datetime = Field(default_factory=utcnow)


class StatementChange(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    statement_id: int = Field(foreign_key="statement.id", ondelete="CASCADE", index=True)
    created_at: datetime | None = Field(default_factory=utcnow)
    changes: str


class CardBankName(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    __table_args__ = (UniqueConstraint("bank_key", "card_last_4"),)
    bank_key: str
    card_last_4: str = Field(index=True)
    bank_name: str
    created_at: datetime = Field(default_factory=utcnow)


class CardOwner(SQLModel, table=True):
    bank_key: str = Field(primary_key=True)
    card_last_4: str = Field(primary_key=True)
    owner_name_encrypted: str


class CardClosure(SQLModel, table=True):
    bank_key: str = Field(primary_key=True)
    card_last_4: str = Field(primary_key=True)
    final_statement_expected: bool
    statement_date_at_close: str | None = None
    closed_at: datetime | None = None
    replacement_card_last_4: str | None = None
    replacement_bank_key: str | None = None


class ScanHistory(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    scan_type: str
    scanned_at: datetime = Field(default_factory=utcnow)
    added_count: int = Field(default=0)
    added_items: str | None = None
    status: str = "success"
    error: str | None = None


class DashboardNotification(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    scan_id: int = Field(foreign_key="scanhistory.id", index=True, ondelete="CASCADE")
    payload: str
    created_at: datetime = Field(default_factory=utcnow, index=True)
    read_at: datetime | None = Field(default=None, index=True)


class MonthPanel(SQLModel, table=True):
    month_key: str = Field(primary_key=True)
    created_by_scan_type: str
    created_at: datetime = Field(default_factory=utcnow, index=True)


class StatementFileOperation(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    source: str
    destination: str | None = None
    archive_hash: str | None = None
    statement_id: int | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    next_attempt: float = Field(default=0, index=True)
