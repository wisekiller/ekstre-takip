import hashlib
import json
import re
import unicodedata
from datetime import UTC, date
from decimal import Decimal
from functools import lru_cache

from app.core.account_scope import current_account
from app.core.config import TURKEY_TIMEZONE
from app.statements.banks import bank_key, bank_settings, owner_key, statement_bank
from app.statements.money import as_tl, to_kurus


def lower_tr(value):
    return value.replace("I", "ı").replace("İ", "i").lower()


def bank_order(value):
    name = lower_tr(bank_identity(value)[0])
    # Türkçe harfleri temel harften hemen sonra, sayıları doğal sırada tut.
    name = name.translate(str.maketrans({"ç": "c~", "ğ": "g~", "i": "i~", "ı": "i",
                                        "ö": "o~", "ş": "s~", "ü": "u~"}))
    return re.sub(r"[0-9]+", lambda m: m[0].zfill(20), name)


def record_text(record_id, bank, card, date):
    period = format_period(date) if is_valid_iso_date(date) else "Dönem bilinmiyor"
    return lower_tr(f"{record_id} {bank_identity(bank)[0]} {card or '-'} {period}")


@lru_cache(maxsize=512)
def statement_period(value):
    return value[:7] if is_valid_iso_date(value) else None

CREDIT_WARNING = "Eksi Bakiye Tespit Edildi. Tutarı Onaylayın."


def _balance_sign(label, before, after):
    """Yalnız tutara bağlı işareti kullan. Sonraki alanın ayırıcısı eksi sayılmaz."""
    if before.count("-") > 1:
        return None
    if label.startswith("alacak") or "alacak" in before or "-" in before:
        return -1
    if before.count("(") > before.count(")"):
        return -1 if re.match(r"^(?:tl|try|₺|turk lirasi|lira)?\s*\)", after) else None
    if re.match(r"^-\s*(?:tl\b|try\b|₺|turk lirasi\b|lira\b|$)", after):
        return -1
    if re.match(
        r"^(?:tl\b|try\b|₺|turk lirasi\b|lira\b)?\s*(?:\(?alacak\b(?!\s+faizi\b)|-$)", after
    ):
        return -1
    return 1


def _debt_lines(text):
    lines = []
    for raw in text.replace("−", "-").replace("–", "-").splitlines():
        line = _plain_line(raw)
        if not line or re.fullmatch(r"(?:sayfa\s*:?\s*)?\d+\s*/\s*\d+|sayfa\s*:?\s*\d+", line):
            continue
        if (
            lines
            and re.search(r"\b(?:donem|hesap ozeti|ekstre)$", lines[-1])
            and re.match(r"borcu(?:nuz)?\b", line)
        ):
            lines[-1] += " " + line
        else:
            lines.append(line)
    return lines


def _debt_tail(lines, i, matches, n, amount_prefix):
    line, match = lines[i], matches[n]
    tail = line[match.end() : matches[n + 1].start() if n + 1 < len(matches) else None]
    for following in lines[i + 1 : i + 3]:
        if not re.fullmatch(amount_prefix, tail):
            break
        tail += " " + following
    if n + 1 == len(matches) and i + 1 < len(lines) and lines[i + 1] in {"alacak", "(alacak)"}:
        tail += " " + lines[i + 1]
    return tail


def _is_tl_amount(before, after, lines, i):
    suffix = after.lstrip("-) ").strip()
    unit = re.match(r"(?:[a-z]+|[€$£₺])", suffix)
    context = before + " " + (unit.group() if unit else "")
    if re.search(r"\b(?:usd|eur|gbp|dolar|euro)\b|[$€£]", context):
        return False
    if re.search(r"\b(?:tl|try|lira)\b|₺", context) or suffix.startswith("turk lirasi"):
        return True
    # Yalnız açık TL bölüm başlığı etiketsiz bir tutarı doğrulayabilir.
    return bool(
        not unit
        and i
        and re.fullmatch(r"(?:para birimi\s*:?\s*)?(?:tl|try|turk lirasi|₺)", lines[i - 1])
    )


