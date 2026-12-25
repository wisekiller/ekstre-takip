"""Hesap veritabanındaki kart sahipleri. Yalnız özel adlar saklanır."""

import re
from contextlib import nullcontext

from sqlmodel import select

from app.core.account_scope import current_account
from app.core.account_settings import account_cipher
from app.persistence.database import account_session
from app.persistence.models import CardOwner, Statement
from app.statements.banks import owner_key
from app.statements.validation import bank_identity, statement_needs_review


def owner_cipher():
    return account_cipher(current_account.get().id, "card-owner")


def active_card_owners(session=None):
    if current_account.get() is None:
        return {}
    cipher = owner_cipher()
    with nullcontext(session) if session is not None else account_session() as db:
        return {
            f"{row.bank_key}:{row.card_last_4}": cipher.decrypt(
                row.owner_name_encrypted.encode()
            ).decode()
            for row in db.exec(select(CardOwner))
        }


def set_owner(db, slug, number, name):
    row = db.get(CardOwner, (slug, number))
    if not name:
        if row:
            db.delete(row)
        return
    if not row:
        row = CardOwner(bank_key=slug, card_last_4=number)
    row.owner_name_encrypted = owner_cipher().encrypt(name.encode()).decode()
    db.add(row)


def verified_cards(session, last4=None):
    query = select(
        Statement.bank_name,
        Statement.card_last_4,
        Statement.statement_date,
        Statement.next_statement_date,
        Statement.due_date,
        Statement.total_debt_kurus,
        Statement.extraction_warnings,
        Statement.manually_reviewed,
    )
    cards = {}
    if last4:
        query = query.where(Statement.card_last_4 == last4)
    for row in session.exec(query):
        card = row.card_last_4
        if not re.fullmatch(r"[0-9]{4}", card or ""):
            continue
        key = owner_key(row.bank_name, card)
        if key in cards or statement_needs_review(row):
            continue
        bank, slug = bank_identity(row.bank_name)
        if slug:
            cards[key] = (bank, slug, card)
    return cards
