"""Hesap veritabanındaki banka kayıtları ve ilk kurulum değerleri."""
import json

# İlk kurulum ve eski şemaların aktarımı için başlangıç verisi.
DEFAULTS = {
    "akbank": {
        "name": "Akbank", "domain": "akbank.com", "logo": "akbank",
        "aliases": ["Akbank T.A.Ş."],
        "brands": ["Akbank Axess", "Axess", "Axess Platinum", "Axess Gold", "Axess Classic", "Wings"],
    },
    "halkbank": {
        "name": "Halkbank", "domain": "halkbank.com.tr", "logo": "halkbank",
        "aliases": ["Halk Bankası", "Türkiye Halk Bankası"],
        "brands": ["Paraf", "Paraf Gold", "Paraf Platinum"],
    },
    "is-bankasi": {
        "name": "İş Bankası", "domain": "isbank.com.tr", "logo": "isbank",
        "aliases": ["Türkiye İş Bankası", "İşbank", "İş Bank"],
        "brands": [],
    },
    "qnb": {
        "name": "QNB", "domain": "qnb.com.tr", "logo": "qnb",
        "aliases": ["ONB", "ONB Bank", "ONB Banka", "ONB Bankası", "QNB Bank", "QNB Bankası", "QNB Finansbank", "Finansbank", "QNB Türkiye"],
        "brands": ["CardFinans"],
    },
    "teb": {
        "name": "TEB", "domain": "teb.com.tr", "logo": "teb",
        "aliases": ["TEB Bank", "TEB Bankası", "CEPTETEB", "CEPTETEB Bank", "CEPTETEB Bankası", "Türk Ekonomi Bankası"],
        "brands": ["TEB Bonus", "TEB Maximum"],
    },
    "vakifbank": {
        "name": "VakıfBank", "domain": "vakifbank.com.tr", "logo": "vakifbank",
        "aliases": ["Vakıf Bankası", "Türkiye Vakıflar Bankası"],
        "brands": ["VakıfBank Worldcard"],
    },
    "yapi-kredi": {
        "name": "Yapı Kredi", "domain": "yapikredi.com.tr", "logo": "yapikredi",
        "aliases": ["Yapı ve Kredi Bankası", "Yapı Kredi Bankası"],
        "brands": ["Yapı Kredi Worldcard"],
    },
    "ziraat-bankasi": {
        "name": "Ziraat Bankası", "domain": "ziraatbank.com.tr", "logo": "ziraatbank",
        "aliases": ["Ziraat", "T.C. Ziraat Bankası", "Ziraat Bank", "Ziraatbank"],
        "brands": ["Bankkart", "Bankkart Combo"],
    },
}
_KINDS = {"alias": "aliases", "brand": "brands", "previous": "previous"}


def default_record(key):
    data = DEFAULTS[key]
    return dict(name=data["name"], original_name=data["name"], builtin=True, active=True,
                logo=data["logo"], official_domain=data["domain"], previous=[],
                aliases=list(data["aliases"]), brands=list(data["brands"]))


def bank_domain(key, row):
    """Eski katalog biçimlerinde bilerek boş bırakılan alanları da koru."""
    if "official_domain" in row:
        return row["official_domain"]
    default = DEFAULTS.get(key, {}).get("domain", "")
    if "domains" in row:
        values = row["domains"]
        if not values:
            return ""
        secondary = {"qnb": "qnbfinansbank.com", "teb": "cepteteb.com.tr"}.get(key)
        return next((v for v in values if v not in (default, secondary)), default)
    return row.get("domain") or default


def read_catalog(connection):
    rows = connection.exec_driver_sql("""
        SELECT b.*, i.kind, i.value, i.is_default AS fixed FROM banks b
        LEFT JOIN bank_identifiers i ON i.bank_id = b.id ORDER BY b.id, i.id
    """)
    result = {}
    for item in rows.mappings():
        key = item["bank_key"]
        if key not in result:
            result[key] = dict(name=item["name"], original_name=item["original_name"],
                               official_domain=item["domain"], logo=item["logo"],
                               active=bool(item["is_active"]), builtin=bool(item["is_default"]),
                               aliases=[], brands=[], previous=[], fixed_aliases=[], fixed_brands=[])
        if item["kind"]:
            field = _KINDS[item["kind"]]
            result[key][field].append(item["value"])
            if item["fixed"] and field != "previous":
                result[key]["fixed_" + field].append(item["value"])
    return result


def store_bank(connection, key, row, *, initial=False):
    sql = connection.exec_driver_sql
    sql("""
        INSERT INTO banks (bank_key, name, original_name, domain, logo, is_default, is_active)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(bank_key) DO UPDATE SET name=excluded.name, domain=excluded.domain,
            logo=excluded.logo, is_active=excluded.is_active
    """, (key, row["name"], row["original_name"], row["official_domain"], row["logo"],
          row["builtin"], row["active"]))
    bank_id = sql("SELECT id FROM banks WHERE bank_key=?", (key,)).scalar_one()
    if not initial:
        sql("DELETE FROM bank_identifiers WHERE bank_id=? AND is_default=0", (bank_id,))
    values = [(bank_id, kind, value) for kind, field in _KINDS.items()
              for value in dict.fromkeys(row[field]) if value not in row.get("fixed_" + field, ())]
    if values:
        sql("INSERT INTO bank_identifiers (bank_id, kind, value) VALUES (?, ?, ?)", values)


def import_legacy_catalog(connection):
    raw = connection.exec_driver_sql("SELECT value FROM appsetting WHERE key='bank_catalog'").scalar_one_or_none()
    old = json.loads(raw) if raw is not None else {}
    if not isinstance(old, dict):
        raise ValueError("Eski banka ayarları okunamadı.")
    for key in dict.fromkeys([*DEFAULTS, *old]):
        saved = old.get(key, {})
        if not isinstance(saved, dict) or any(
            not isinstance(saved.get(field, []), list) for field in ("aliases", "brands", "previous", "domains")
        ):
            raise ValueError("Eski banka tanımları okunamadı.")
        if key in DEFAULTS:
            row = default_record(key)
        else:
            row = dict(builtin=False, logo="", original_name=saved.get("original_name", saved["name"]),
                       name=saved["name"], aliases=[], brands=[])
        row.update(name=saved.get("name", row["name"]), active=saved.get("active", True),
                   previous=saved.get("previous", []), official_domain=bank_domain(key, saved))
        for field in ("aliases", "brands"):
            row[field].extend(saved.get(field, []))
        store_bank(connection, key, row, initial=True)
