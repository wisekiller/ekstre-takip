"""Düzenleme sırasında ödeme eşleşmesini dashboard ile aynı kurallarla hesapla."""

import json
import re
from hashlib import sha256
from pathlib import PureWindowsPath
from types import SimpleNamespace

from sqlmodel import select

from app.persistence.activity import log_application_activity
from app.persistence.activity_events import changes, statement_detail
from app.persistence.models import CardClosure, Statement
from app.statements.banks import bank_key, selectable_bank
from app.statements.card_status import closed_card_statuses
from app.statements.changes import change_count
from app.statements.management import (
    InvalidStatementReviewError,
    StatementConflictError,
    StatementNotFoundError,
    _validate_review_fields,
    check_duplicate,
    get_valid_file_path,
    save_statement_fields,
)
from app.statements.money import as_tl, to_kurus
from app.statements.payments import automatic_payment_kurus, cycle_payments
from app.statements.validation import (
    format_money,
    format_period,
    normalize_bank_name,
    statement_needs_review,
)


def _decimal(cents):
    return None if cents is None else f"{as_tl(cents):.2f}"


def _payment_text(manual, automatic):
    if manual is not None:
        return f"{format_money(as_tl(manual))} (elle)"
    return "Okunamadı" if automatic is None else f"{format_money(as_tl(automatic))} (otomatik)"


def _manual_payment(value):
    if not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", value):
        raise InvalidStatementReviewError("Ödenen tutar 0 ile 999.999.999,99 TL arasında olmalı.")
    return to_kurus(value.replace(",", "."))


def _payment_target(session, statement, **updates):
    # Sadece aynı kart ve varsa devreden kartın ekstreleri gerekli.
    card = updates.get("card_last_4", statement.card_last_4)
    bank = bank_key(updates.get("bank_name", statement.bank_name))
    cards = {card}
    cards.update(
        session.exec(
            select(CardClosure.card_last_4).where(
                CardClosure.replacement_bank_key == bank,
                CardClosure.replacement_card_last_4 == card,
            )
        )
    )
    rows = session.exec(
        select(
            Statement.id,
            Statement.card_last_4,
            Statement.bank_name,
            Statement.statement_date,
            Statement.due_date,
            Statement.next_statement_date,
            Statement.total_debt_kurus,
            Statement.payment_transactions,
            Statement.manual_payment_total_kurus,
            Statement.manually_reviewed,
            Statement.extraction_warnings,
        ).where(Statement.card_last_4.in_(cards), Statement.id != statement.id)
    )
    items = [
        row for row in rows if bank_key(row.bank_name) == bank and not statement_needs_review(row)
    ]
    items.append(SimpleNamespace(**{**statement.model_dump(), **updates}))
    targets = {}
    cycle_payments(items, set(), closed_card_statuses(session, items), targets=targets)
    return targets.get(statement.id)


def _editable(session, sid):
    statement = session.get(Statement, sid)
    if statement is None:
        raise StatementNotFoundError("Ekstre bulunamadı.")
    if statement_needs_review(statement):
        raise StatementConflictError("Önce Kontrol Et ekranında ekstreyi doğrulayın.")
    return statement


def review_statement_locked(
    statement_id,
    version,
    request,
    bank_name,
    card_last_4,
    statement_date,
    due_date,
    next_statement_date,
    total_debt,
    session,
    manual_payment=None,
):
    row = session.get(Statement, statement_id)
    if row is None:
        raise StatementNotFoundError("Ekstre bulunamadı.")
    if version != row.review_version():
        raise StatementConflictError("Ekstre değişti. Sayfayı yenileyip bilgileri tekrar kontrol edin.")
    if not statement_needs_review(row):
        raise StatementConflictError(
            "Bu ekstre zaten onaylandı. Sayfayı yenileyip Ekstreyi Düzenle seçeneğini kullanın."
        )
    bank, card, amount = _validate_review_fields(
        bank_name,
        card_last_4,
        statement_date,
        due_date,
        next_statement_date,
        total_debt,
    )
    check_duplicate(session, statement_id, card, bank, statement_date)
    edit = None
    if manual_payment not in (None, ""):
        manual = _manual_payment(manual_payment)
        target = _payment_target(
            session, row, bank_name=bank, card_last_4=card, statement_date=statement_date
        )
        automatic = automatic_payment_kurus(row, target)
        current = row.manual_payment_total_kurus
        if manual != (automatic if current is None else current):
            edit = {
                "manual": manual,
                "before": _payment_text(current, automatic),
                "after": _payment_text(manual, automatic),
            }
    save_statement_fields(
        session,
        row,
        bank,
        card,
        statement_date,
        due_date,
        next_statement_date,
        amount,
        payment_edit=edit,
    )
    log_application_activity("statement.review", statement_detail(row), request)