def _debt_result(candidates, current, found):
    if current:
        candidates = [c for c in candidates if c["priority"]]
    values = {candidate["amount"] for candidate in candidates}
    # Banka ödenecek borcu sıfır, alacak bakiyesini ayrı gösterebilir.
    if len(values) == 2 and min(values) < 0 and max(values) == 0:
        values.remove(0)
    if len(values) != 1:
        return None, candidates, found
    return values.pop(), candidates, False


def extract_labeled_total_debt_details(text: str | None):
    """Güncel dönem borcu adayını, dayanağını ve belirsizlik durumunu döndür."""
    if not text:
        return None, [], False
    currency_token = r"(?:(?:tl|try|turk lirasi|lira|usd|dolar|eur|euro)\b|[$€₺])"
    amount_prefix = rf"\s*[:=]?\s*(?:(?:-|alacak\b)\s*)?(?:\(?\s*{currency_token}\s*\)?\s*[.:=]?\s*)?(?:[-(]\s*)?"
    amount_pattern = re.compile(
        rf"^{amount_prefix}"
        r"(?P<amount>"
        r"(?:\d{1,3}(?:(?:\s*,\s*|\s+)\d{3})+|\d+)\s*\.\s*\d{2}"
        r"|(?:\d{1,3}(?:(?:\s*\.\s*|\s+)\d{3})+|\d+)\s*,\s*\d{2}"
        r")(?![\d.,]|\s+\d)"
    )
    labels = re.compile(
        r"\b(hesap bakiyesi|alacak bakiyesi|donem borcu(?:nuz)?|hesap ozeti borcu(?:nuz)?|ekstre borcu(?:nuz)?)\b"
    )
    # Tablo satırı bölündüğünde "Önceki Dönem" ile "Ekstre Borcu" arasına
    # tarih ve yan sütundaki tutarın tamamı ya da ilk kısmı girebilir.
    prior = re.compile(
        r"\b(?:(?:bir )?onceki|gecen|devreden)(?: donem)?\s*[:\-]?\s*"
        r"(?:\(?\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\)?"
        r"(?:\s+[:=]?\s*[-+]?\d{1,9}(?:[.,]\d{3}){0,3}[.,]\d{0,2}(?:\s*tl)?)?)?$"
    )
    lines = _debt_lines(text)
    candidates = []
    found = current = False
    for i, line in enumerate(lines):
        matches = list(labels.finditer(line))
        for n, match in enumerate(matches):
            found = True
            prefix = line[: match.start()].strip()
            if prior.search(prefix) or (not prefix and i and prior.search(lines[i - 1])):
                continue
            credit_label = match.group() == "alacak bakiyesi"
            specific = match.group().startswith(("donem", "hesap ozeti", "ekstre"))
            tail = _debt_tail(lines, i, matches, n, amount_prefix)
            number = amount_pattern.match(tail)
            if not number:
                continue
            before, after = tail[: number.start("amount")], tail[number.end("amount") :].strip()
            if not _is_tl_amount(before, after, lines, i):
                continue
            digits = re.sub(r"\D", "", number.group("amount"))
            sign = _balance_sign(match.group(), before, after)
            amount = as_tl(sign * int(digits)) if sign and len(digits) <= 19 else None
            if amount is None or not is_valid_total_debt(amount):
                return None, candidates, True
            if credit_label and not amount:
                continue
            # Etiket tek başına doğrulanmış bir hesap bakiyesini geçersiz kılmaz.
            current |= specific
            # Açık eksi işaretini genel hesap bakiyesinde de koru.
            candidates.append(
                {"amount": amount, "currency": "TRY", "priority": int(specific or amount < 0)}
            )
    return _debt_result(candidates, current, found)


def extract_labeled_total_debt(text: str | None) -> Decimal | None:
    """PDF’de açıkça belirtilen güncel dönem borcunu döndür."""
    amount, _, ambiguous = extract_labeled_total_debt_details(text)
    return None if ambiguous else amount


