from enum import Enum

from pydantic import BaseModel


class StatementResultStatus(str, Enum):
    ADDED = "added"
    DUPLICATE = "duplicate"
    RETRY = "retry"
    ERROR = "error"


class StatementProcessResult(BaseModel):
    status: StatementResultStatus
    bank_name: str
    message: str | None = None
    file_name: str | None = None
    statement_date: str | None = None
    total_debt: float | None = None
    retryable: bool = False
    needs_review: bool = False
    statement_id: int | None = None

    def as_dict(self):
        return self.model_dump(mode="json", exclude_none=True)