def _snapshot(session, statement, target):
    values = {
        "bank_name": selectable_bank(statement.bank_name)
        or normalize_bank_name(statement.bank_name).partition(" (*")[0],
        "card_last_4": statement.card_last_4,
        "statement_date": statement.statement_date,
        "due_date": statement.due_date,
        "next_statement_date": statement.next_statement_date,
        "total_debt": _decimal(statement.total_debt_kurus),
        "manual_payment": _decimal(statement.manual_payment_total_kurus),
    }
    count = change_count(session, statement.id)
    state = [
        statement.notification_id,
        values,
        statement.payment_transactions,
        count,
        (target.id, target.statement_date) if target else None,
    ]
    return {
        "values": values,
        "version": sha256(json.dumps(state).encode()).hexdigest(),
        "history_count": count,
        "payment_period": format_period(target.statement_date) if target else None,
        "automatic_payment": _decimal(automatic_payment_kurus(statement, target)),
    }


def editor_data(session, sid):
    row = _editable(session, sid)
    data = _snapshot(session, row, _payment_target(session, row))
    return dict(
        **data,
        period=format_period(row.statement_date),
        file_name=PureWindowsPath(row.source).name if row.source else "",
        file_missing=not get_valid_file_path(row.source),
        is_mail=row.source_type == "mail_body",
    )


def check_card_change(session, row, bank, card, cut):
    old_key = (bank_key(row.bank_name), row.card_last_4)
    new_key = (bank_key(bank), card)
    if new_key == old_key and cut == row.statement_date:
        return
    for closure in session.exec(select(CardClosure)):
        if {old_key, new_key}.intersection(
            {
                (closure.bank_key, closure.card_last_4),
                (closure.replacement_bank_key, closure.replacement_card_last_4),
            }
        ):
            raise StatementConflictError(
                "Kart kapatma veya aktarım kaydı var. Bankayı, kartı veya kesim tarihini değiştirmeden önce kart takibini yeniden açın."
            )


def _warnings(row, bank, card, cut, next_cut, amount, old_target, new_target):
    messages = []
    if (bank_key(bank), card) != (bank_key(row.bank_name), row.card_last_4):
        messages.append(
            f"Yalnızca bu ekstre {bank} •••• {card} kartına taşınacak. Diğer ekstreler değişmeyecek."
        )
    if cut[:7] != row.statement_date[:7]:
        messages.append(
            f"Ekstre {format_period(row.statement_date)} döneminden {format_period(cut)} dönemine taşınacak."
        )
    if getattr(old_target, "id", None) != getattr(new_target, "id", None):
        if old_target:
            messages.append(
                f"Ödenen tutar artık {format_period(old_target.statement_date)} ekstresine yansımayacak."
            )
        if new_target:
            messages.append(
                f"Ödenen tutar {format_period(new_target.statement_date)} ekstresine yansıyacak."
            )
    if cut != row.statement_date or next_cut != row.next_statement_date or messages:
        messages.append("Komşu dönemlerin ödeme eşleşmeleri yeniden hesaplanacak.")
    if amount < 0 and amount != row.total_debt:
        messages.append("Alacak bakiyesi aylık borç toplamına dahil edilmeyecek.")
    return " ".join(messages)


def edit_statement_locked(session, sid, request, fields):
    row = _editable(session, sid)
    target = _payment_target(session, row)
    snapshot = _snapshot(session, row, target)
    if fields.version != snapshot["version"]:
        raise StatementConflictError(
            "Ekstre veya ödeme eşleşmesi değişti. Paneli kapatıp yeniden açın."
        )
    old_bank = normalize_bank_name(row.bank_name).partition(" (*")[0]
    bank = (
        old_bank
        if fields.bank_name == snapshot["values"]["bank_name"]
        else selectable_bank(fields.bank_name)
    )
    cut, due, next_cut = fields.statement_date, fields.due_date, fields.next_statement_date
    bank, card, amount = _validate_review_fields(
        bank,
        fields.card_last_4,
        cut,
        due,
        next_cut,
        fields.total_debt,
    )
    manual = None if fields.manual_payment is None else _manual_payment(fields.manual_payment)
    updated = (bank, card, cut, due, next_cut, amount, manual)
    previous = (
        old_bank,
        row.card_last_4,
        row.statement_date,
        row.due_date,
        row.next_statement_date,
        row.total_debt,
        row.manual_payment_total_kurus,
    )
    if updated == previous:
        raise InvalidStatementReviewError("Kaydedilecek değişiklik yok.")
    labels = (
        "Banka",
        "Kart",
        "Kesim tarihi",
        "Son ödeme tarihi",
        "Sonraki kesim",
        "Dönem borcu",
        "Ödenen tutar",
    )
    edited = changes(
        [label for label, old, new in zip(labels, previous, updated, strict=True) if old != new]
    )
    check_duplicate(session, sid, card, bank, cut)
    check_card_change(session, row, bank, card, cut)
    new_target = target
    if (bank, card, cut) != (old_bank, row.card_last_4, row.statement_date):
        new_target = _payment_target(
            session, row, bank_name=bank, card_last_4=card, statement_date=cut
        )
    warning = _warnings(row, bank, card, cut, next_cut, amount, target, new_target)
    if warning and not fields.confirmed:
        return warning
    edit = {
        "manual": manual,
        "before": _payment_text(
            row.manual_payment_total_kurus, automatic_payment_kurus(row, target)
        ),
        "after": _payment_text(manual, automatic_payment_kurus(row, new_target)),
    }
    save_statement_fields(session, row, bank, card, cut, due, next_cut, amount, payment_edit=edit)
    log_application_activity("statement.edit", statement_detail(row, edited), request)
    return None
