from dataclasses import dataclass
from datetime import datetime

from sqlmodel import select

from app.persistence.models import CardClosure, Statement
from app.statements.validation import bank_identity, statement_needs_review


@dataclass(frozen=True)
class CardTransfer:
    bank_key: str
    target_last_4: str
    previous_date: str


@dataclass(frozen=True)
class ClosedCardStatus:
    status: str
    closed_at: datetime | None
    transfer: CardTransfer | None = None


def card_statement_dates(session, card_numbers):
    return session.exec(
        select(
            Statement.card_last_4,
            Statement.bank_name,
            Statement.statement_date,
            Statement.due_date,
            Statement.next_statement_date,
            Statement.total_debt_kurus,
            Statement.extraction_warnings,
            Statement.manually_reviewed,
        ).where(Statement.card_last_4.in_(card_numbers))
    ).all()


def latest_card_statement_dates(statements):
    latest = {}
    for item in statements:
        if not statement_needs_review(item):
            latest[item.card_last_4] = max(item.statement_date, latest.get(item.card_last_4, ""))
    return latest


def closed_card_statuses(session, statements=None):
    closures = session.exec(select(CardClosure)).all()
    if not closures:
        return {}
    if statements is None:
        cards = {item.card_last_4 for item in closures}
        cards.update(
            item.replacement_card_last_4 for item in closures if item.replacement_card_last_4
        )
        statements = card_statement_dates(session, cards)
    latest_by_bank_card = {}
    for statement in statements:
        if not statement_needs_review(statement):
            key = (bank_identity(statement.bank_name)[1], statement.card_last_4)
            latest_by_bank_card[key] = max(
                statement.statement_date, latest_by_bank_card.get(key, "")
            )

    statuses = {}
    for item in closures:
        status = "closed"
        transfer = None
        if (
            item.replacement_bank_key
            and item.replacement_card_last_4
            and item.statement_date_at_close
        ):
            transfer = CardTransfer(
                item.replacement_bank_key,
                item.replacement_card_last_4,
                item.statement_date_at_close,
            )
            if (
                latest_by_bank_card.get((transfer.bank_key, transfer.target_last_4), "")
                <= transfer.previous_date
            ):
                status = "awaiting_replacement"
        elif item.final_statement_expected and latest_by_bank_card.get(
            (item.bank_key, item.card_last_4), ""
        ) <= (item.statement_date_at_close or ""):
            status = "awaiting_final_statement"
        statuses[item.bank_key, item.card_last_4] = ClosedCardStatus(
            status, item.closed_at, transfer
        )
    return statuses
