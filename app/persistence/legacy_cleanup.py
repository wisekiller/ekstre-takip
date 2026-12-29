"""One-time cleanup for schema 39. Keep any source we cannot verify."""

import json

from cryptography.fernet import InvalidToken

from app.persistence.bank_catalog import read_catalog


def _catalog_copied(raw, catalog):
    try:
        saved = json.loads(raw)
    except (ValueError, TypeError):
        return False
    if not isinstance(saved, dict):
        return False
    for key, old in saved.items():
        if key not in catalog or not isinstance(old, dict):
            return False
        current = catalog[key]
        for field, value in old.items():
            if field in ("aliases", "brands", "previous", "domains", "identifiers"):
                values = (
                    [current["official_domain"]]
                    if field == "domains"
                    else current["previous" if field == "previous" else "identifiers"]
                )
                if not isinstance(value, list) or any(v not in values for v in value):
                    return False
            elif field not in current or current[field] != value:
                return False
    return True


def _retire_payments(sql):
    columns = {r[1] for r in sql("PRAGMA table_info(paymentreminder)")}
    if columns - {"unread"} != {
        "id",
        "title",
        "due",
        "clock",
        "repeat",
        "anchor",
        "days",
        "paid",
        "paused",
        "until",
        "notified",
        "telegram",
        "version",
        "amount",
    }:
        return
    if (
        "unread" in columns
        and sql("SELECT 1 FROM paymentreminder WHERE unread IS NOT 0 LIMIT 1").first()
    ):
        return
    # Multi-date conversions and original amounts cannot be reconstructed reliably.
    if not sql("""
        SELECT 1 FROM paymentreminder p WHERE p.amount IS NOT NULL
        OR p.days IS NOT '' OR p.until IS NOT NULL OR p.notified IS NOT NULL
        OR p.paid IS NOT 0 OR p.telegram IS NOT 1
        OR NOT EXISTS (SELECT 1 FROM reminder r WHERE r.id=p.id AND r.title=p.title
            AND r.due=p.due AND r.clock=p.clock AND r.repeat=p.repeat AND r.anchor=p.anchor
            AND r.version=p.version AND r.paused=p.paused AND r.stop IS NULL)
        LIMIT 1
    """).first():
        sql("DROP TABLE paymentreminder")


def _normalize_accounts(sql):
    from app.core.account_settings import _account_preferences, account_cipher

    for user_id, encrypted in sql(
        "SELECT user_id,encrypted_settings FROM accountintegration"
    ).all():
        cipher = account_cipher(user_id)
        try:
            original = json.loads(cipher.decrypt(encrypted.encode()))
            values = _account_preferences(original.copy()) if isinstance(original, dict) else None
        except (InvalidToken, ValueError, AttributeError, TypeError):
            continue
        if values is not None and values != original:
            updated = cipher.encrypt(json.dumps(values, ensure_ascii=False).encode()).decode()
            sql(
                "UPDATE accountintegration SET encrypted_settings=? WHERE user_id=?",
                (updated, user_id),
            )


def cleanup(connection):
    sql = connection.exec_driver_sql
    _normalize_accounts(sql)
    _retire_payments(sql)
    sql("DELETE FROM processedmail WHERE file_hashes IS NULL")
    sql(
        "DELETE FROM appsetting WHERE key='global_pdf_max_pages' OR (key='card_owner_migration_34' AND value='')"
    )
    raw = sql("SELECT value FROM appsetting WHERE key='bank_catalog'").scalar()
    if raw is not None and _catalog_copied(raw, read_catalog(connection)):
        sql("DELETE FROM appsetting WHERE key='bank_catalog'")