def extract_labeled_card_last4(text: str | None) -> str:
    """Etiketli kart numarasının son dört hanesini döndür."""
    return extract_labeled_card_last4_details(text)[0]


def extract_labeled_card_last4_details(text: str | None) -> tuple[str, bool]:
    """Kartın son dört hanesini ve etiket bulunmasına rağmen okunamadığını döndür."""
    lines = [
        "".join(
            char
            for char in unicodedata.normalize("NFKD", line.casefold())
            if not unicodedata.combining(char)
        ).replace("ı", "i")
        for line in (text or "").splitlines()
    ]
    number_pattern = r"[0-9*x•●#]+(?:[ \t-]+[0-9*x•●#]+)*"
    saw_card_field = False
    for index, line in enumerate(lines):
        label = re.search(r"\bkart(?:in)?\s+(?:numarasi\b|no\b\.?)\s*[:\-]?\s*", line)
        if not label:
            continue
        saw_card_field = True
        if re.search(r"\b(?:sanal|ek)\s+kart\b", line):
            continue
        match = re.match(number_pattern, line[label.end() :])
        number = re.sub(r"[ \t-]", "", match[0]) if match else ""
        masked = re.search(r"[*x•●#]{2,}([0-9]{4})$", number)
        if masked:
            return masked[1], False
        if re.fullmatch(r"(?:[0-9]{4}|[0-9]{13,19})", number):
            return number[-4:], False
        if index + 1 >= len(lines):
            continue

        # Satır ikiye bölündüyse devamında yalnızca numara bulunmasını bekle.
        continuation = lines[index + 1].strip()
        if re.search(r"[*x•●#]{2,}$", number) and re.fullmatch(r"[0-9]{4}", continuation):
            return continuation, False
        if not number and re.fullmatch(number_pattern, continuation):
            continuation_number = re.sub(r"[ \t-]", "", continuation)
            masked = re.search(r"[*x•●#]{2,}([0-9]{4})$", continuation_number)
            if masked:
                return masked[1], False
    return "", saw_card_field


def normalize_bank_name(bank_name: str) -> str:
    base, sep, card = bank_name.partition(" (*")
    key = bank_key(base)
    settings = bank_settings()
    if key in settings:
        return settings[key]["name"] + sep + card
    return bank_name


def bank_identity(bank_name: str | None) -> tuple[str, str]:
    name = normalize_bank_name(bank_name or "").partition(" (*")[0].strip()
    return name or "-", bank_key(name) or re.sub(r"[^a-z0-9-]", "", name.casefold())


def card_owner_name(bank_name, card, owners):
    if not card:
        return ""
    actor = current_account.get()
    return owners.get(owner_key(bank_name, card)) or (actor.username if actor else "")


def card_label_and_owner(bank_name, card, owners=None):
    from app.persistence.card_owners import active_card_owners

    if not card:
        return normalize_bank_name(bank_name or "Bilinmiyor"), ""
    base = bank_identity(bank_name)[0]
    owner = card_owner_name(bank_name, card, active_card_owners() if owners is None else owners)
    return f"{base} (*{card}{' ' + owner if owner else ''})", owner


def card_label(bank_name, card, owners=None):
    return card_label_and_owner(bank_name, card, owners)[0]


def format_card_display_name(bank_name: str, card_last_4: str | None = None) -> str:
    bank_name = normalize_bank_name(bank_name or "Bilinmiyor")
    if not card_last_4:
        return bank_name
    # Numara ayrı alanda, sahip adı hesap veritabanında saklanır.
    return bank_name.partition(" (*")[0]


def bank_name_is_unknown(bank_name: str | None) -> bool:
    base_name = (bank_name or "").partition(" (*")[0].strip().casefold()
    return bool(re.match(r"hata\s*-", base_name)) or base_name in {
        "", "bilinmiyor", "bilinmeyen", "bilinmeyen banka", "okunamayan ekstre", "sorunlu ekstre",
    }


def format_money(value) -> str:
    if value is None:
        return "Bilinmiyor"
    return f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".") + " TL"


