"""Hesap veritabanındaki kart sahipleri. Yalnız özel adlar saklanır."""

import json
import re
from contextlib import nullcontext

from cryptography.fernet import InvalidToken
from sqlmodel import select

from app.core.account_scope import current_account
from app.core.account_settings import account_cipher
from app.persistence.database import account_session
from app.persistence.models import AppSetting, CardOwner, Statement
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


def _owner_snapshot(row):
    try:
        value = json.loads(owner_cipher().decrypt(row.value.encode()))
    except (InvalidToken, ValueError, TypeError, AttributeError):
        return None
    return value if isinstance(value, dict) else None


def _pending_names(marker):
    waiting = _owner_snapshot(marker) if marker.value else {}
    if waiting is None or not all(
        re.fullmatch(r"[0-9]{4}", key) and isinstance(value, str) and value.strip()
        for key, value in waiting.items()
    ):
        return None
    return waiting


def resolve_pending_owner(db, number=None, *, discard=False):
    """İlk doğrulamada aynı işlemde eşle. Elle verilen adı asla ezme."""
    marker = db.get(AppSetting, "card_owner_migration_34")
    if not marker:
        return
    waiting = _pending_names(marker)
    if waiting is None:
        return
    if number is not None and number not in waiting:
        return
    cards = {} if discard else verified_cards(db, number)
    count = len(waiting)
    for last4 in list(waiting) if number is None else (number,):
        candidates = [card for card in cards.values() if card[2] == last4]
        if not discard:
            if len(candidates) != 1:
                continue
            _, slug, card = candidates[0]
            if db.get(CardOwner, (slug, card)) is None:
                set_owner(db, slug, card, waiting[last4])
        del waiting[last4]
    if not waiting:
        db.delete(marker)
    elif len(waiting) != count:
        marker.value = owner_cipher().encrypt(json.dumps(waiting).encode()).decode()


def retire_owner_backup(db):
    backup = db.get(AppSetting, "card_owner_backup_34")
    if not backup or db.get(AppSetting, "card_owner_migration_34"):
        return
    snapshot = _owner_snapshot(backup)
    if not snapshot or snapshot.keys() != {"owners", "labels"} or snapshot["labels"] != {}:
        return
    owners = snapshot["owners"]
    if not isinstance(owners, dict):
        return
    try:
        current = active_card_owners(db)
    except (InvalidToken, ValueError, TypeError, AttributeError):
        return
    for key, name in owners.items():
        matches = [
            value for card, value in current.items() if card == key or card.split(":")[-1] == key
        ]
        if matches != [name]:
            return
    db.delete(backup)
