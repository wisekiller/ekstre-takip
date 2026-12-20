import uuid
from sqlalchemy import UniqueConstraint
from app.statements.money import as_tl, to_kurus
from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.persistence.models.common import utcnow


class Statement(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    bank_name: str
    card_last_4: Optional[str] = Field(default=None, index=True)
    statement_date: Optional[str] = None
    due_date: Optional[str] = None
    next_statement_date: Optional[str] = None
    total_debt_kurus: Optional[int] = None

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

    payment_transactions: Optional[str] = None
    manual_payment_total_kurus: Optional[int] = None
    is_paid: bool = Field(default=False)
    source: Optional[str] = None
    mail_uid: Optional[str] = Field(default=None, index=True)
    source_type: Optional[str] = None
    archive_hash: Optional[str] = None
    file_hash: Optional[str] = Field(default=None, index=True)
    raw_text: Optional[str] = None
    extraction_warnings: Optional[str] = None
    manually_reviewed: bool = Field(default=False)
    manual_review_changes: Optional[str] = None
    deduplication_key: Optional[str] = Field(default=None, index=True, unique=True)
    notification_id: str = Field(default_factory=lambda: uuid.uuid4().hex, index=True, unique=True)
    created_at: datetime = Field(default_factory=utcnow)


class StatementChange(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    statement_id: int = Field(foreign_key="statement.id", ondelete="CASCADE", index=True)
    created_at: Optional[datetime] = Field(default_factory=utcnow)
    changes: str


class CardBankName(SQLModel, table=True):

    id: Optional[int] = Field(default=None, primary_key=True)
    __table_args__ = (UniqueConstraint("bank_key", "card_last_4"),)
    bank_key: str
    card_last_4: str = Field(index=True)
    bank_name: str
    created_at: datetime = Field(default_factory=utcnow)


class CardClosure(SQLModel, table=True):
    bank_key: str = Field(primary_key=True)
    card_last_4: str = Field(primary_key=True)
    final_statement_expected: bool
    statement_date_at_close: Optional[str] = None
    closed_at: Optional[datetime] = None
    replacement_card_last_4: Optional[str] = None
    replacement_bank_key: Optional[str] = None


class ScanHistory(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    scan_type: str
    scanned_at: datetime = Field(default_factory=utcnow)
    added_count: int = Field(default=0)
    added_items: Optional[str] = None
    status: str = "success"
    error: Optional[str] = None


class DashboardNotification(SQLModel, table=True):
    notification_key: str = Field(primary_key=True)
    scan_id: int = Field(foreign_key="scanhistory.id", index=True, ondelete="CASCADE")
    payload: str
    created_at: datetime = Field(default_factory=utcnow, index=True)
    read_at: Optional[datetime] = Field(default=None, index=True)


class MonthPanel(SQLModel, table=True):
    month_key: str = Field(primary_key=True)
    created_by_scan_type: str
    created_at: datetime = Field(default_factory=utcnow, index=True)


class StatementFileOperation(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    source: str
    destination: Optional[str] = None
    archive_hash: Optional[str] = None
    statement_id: Optional[int] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    next_attempt: float = Field(default=0, index=True)
