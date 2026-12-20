"""Dosya adı yalnızca sunum içindir. Belge kimliği her zaman hesap ve kayıt ID'sidir."""
from collections import Counter
from pathlib import PurePosixPath
import re
from unicodedata import normalize

from app.statements.banks import owner_key
from app.statements.validation import normalize_bank_name, statement_needs_review


MONTHS = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()


def _clean(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", normalize("NFC", value))
    return " ".join(value.split()).strip(" .")


def upload_name(original):
    name = _clean(original.replace("\\", "/").split("/")[-1])
    if len(name.encode("utf-8")) > 245:
        name = name.encode("utf-8")[:238].decode("utf-8", "ignore").rstrip(". ") + ".pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\.", name, re.I):
        name = "_" + name
    return name if name != ".pdf" else "ekstre.pdf"


def name_key(path):
    return normalize("NFC", str(path).replace("\\", "/")).casefold()


def alternatives(target, row):
    """Başka bir belgenin ayırdığı yola yazma."""
    yield target
    stem = target[:-4]
    if row.card_last_4 and row.card_last_4.isascii() and row.card_last_4.isdigit():
        if not stem.endswith(f" [{row.card_last_4}]"):
            stem += f" [{row.card_last_4}]"
            yield stem + ".pdf"
    yield f"{stem} [{row.id}].pdf"


def archive_names(rows, owners):
    """Çakışmada iki adı da genişlet. Aynı kartın iki kesimi için kayıt ID'sini ekle."""
    stems = {}
    for row in rows:
        if statement_needs_review(row):
            continue
        year, month = row.statement_date[:7].split("-")
        bank = _clean(normalize_bank_name(row.bank_name).partition(" (*")[0])
        owner = _clean(owners.get(owner_key(row.bank_name, row.card_last_4), ""))
        stem = f"{bank} {MONTHS[int(month)-1]} {year} Ekstresi"
        if owner:
            stem += f" ({owner})"
        if len(stem.encode("utf-8")) > 212:
            stem = stem.encode("utf-8")[:208].decode("utf-8", "ignore").rstrip() + "…"
        stems[row.id] = str(PurePosixPath(year, month, stem))
    for suffix in ("card_last_4", "id"):
        counts = Counter(map(name_key, stems.values()))
        for row in rows:
            stem = stems.get(row.id)
            if stem and counts[name_key(stem)] > 1:
                stems[row.id] += f" [{_clean(str(getattr(row, suffix)))}]"
    return {key: stem + ".pdf" for key, stem in stems.items()}
