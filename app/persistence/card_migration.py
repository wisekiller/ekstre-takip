"""Hesap dizini hazırlandıktan sonra, dosya işlemlerinden önce çalışır."""

import json
import re
from collections import defaultdict

from sqlmodel import select

from app.core.account_scope import current_account
from app.core.account_settings import integration_settings, save_integration_settings
from app.core.config import SETTINGS
from app.core.locking import file_lock
from app.persistence.card_owners import owner_cipher, set_owner, verified_cards
from app.persistence.database import account_session
from app.persistence.models import (
    AppSetting,
    CardOwner,
    DelayedMailIgnore,
    NotificationRead,
    Statement,
)
from app.persistence.statement_files import queue_archive_refresh
from app.statements.banks import bank_key, delayed_key
from app.statements.card_status import closed_card_statuses
from app.statements.validation import statement_needs_review

_MIGRATION = "card_owner_migration_34"
_LABEL = re.compile(r"(.+?) \(\*([0-9]{4})(?: (.+))?\)")


def _old_warning_key(db, label, date, statuses):
    match = _LABEL.fullmatch(label)
    slug = bank_key(match[1] if match else label)
    if not slug or (not match and ":" in label):
        return None
    rows = db.exec(select(Statement).where(Statement.next_statement_date == date))
    candidates = set()
    for row in rows:
        if bank_key(row.bank_name) != slug:
            continue
        stored = _LABEL.fullmatch(row.bank_name)
        if stored and stored[2] != row.card_last_4:
            if not match or stored[2] == match[2]:
                return None
            continue
        if statement_needs_review(row):
            continue
        card = row.card_last_4
        status = statuses.get((slug, card))
        transfer = status.transfer if status else None
        if transfer and transfer.bank_key == slug and transfer.previous_date == row.statement_date:
            card = transfer.target_last_4
        if not match or card == match[2]:
            candidates.add(card)
    if len(candidates) == 1:
        return delayed_key(slug, candidates.pop(), date)
    return None


def _move_warning_keys(db):
    # Eski okunma kaydını silmeden yeni anahtar için de aynı zamanı koru.
    statuses = closed_card_statuses(db)
    for model in (NotificationRead, DelayedMailIgnore):
        rows = db.exec(
            select(model).where(model.notification_key.startswith("delayed-mail:"))
        ).all()
        known = {row.notification_key for row in rows}
        for row in rows:
            label, _, date = row.notification_key.removeprefix("delayed-mail:").rpartition(":")
            key = _old_warning_key(db, label, date, statuses)
            if key and key not in known:
                db.add(model(**{**row.model_dump(), "notification_key": key}))
                known.add(key)


def _clean_labels(db):
    originals = {}
    for row in db.exec(select(Statement).where(Statement.bank_name.contains(" (*"))):
        match = _LABEL.fullmatch(row.bank_name)
        if not match or match[2] != row.card_last_4 or statement_needs_review(row):
            continue
        if not bank_key(match[1]) or bank_key(match[1]) != bank_key(row.bank_name):
            continue
        # Geçmişteki ad güncel tercih olmayabilir. Otomatik olarak sahibine atama.
        if match[3]:
            originals[row.id] = row.bank_name
        row.bank_name = match[1]
    return originals


def _resolve_owners(legacy, verified):
    banks = defaultdict(set)
    for _, slug, card in verified.values():
        banks[card].add(slug)
    resolved = {}
    pending = {}
    for key, name in legacy.items():
        if not isinstance(name, str) or not name.strip():
            continue
        slug, sep, card = key.rpartition(":")
        if not re.fullmatch("[0-9]{4}", card):
            continue
        if sep and slug:
            resolved[slug, card] = name
        elif not sep and len(banks[card]) == 1:
            resolved.setdefault((next(iter(banks[card])), card), name)
        elif not sep and not banks[card]:
            pending[card] = name
    return resolved, pending


def resolve_pending_owner(db, number, *, discard=False):
    """İlk doğrulamada aynı işlemde eşle. Elle verilen adı asla ezme."""
    marker = db.get(AppSetting, _MIGRATION)
    if not marker or not marker.value:
        return
    cipher = owner_cipher()
    waiting = json.loads(cipher.decrypt(marker.value.encode()))
    if number not in waiting:
        return
    if not discard:
        cards = verified_cards(db, number)
        if not cards:
            return
        if len(cards) == 1:
            _, slug, card = next(iter(cards.values()))
            if db.get(CardOwner, (slug, card)) is None:
                set_owner(db, slug, card, waiting[number])
    del waiting[number]
    marker.value = cipher.encrypt(json.dumps(waiting).encode()).decode() if waiting else ""


def _transfer(db, legacy):
    marker = db.get(AppSetting, _MIGRATION)
    cipher = owner_cipher()
    if marker:
        if not marker.value:
            return
        pending = json.loads(cipher.decrypt(marker.value.encode()))
    else:
        if not isinstance(legacy, dict):
            raise TypeError("Geçersiz kart sahibi kayıtları.")
        _move_warning_keys(db)
        original = _clean_labels(db)
        if original or legacy:
            snapshot = json.dumps({"owners": legacy, "labels": original}, ensure_ascii=False)
            db.add(
                AppSetting(
                    key="card_owner_backup_34", value=cipher.encrypt(snapshot.encode()).decode()
                )
            )
        marker = AppSetting(key=_MIGRATION, value="")
        pending = legacy
    resolved, waiting = _resolve_owners(pending, verified_cards(db)) if pending else ({}, {})
    for (slug, number), name in resolved.items():
        if db.get(CardOwner, (slug, number)) is None:
            set_owner(db, slug, number, name)
    marker.value = cipher.encrypt(json.dumps(waiting).encode()).decode() if waiting else ""
    db.add(marker)
    if resolved:
        queue_archive_refresh(db)
    db.commit()


def migrate_card_data():
    # İki ayrı veritabanında önce hedefi ve geçiş işaretini birlikte kaydet.
    # Kesinti sonrası tekrar çalışırsa silinmiş bir özel adı geri yükleme.
    with file_lock("auth-users"):
        settings = integration_settings()
        defaults = SETTINGS.card_owners if current_account.get().legacy else {}
        with account_session() as db:
            _transfer(db, settings.get("card_owners", defaults))
        if "card_owners" in settings or "card_owners_enabled" in settings:
            settings.pop("card_owners", None)
            settings.pop("card_owners_enabled", None)
            save_integration_settings(settings)
