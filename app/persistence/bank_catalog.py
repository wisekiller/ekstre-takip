"""Hesap kataloğu ve eski şemaların başlangıç verisi."""

import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

SEEDS = Path(__file__).with_name("seeds")


@lru_cache(maxsize=1)
def installation_data():
    # Bu bağlantı hesap veritabanı değildir. executescript açık geçişi sonlandırmamalı.
    with closing(sqlite3.connect(":memory:")) as seed:
        seed.executescript((SEEDS / "banks.sql").read_text(encoding="utf8"))
        rows = {
            key: {
                "name": name,
                "domain": domain,
                "logo": logo,
                "old_domain": old,
                "aliases": [],
                "brands": [],
            }
            for key, name, domain, logo, old in seed.execute("SELECT * FROM seed_bank")
        }
        for key, kind, value in seed.execute("SELECT * FROM seed_rule"):
            rows[key][{"alias": "aliases", "brand": "brands"}[kind]].append(value)
        return rows, dict(seed.execute("SELECT token, bank_key FROM old_identity"))


class BankCatalog(dict):
    def __init__(self):
        super().__init__()
        self.shared = {}
        self.history = {}
        self.old_keys = {}
        self.identities = None
        self.recognition_index = None


def default_record(key):
    data = installation_data()[0][key]
    return {
        "name": data["name"],
        "original_name": data["name"],
        "builtin": True,
        "active": True,
        "logo": data["logo"],
        "official_domain": data["domain"],
        "previous": [],
        "aliases": list(data["aliases"]),
        "brands": list(data["brands"]),
    }


def bank_domain(key, row):
    """Eski katalog biçimlerinde bilerek boş bırakılan alanları da koru."""
    if "official_domain" in row:
        return row["official_domain"]
    seed = installation_data()[0].get(key, {})
    default = seed.get("domain", "")
    if "domains" in row:
        values = row["domains"]
        if not values:
            return ""
        secondary = seed.get("old_domain")
        return next((v for v in values if v not in (default, secondary)), default)
    return row.get("domain") or default


def read_catalog(connection):
    rows = connection.exec_driver_sql("""
        SELECT b.*, i.kind, i.value, i.is_default AS fixed FROM banks b
        LEFT JOIN bank_identifiers i ON i.bank_id = b.id ORDER BY b.id, i.id
    """)
    result = BankCatalog()
    sql = connection.exec_driver_sql
    result.shared = dict(sql("SELECT name, name FROM shared_card_brands").all())
    result.shared.update(sql("SELECT value, brand FROM shared_card_brand_aliases").all())
    for brand, key in sql("SELECT brand, bank_key FROM shared_card_history"):
        result.history.setdefault(brand, set()).add(key)
    result.old_keys = dict(sql("SELECT token, bank_key FROM bank_identity_history").all())
    for item in rows.mappings():
        key = item["bank_key"]
        if key not in result:
            result[key] = {
                "name": item["name"],
                "original_name": item["original_name"],
                "revision": item["revision"],
                "official_domain": item["domain"],
                "logo": item["logo"],
                "active": bool(item["is_active"]),
                "builtin": bool(item["is_default"]),
                "identifiers": [],
                "previous": [],
                "fixed_identifiers": [],
            }
        if item["kind"]:
            field = "previous" if item["kind"] == "previous" else "identifiers"
            result[key][field].append(item["value"])
            if item["fixed"] and field != "previous":
                result[key]["fixed_" + field].append(item["value"])
    return result


def store_bank(connection, key, row, *, initial=False):
    sql = connection.exec_driver_sql
    sql(
        """
        INSERT INTO banks (bank_key, name, original_name, domain, logo, is_default, is_active)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(bank_key) DO UPDATE SET name=excluded.name, domain=excluded.domain,
            logo=excluded.logo, is_active=excluded.is_active
    """,
        (
            key,
            row["name"],
            row["original_name"],
            row["official_domain"],
            row["logo"],
            row["builtin"],
            row["active"],
        ),
    )
    bank_id = sql("SELECT id FROM banks WHERE bank_key=?", (key,)).scalar_one()
    if not initial:
        sql("DELETE FROM bank_identifiers WHERE bank_id=? AND is_default=0", (bank_id,))
    fields = (
        [("alias", "aliases"), ("brand", "brands")] if initial else [("identifier", "identifiers")]
    )
    values = [
        (bank_id, kind, value)
        for kind, field in [*fields, ("previous", "previous")]
        for value in dict.fromkeys(row[field])
        if value not in row.get("fixed_" + field, ())
    ]
    if values:
        sql("INSERT INTO bank_identifiers (bank_id, kind, value) VALUES (?, ?, ?)", values)


def import_legacy_catalog(connection):
    raw = connection.exec_driver_sql(
        "SELECT value FROM appsetting WHERE key='bank_catalog'"
    ).scalar_one_or_none()
    old = json.loads(raw) if raw is not None else {}
    if not isinstance(old, dict):
        raise TypeError("Eski banka ayarları okunamadı.")
    defaults, _ = installation_data()
    for key in dict.fromkeys([*defaults, *old]):
        saved = old.get(key, {})
        if not isinstance(saved, dict) or any(
            not isinstance(saved.get(field, []), list)
            for field in ("aliases", "brands", "previous", "domains")
        ):
            raise ValueError("Eski banka tanımları okunamadı.")
        if key in defaults:
            row = default_record(key)
        else:
            row = {
                "builtin": False,
                "logo": "",
                "original_name": saved.get("original_name", saved["name"]),
                "name": saved["name"],
                "aliases": [],
                "brands": [],
            }
        row.update(
            name=saved.get("name", row["name"]),
            active=saved.get("active", True),
            previous=saved.get("previous", []),
            official_domain=bank_domain(key, saved),
        )
        for field in ("aliases", "brands"):
            row[field].extend(saved.get(field, []))
        store_bank(connection, key, row, initial=True)
