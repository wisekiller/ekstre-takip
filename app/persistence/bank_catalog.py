"""Hesap kataloğu ve kurulumun başlangıç verisi."""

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
                "aliases": [],
                "brands": [],
            }
            for key, name, domain, logo in seed.execute("SELECT * FROM seed_bank")
        }
        for key, kind, value in seed.execute("SELECT * FROM seed_rule"):
            rows[key][{"alias": "aliases", "brand": "brands"}[kind]].append(value)
        return rows


class BankCatalog(dict):
    def __init__(self):
        super().__init__()
        self.shared = {}
        self.history = {}
        self.old_keys = {}
        self.identities = None
        self.recognition_index = None


def default_record(key):
    data = installation_data()[key]
    return {
        "name": data["name"],
        "original_name": data["name"],
        "builtin": True,
        "active": True,
        "logo": data["logo"],
        "official_domain": data["domain"],
        "previous": [],
        "identifiers": [*data["aliases"], *data["brands"]],
    }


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


def store_bank(connection, key, row):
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
    sql("DELETE FROM bank_identifiers WHERE bank_id=? AND is_default=0", (bank_id,))
    values = [
        (bank_id, kind, value)
        for kind, field in [("identifier", "identifiers"), ("previous", "previous")]
        for value in dict.fromkeys(row[field])
        if value not in row.get("fixed_" + field, ())
    ]
    if values:
        sql("INSERT INTO bank_identifiers (bank_id, kind, value) VALUES (?, ?, ?)", values)