MONTH_NAMES = {
    f"{n:02d}": name
    for n, name in enumerate(
        [
            "Ocak",
            "Şubat",
            "Mart",
            "Nisan",
            "Mayıs",
            "Haziran",
            "Temmuz",
            "Ağustos",
            "Eylül",
            "Ekim",
            "Kasım",
            "Aralık",
        ],
        1,
    )
}


def _display_date(value):
    try:
        if not value:
            return None
        text = str(value)[:10]
        if not re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
            return None
        return date(*map(int, text.split("-")))
    except (ValueError, TypeError):
        return None


def format_date_display(value) -> str:
    parsed = _display_date(value)
    return parsed.strftime("%d/%m/%Y") if parsed else "-"


def format_period(iso_date):
    return f"{MONTH_NAMES[iso_date[5:7]]} {int(iso_date[:4])}"


def format_date_long(value) -> str:
    parsed = _display_date(value)
    return f"{parsed.day} {format_period(parsed.isoformat())}" if parsed else "-"


def format_datetime_display(value) -> str:
    if not value:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(TURKEY_TIMEZONE).strftime("%d/%m/%Y %H:%M")


def safe_json_list(value):
    try:
        result = json.loads(value or "[]")
        return result if isinstance(result, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def safe_json_dict(value):
    try:
        result = json.loads(value or "{}")
        return result if isinstance(result, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def normalize_last4(raw: str) -> str:
    if not raw:
        return ""
    digits = "".join(character for character in raw if character.isdigit())
    return digits[-4:] if len(digits) >= 4 else digits


def statement_deduplication_key(card_last_4, bank_name, statement_date, total_debt):
    if not statement_date or not card_last_4 or not bank_key(bank_name) or total_debt is None:
        return None
    identity = owner_key(bank_name, card_last_4)
    return hashlib.sha256(
        f"{identity}|{statement_date}|{to_kurus(total_debt)}".encode()
    ).hexdigest()


def is_valid_iso_date(value) -> bool:
    return isinstance(value, str) and len(value) == 10 and _display_date(value) is not None


def is_valid_total_debt(amount) -> bool:
    if type(amount) not in (int, float, Decimal):
        return False
    try:
        return to_kurus(amount) is not None
    except ValueError:
        return False


DATE_LABELS = {
    "statement_date": r"(?:hesap|ekstre) kesim tarihi",
    "due_date": r"son odeme (?:tarihi|gunu)",
    "next_statement_date": r"(?:bir sonraki|sonraki|gelecek) (?:hesap |ekstre )?kesim tarihi",
}
_EXTRA_LABELS = {
    "statement_date": r"(?:hesap ozeti tarihi|hesap kesim gunu)",
    "due_date": r"(?:odeme(?:niz)? icin son (?:gun|tarih)|son odeme icin son gun)",
    "next_statement_date": r"(?:bir sonraki|sonraki|gelecek) hesap ozeti tarihi",
    "bank_name": r"(?:ekstreyi duzenleyen banka|karti veren kurulus|kartin bankasi)",
    "card_last_4_digits": r"(?:asil kart no|ana kart numarasi|kartinizin numarasi)",
    "total_debt": r"(?:bu donemin toplam borcu|guncel donem borc tutari)",
}


def _plain_line(line):
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize("NFKD", line.casefold())
            if not unicodedata.combining(c)
        )
        .replace("ı", "i")
        .split()
    )


def _summary_lines(text):
    previous = ""
    for raw in text.splitlines():
        if not raw.strip():
            continue
        if len(raw) > 160:
            previous = ""
            continue
        line = _plain_line(raw)
        if not re.fullmatch(
            r"(?:bir )?(?:onceki|gecen) (?:donem|ekstre|hesap ozeti)\s*:?", previous
        ):
            yield raw, line
        previous = line


