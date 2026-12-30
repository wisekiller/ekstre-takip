"""Only retire redundant data while validating a backed-up upgrade."""

import hashlib
import json
import re
import tarfile

from app.persistence.bank_catalog import read_catalog
from app.persistence.card_owners import retire_owner_backup
from app.persistence.models import AppSetting
from app.version import VERSION


def linux_update_verified(root):
    # update.sh doğrulanmış arşivi ve işlem günlüğünü servisten önce yazar.
    state = root / ".ekstre-maintenance"
    if not all((state / name).is_file() for name in ("validating", "pending")):
        return False
    try:
        transaction = json.loads((state / "transaction.json").read_bytes())
        if not isinstance(transaction, dict) or transaction.get("phase") != "applying":
            return False
        if "safety" in transaction or transaction.get("target") != VERSION:
            return False
        name = transaction["auto_backup"]
        match = re.fullmatch(r"auto_v(\d+\.\d+\.\d+)_\d{8}_\d{6}_[a-f0-9]{8}\.tar\.gz", name)
        if not match or match[1] != transaction.get("source") or match[1] == VERSION:
            return False
        store = root.with_name(root.name + "-backups")
        archive, checksum = store / name, store / (name + ".sha256")
        if store.is_symlink() or archive.is_symlink() or checksum.is_symlink():
            return False
        expected = checksum.read_bytes().split()
        with archive.open("rb") as stream:
            if expected[:1] != [hashlib.file_digest(stream, "sha256").hexdigest().encode()]:
                return False
        return _manifest_matches(archive, root, match[1])
    except (OSError, EOFError, tarfile.TarError, ValueError, TypeError, KeyError):
        return False


def _manifest_matches(archive, root, version):
    with tarfile.open(archive, "r:gz") as bundle:
        first = bundle.next()
        if not first or not first.isfile() or first.name != "manifest.json" or first.size > 1048576:
            return False
        info = json.load(bundle.extractfile(first))
    return (
        isinstance(info, dict) and info.get("format") == 1 and info.get("root") == str(root)
        and info.get("version") == version and bool(info.get("databases"))
    )


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Yinelenen alan")
    return result


def _catalog_matches(raw, catalog):
    try:
        saved = json.loads(raw, object_pairs_hook=_unique_fields)
    except (TypeError, ValueError, RecursionError):
        return False
    if not isinstance(saved, dict):
        return False
    for key, old in saved.items():
        if key not in catalog or not isinstance(old, dict):
            return False
        current = catalog[key]
        for field, value in old.items():
            if field in {"aliases", "brands", "identifiers", "previous", "domains"}:
                values = current["previous" if field == "previous" else "identifiers"]
                if field == "domains":
                    values = [current["official_domain"]]
                if not isinstance(value, list) or any(v not in values for v in value):
                    return False
            elif field not in current or type(current[field]) is not type(value) or current[field] != value:
                return False
    return True


def _payments_copied(sql):
    columns = {row[1] for row in sql("PRAGMA table_xinfo(paymentreminder)")}
    if columns - {"unread"} != {
        "id", "title", "due", "clock", "repeat", "anchor", "days", "paid", "paused",
        "until", "notified", "telegram", "version", "amount",
    }:
        return False
    # Özel bağımlılıklar veya birden fazla kaynak kaydı varsa tabloya dokunma.
    if sql("""SELECT 1 FROM sqlite_master WHERE name != 'paymentreminder'
           AND sql LIKE '%paymentreminder%' LIMIT 1""").first():
        return False
    if sql("SELECT 1 FROM paymentreminder GROUP BY id HAVING count(*) > 1 LIMIT 1").first():
        return False
    if "unread" in columns and sql("SELECT 1 FROM paymentreminder WHERE unread IS NOT 0 LIMIT 1").first():
        return False
    return not sql("""
        SELECT 1 FROM paymentreminder p WHERE p.amount IS NOT NULL
        OR p.days IS NOT '' OR p.until IS NOT NULL OR p.notified IS NOT NULL
        OR p.paid IS NOT 0 OR p.telegram IS NOT 1
        OR NOT EXISTS (
            SELECT 1 FROM reminder r WHERE r.id=p.id AND r.title=p.title
            AND r.due=p.due AND r.clock=p.clock AND r.repeat=p.repeat AND r.anchor=p.anchor
            AND r.version=p.version AND r.paused=p.paused AND r.stop IS NULL
        ) LIMIT 1
    """).first()


def cleanup(db):
    connection = db.connection()
    sql = connection.exec_driver_sql
    # SQLite DDL de aynı işlemde olmalı. Hata halinde DROP TABLE dahil geri alınır.
    sql("BEGIN IMMEDIATE")
    catalog = db.get(AppSetting, "bank_catalog")
    if catalog and _catalog_matches(catalog.value, read_catalog(connection)):
        db.delete(catalog)
    retire_owner_backup(db)
    db.flush()
    if _payments_copied(sql):
        sql("DROP TABLE paymentreminder")
