"""SQLite baseline, supported upgrades and read-only schema checks."""

import sqlite3
from functools import lru_cache

from sqlmodel import SQLModel

BASELINE = 39
V145_VERSIONS = frozenset(range(1, 38))


def _columns(sql, table):
    return {row[1]: row[5] for row in sql(f'PRAGMA table_info("{table}")')}


def _indexes(sql, table):
    for _, name, unique, _, partial in sql(f'PRAGMA index_list("{table}")'):
        escaped = name.replace('"', '""')
        fields = tuple((r[2], r[3], r[4]) for r in sql(f'PRAGMA index_xinfo("{escaped}")') if r[5])
        yield name, (unique, partial, fields)


def _objects(sql):
    rows = sql(
        "SELECT name,sql FROM sqlite_master WHERE type IN ('trigger','index') AND sql IS NOT NULL"
    )
    return dict(map(tuple, rows))


@lru_cache(maxsize=1)
def _reference_schema():
    # Doğrulamada yeni kurulumun oluşturduğu şemayı referans al.
    from sqlalchemy import create_engine

    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            SQLModel.metadata.create_all(connection)
            _create_baseline(connection)
            sql = connection.exec_driver_sql
            tables = {
                name: (_columns(sql, name), dict(_indexes(sql, name)))
                for (name,) in sql(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            return tables, _objects(sql)
    finally:
        engine.dispose()


def _versions(sql):
    if "version" not in _columns(sql, "schema_migration"):
        raise RuntimeError("Uygulama tabloları eksik. schema_migration.version bulunamadı.")
    return {row[0] for row in sql("SELECT version FROM schema_migration")}


def _validate_columns(sql, tables):
    for table, (columns, _) in tables.items():
        actual = _columns(sql, table)
        if not actual:
            raise RuntimeError(f"Uygulama tabloları eksik. {table} bulunamadı.")
        for field, pk in columns.items():
            if actual.get(field) != pk:
                raise RuntimeError(f"Eksik veya uyumsuz sütun: {table}.{field}")
        if any(pk for field, pk in actual.items() if field not in columns):
            raise RuntimeError(f"Uyumsuz birincil anahtar: {table}")


def _validate_indexes(sql, table, indexes, objects, repair):
    current = dict(_indexes(sql, table))
    for name, spec in indexes.items():
        if name not in objects:
            if spec not in current.values():
                raise RuntimeError(f"Eksik benzersizlik kuralı: {table} {spec[2]}")
        elif name not in current and repair:
            sql(objects[name])
        elif current.get(name) != spec:
            raise RuntimeError(f"Eksik veya uyumsuz indeks: {name}")


def _validate_dashboard(sql, objects, repair):
    existing = _objects(sql)
    for name, ddl in objects.items():
        if not name.startswith("dashboard_"):
            continue
        if name not in existing and repair:
            sql(ddl)
        elif ddl.lower().split() != existing.get(name, "").lower().split():
            raise RuntimeError(f"Eksik veya uyumsuz tetikleyici: {name}")
    rows = list(sql("SELECT id,revision FROM dashboard_revision"))
    if not rows and repair:
        sql("INSERT INTO dashboard_revision VALUES (1,0)")
    elif len(rows) != 1 or rows[0][0] != 1 or not isinstance(rows[0][1], int) or rows[0][1] < 0:
        raise RuntimeError("Dashboard sürüm kaydı geçersiz.")


def validate_schema(sql, *, repair=False):
    versions = _versions(sql)
    if versions != {BASELINE}:
        current = ", ".join(map(str, sorted(versions))) or "boş"
        raise RuntimeError(f"Veritabanı sürümü güncel değil. Mevcut: {current}, beklenen: {BASELINE}.")
    tables, objects = _reference_schema()
    _validate_columns(sql, tables)
    for table, (_, indexes) in tables.items():
        _validate_indexes(sql, table, indexes, objects, repair)
    _validate_dashboard(sql, objects, repair)
    if next(iter(sql("PRAGMA foreign_key_check")), None):
        raise RuntimeError("Veritabanı ilişkileri doğrulanamadı.")


def initialize_schema(engine):
    if engine.dialect.name != "sqlite":
        SQLModel.metadata.create_all(engine)
        return
    with engine.connect() as connection:
        sql = connection.exec_driver_sql
        sql("PRAGMA busy_timeout=30000")
        sql("PRAGMA journal_mode=WAL")
        sql("PRAGMA foreign_keys=ON")
        sql("BEGIN IMMEDIATE")
        tables = set(
            sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).scalars()
        )
        if not tables:
            SQLModel.metadata.create_all(connection)
            _create_baseline(connection)
        else:
            versions = _versions(sql)
            if versions == V145_VERSIONS or versions == {38}:
                from app.persistence.legacy_cleanup import cleanup

                _validate_columns(sql, _reference_schema()[0])
                if versions == V145_VERSIONS:
                    if "telegram" not in _columns(sql, "reminder"):
                        raise RuntimeError("Eksik sütun: reminder.telegram")
                    _upgrade_145(connection)
                cleanup(connection)
                sql("DELETE FROM schema_migration")
                _record_version(sql)
            elif versions != {BASELINE}:
                raise RuntimeError(
                    "Desteklenmeyen veritabanı şeması. Önce v1.4.5 kurulumunu doğrulayın."
                )
            validate_schema(sql, repair=True)
            if versions != {BASELINE}:
                _remove_duplicate_indexes(sql)
        connection.commit()


def _remove_duplicate_indexes(sql):
    indexes = dict(_indexes(sql, "statement"))
    for column in ("notification_id", "deduplication_key"):
        duplicate = indexes.get(f"ux_statement_{column}")
        canonical = indexes[f"ix_statement_{column}"]
        if duplicate and duplicate[0] and canonical[0] and duplicate[2] == canonical[2]:
            sql(f"DROP INDEX ux_statement_{column}")


def _upgrade_145(connection):
    if sqlite3.sqlite_version_info < (3, 35, 0):
        raise RuntimeError("v1.4.5 veritabanı geçişi için SQLite 3.35 veya üzeri gerekir.")
    sql = connection.exec_driver_sql
    _classify_activity(sql)
    # Never silently deliver old messages to a newly linked chat.
    sql("""UPDATE notificationoutbox SET status='dead', locked_until=0,
        last_error='Gönderim hedefi eksik. Tekrar göndermeden önce Telegram hesabınızı kontrol edin.',
        failed_at=CAST(strftime('%s','now') AS INTEGER)
        WHERE target IS NULL AND status IN ('pending','processing')""")
    sql("UPDATE reminder SET paused=1 WHERE telegram=0")
    sql("ALTER TABLE reminder DROP COLUMN telegram")
    sql("UPDATE reminderoccurrence SET status='historical' WHERE status='legacy'")


def _classify_activity(sql):
    from app.persistence.activity_events import EVENTS

    # Preserve old log descriptions, and index known actions by their stable code.
    sql(
        "UPDATE activitylog SET event_code=? WHERE event_code IS NULL AND action=?",
        [(code, label) for code, (_, label) in EVENTS.items()],
    )
    # Preserve categories for older descriptions that have no exact event name.
    groups = {
        "login": ("Giriş", "Başarısız giriş", "Çıkış", "Şifre"),
        "telegram": ("Telegram", "Başarısız Telegram"),
        "mail": ("Mail",),
        "card": ("Kart takibi", "Kart-banka", "Ekstre takibi"),
        "statement": ("Ekstre", "PDF", "Ödeme", "Yükleme"),
        "system": ("Bildirim",),
        "settings": (
            "Hesap ayarları",
            "Parametre ayarları",
            "Otomatik işlemler",
            "Çalışma tercihleri",
            "Entegrasyon ayarları",
        ),
        "users": ("Kullanıcı",),
    }
    sql(
        "UPDATE activitylog SET event_code=? WHERE event_code IS NULL AND action LIKE ?",
        [
            (f"history.{group}", prefix + "%")
            for group, prefixes in groups.items()
            for prefix in prefixes
        ],
    )


def _record_version(sql):
    sql(
        "INSERT INTO schema_migration(version, applied_at) VALUES (?, CURRENT_TIMESTAMP)",
        (BASELINE,),
    )


def _create_baseline(connection):
    sql = connection.exec_driver_sql
    sql("CREATE TABLE schema_migration (version INTEGER PRIMARY KEY, applied_at VARCHAR NOT NULL)")
    sql("CREATE UNIQUE INDEX ux_appuser_username ON appuser(username COLLATE NOCASE)")
    sql("CREATE UNIQUE INDEX ix_authsession_public_id ON authsession(public_id)")
    sql("CREATE INDEX ix_activitylog_code_time ON activitylog(event_code,created_at)")
    sql("CREATE INDEX ix_statement_due_date ON statement(due_date)")
    sql(
        "CREATE TABLE dashboard_revision (id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL)"
    )
    sql("INSERT INTO dashboard_revision VALUES (1, 0)")
    for table in ("statement", "monthpanel", "delayedmailignore", "cardclosure"):
        actions = ["INSERT", "DELETE"]
        if table in ("statement", "monthpanel"):
            actions.append("UPDATE")
        for action in actions:
            sql(
                f"CREATE TRIGGER dashboard_{table}_{action.lower()} AFTER {action} ON {table} "
                "BEGIN UPDATE dashboard_revision SET revision = revision + 1 WHERE id = 1; END"
            )
    _create_catalog(connection)
    _record_version(sql)


@lru_cache(maxsize=1)
def standalone_bank_catalog():
    from sqlalchemy import create_engine

    from app.persistence.bank_catalog import read_catalog

    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            _create_catalog(connection)
            return read_catalog(connection)
    finally:
        engine.dispose()


def _create_catalog(connection):
    from app.persistence.bank_catalog import (
        SEEDS,
        default_record,
        installation_data,
        store_bank,
    )

    sql = connection.exec_driver_sql
    sql("""CREATE TABLE banks (
        id INTEGER PRIMARY KEY, bank_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
        original_name TEXT NOT NULL, domain TEXT NOT NULL, logo TEXT NOT NULL,
        is_default BOOLEAN NOT NULL, is_active BOOLEAN NOT NULL, revision TEXT NOT NULL DEFAULT ''
    )""")
    sql("""CREATE TABLE bank_identifiers (
        id INTEGER PRIMARY KEY, bank_id INTEGER NOT NULL REFERENCES banks(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('identifier','previous')), value TEXT NOT NULL,
        is_default BOOLEAN NOT NULL DEFAULT 0, UNIQUE(bank_id, kind, value))""")
    for key in installation_data():
        store_bank(connection, key, default_record(key))
    sql("UPDATE bank_identifiers SET is_default=1")
    sql("UPDATE banks SET revision=lower(hex(randomblob(16)))")
    sql("""CREATE TABLE shared_card_brands (name TEXT PRIMARY KEY NOT NULL)""")
    sql("""CREATE TABLE shared_card_brand_aliases (
        brand TEXT NOT NULL REFERENCES shared_card_brands(name) ON DELETE CASCADE,
        value TEXT PRIMARY KEY NOT NULL)""")
    sql("""CREATE TABLE shared_card_history (
        brand TEXT NOT NULL REFERENCES shared_card_brands(name) ON DELETE CASCADE,
        bank_key TEXT NOT NULL REFERENCES banks(bank_key) ON DELETE CASCADE,
        PRIMARY KEY(brand, bank_key))""")
    # executescript önce COMMIT yapar. Her komutu mevcut işlemde ayrı çalıştır.
    pending = ""
    for line in (SEEDS / "shared_card_brands.sql").read_text(encoding="utf8").splitlines(True):
        pending += line
        if sqlite3.complete_statement(pending):
            sql(pending)
            pending = ""
    if pending.strip() or not sql("SELECT 1 FROM shared_card_brands").first():
        raise ValueError("Ortak kart markaları yüklenemedi.")

    sql("""CREATE TABLE bank_identity_history (
        token TEXT PRIMARY KEY NOT NULL, bank_key TEXT NOT NULL)""")