def recovery_excerpt(sources, fields):
    """İkinci isteğe tüm hareketleri veya geçmiş ekstreleri ekleme."""
    hints = {
        "statement_date": r"kesim|hesap ozeti",
        "next_statement_date": r"kesim|sonraki|gelecek",
        "due_date": r"odeme|vade",
        "card_last_4_digits": r"kart",
        "bank_name": r"banka|kurulus|duzenleyen",
        "total_debt": r"borc|bakiye",
    }
    pattern = re.compile("|".join(hints[k] for k in fields))
    return "\n".join(
        dict.fromkeys(
            line
            for source in sources
            for line, plain in _summary_lines(source)
            if pattern.search(plain) and not re.match(r"^\s*\d{1,2}[./-]\d{1,2}", line)
        )
    )


def _read_date(value):
    if is_valid_iso_date(value):
        return value
    if re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", value):
        try:
            day, month, year = map(int, re.split(r"[./-]", value))
            return date(year, month, day).isoformat()
        except ValueError:
            pass
    return None


def labeled_dates(text):
    dates = {field: set() for field in DATE_LABELS}
    for _, line in _summary_lines(text):
        for field, label in DATE_LABELS.items():
            match = re.fullmatch(rf"{label}\s*[:=-]?\s*([0-9./-]+)", line)
            if match and (value := _read_date(match[1])):
                dates[field].add(value)
    return dates


def verified_evidence(text, fields, evidence):
    """Ek etiketlerde modelin seçtiği tam satır ve tek bir doğrulanabilir değer gerekir."""
    values = {}
    lines = {s for s in text.splitlines() if 0 < len(s) <= 160}
    for field in fields:
        proof = evidence.get(field)
        if not isinstance(proof, str) or proof not in lines:
            continue
        candidates = {}
        for line in lines:
            match = re.fullmatch(rf"{_EXTRA_LABELS[field]}\s*[:=]?\s*(.+)", _plain_line(line))
            if not match:
                continue
            raw = match[1]
            if field in DATE_LABELS:
                value = _read_date(raw)
            elif field == "bank_name":
                value = statement_bank("", raw)
            elif field == "card_last_4_digits":
                value = extract_labeled_card_last4("Kart No: " + raw)
            else:
                value = extract_labeled_total_debt("Dönem Borcu: " + raw)
            candidates[line] = value
        if proof in candidates and len(set(candidates.values())) == 1:
            value = candidates[proof]
            if value is not None and value not in ("", "Bilinmiyor"):
                values[field] = value
    return values


def extraction_warning_list(
    extracted: dict, bank_name: str, card_last_4: str, *, manually_reviewed=False
):
    warnings = []
    if bank_name_is_unknown(bank_name):
        warnings.append("Banka adı")
    if len(card_last_4) != 4:
        warnings.append("Kartın son 4 hanesi")
    dates = []
    for field, label in (
        ("statement_date", "Hesap kesim tarihi"),
        ("due_date", "Son ödeme tarihi"),
        ("next_statement_date", "Sonraki hesap kesim tarihi"),
    ):
        value = extracted.get(field)
        if is_valid_iso_date(value):
            dates.append(value)
        else:
            warnings.append(label)
    if len(dates) == 3 and not dates[0] <= dates[1] <= dates[2]:
        warnings.append("Tarih sıralaması")
    total_debt = extracted.get("total_debt")
    if not is_valid_total_debt(total_debt):
        warnings.append(
            "Borç tutarı doğrulanamadı" if extracted.get("total_debt_ambiguous") else "Toplam borç"
        )
    elif total_debt < 0 and not manually_reviewed:
        warnings.append(CREDIT_WARNING)
    return warnings


def statement_warning_list(statement):
    stored = safe_json_list(statement.extraction_warnings)
    current = extraction_warning_list(
        {
            "statement_date": statement.statement_date,
            "due_date": statement.due_date,
            "next_statement_date": statement.next_statement_date,
            "total_debt": as_tl(statement.total_debt_kurus),
        },
        statement.bank_name.split(" (*", 1)[0] if statement.bank_name else "Bilinmiyor",
        statement.card_last_4 or "",
        manually_reviewed=getattr(statement, "manually_reviewed", False),
    )
    return list(dict.fromkeys(stored + current))


def statement_needs_review(statement):
    return bank_name_is_unknown(statement.bank_name) or bool(statement_warning_list(statement))
