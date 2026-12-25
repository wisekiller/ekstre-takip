from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlmodel import select

from app.core.config import TURKEY_TIMEZONE
from app.persistence.card_owners import active_card_owners
from app.persistence.models import Statement
from app.statements.banks import delayed_key
from app.statements.card_status import closed_card_statuses
from app.statements.validation import (
    bank_identity,
    bank_name_is_unknown,
    card_label,
    format_date_display,
    is_valid_iso_date,
    statement_warning_list,
)


def query_delayed_mail_warnings(session):
    rows = session.exec(
        select(
            Statement.bank_name,
            Statement.card_last_4,
            Statement.statement_date,
            Statement.next_statement_date,
            Statement.due_date,
            Statement.total_debt_kurus,
            Statement.extraction_warnings,
            Statement.manually_reviewed,
        )
    ).all()
    return get_delayed_mail_warnings(rows, card_statuses=closed_card_statuses(session, rows))


def _received_near_cut(received, cut, expected):
    boundary_margin = timedelta(days=7)
    # Kesim tarihi ay sınırında kayabilir. Yalnızca ilgili dönemin ekstresini eşleştir.
    earliest = max(
        cut + timedelta(days=1), min(expected.replace(day=1), expected - boundary_margin)
    )
    index = bisect_left(received, earliest)
    if index == len(received):
        return False
    actual = received[index]
    return (actual.year, actual.month) == (expected.year, expected.month) or abs(
        actual - expected
    ) <= boundary_margin


def _card_cycles(statements):
    cycles_by_card = defaultdict(list)
    for statement in statements:
        cut = (statement.statement_date or "")[:10]
        if bank_name_is_unknown(statement.bank_name) or not is_valid_iso_date(cut):
            continue
        card_key = (bank_identity(statement.bank_name)[1], statement.card_last_4)
        cycles_by_card[card_key].append((date.fromisoformat(cut), statement))
    return cycles_by_card


def get_delayed_mail_warnings(statements, *, now=None, card_statuses=None):
    today = (now or datetime.now(TURKEY_TIMEZONE)).date()
    cycles_by_card = _card_cycles(statements)

    warnings = {}
    owners = active_card_owners()
    for (bank_key, card), cycles in cycles_by_card.items():
        received = sorted({cut for cut, _ in cycles})
        card_status = (card_statuses or {}).get((bank_key, card))
        transfer = card_status.transfer if card_status else None
        if card_status and card_status.status != "awaiting_replacement":
            continue
        for cut, statement in cycles:
            if transfer and (
                transfer.bank_key != bank_key or cut.isoformat() != transfer.previous_date
            ):
                continue
            next_cut = (statement.next_statement_date or "")[:10]
            if not is_valid_iso_date(next_cut):
                continue
            expected = date.fromisoformat(next_cut)
            if expected <= cut or today - expected < timedelta(days=3):
                continue
            # Gelen PDF ilgili dönemi karşılayabilir. İncelenmemiş tarihten yeni uyarı üretme.
            if statement_warning_list(statement):
                continue

            if not transfer and _received_near_cut(received, cut, expected):
                continue

            bank_name = statement.bank_name
            target = transfer.target_last_4 if transfer else card
            key = delayed_key(bank_name, target, next_cut)
            warnings[key] = {
                "bank_name": card_label(bank_name, target, owners),
                "next_statement_date": format_date_display(next_cut),
                "notification_key": key,
                "target_month_key": next_cut[:7],
            }
    return sorted(warnings.values(), key=lambda item: (item["bank_name"], item["target_month_key"]))
