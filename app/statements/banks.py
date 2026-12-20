"""Merkezi banka tablosu. Anahtarlar kalıcıdır, takma adlar yalnızca girişte kullanılır."""
from contextlib import contextmanager
from contextvars import ContextVar
import re
import unicodedata

from app.persistence.bank_catalog import DEFAULTS, default_record, read_catalog

# Şema geçişleri ve hesap bağlamı dışındaki okuma işlemleri.
_BUILTINS = {key: default_record(key) for key in DEFAULTS}


def _fold(name):
    text = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i"))
    return "".join(c for c in text if c.isalnum())


# Önceki ekstrelerdeki kimlikleri koru. Yeni PDF tanıması yalnız hesap kurallarını kullanır.
_INDEX = {_fold(label): key for key, row in _BUILTINS.items()
          for label in (key, row["name"], *row["aliases"], *row["brands"])}

# Eski kart kimlikleri korunur. Bu eşlemeler otomatik tanıma listesine eklenmez.
_LEGACY = {
    "kuveytturk": "kuveyt-turk", "garantibbva": "garanti-bbva", "turkiyefinans": "turkiye-finans",
    "vakifkatilim": "vakif-katilim", "ziraatkatilim": "ziraat-katilim", "albarakaturk": "albaraka",
    "garanti": "garanti-bbva", "garantibankasi": "garanti-bbva", "ingbank": "ing",
}
_INDEX.update(_LEGACY)

_catalog = ContextVar("bank_catalog", default=None)


@contextmanager
def builtin_banks_only():
    # Şema geçişi sırasında aynı hesap veritabanını tekrar açma.
    token = _catalog.set(False)
    try:
        yield
    finally:
        _catalog.reset(token)


def bank_settings(*, refresh=False):
    from app.core.account_scope import current_account
    scope = current_account.get()
    cached = _catalog.get()
    if scope is None or cached is False:
        return _BUILTINS
    if not refresh and cached and cached[0] is scope:
        return cached[1]
    from app.persistence.database import account_session
    with account_session() as db:
        settings = read_catalog(db.connection())
    _catalog.set((scope, settings))
    return settings


def bank_names(*, include_inactive=False):
    return {k: row["name"] for k, row in bank_settings().items() if include_inactive or row["active"]}


def base_key(name):
    base = (name or "").partition(" (*")[0]
    token = _token(base)
    if not token or token in {"bilinmiyor", "bilinmeyen", "bilinmeyenbanka", "diger", "other"} or base.casefold().startswith("hata -"):
        return ""
    return _INDEX.get(token, token)


def bank_key(name):
    key = base_key(name)
    if not key:
        return key
    settings = bank_settings()
    if key in settings:
        return key
    for saved_key, row in settings.items():
        if key == base_key(row["name"]) or key in row["previous"]:
            return saved_key
    return key


def canonical_bank(name):
    return selectable_bank(name) or "Bilinmiyor"


_SHARED_CARDS = {
    "maximum": {"is-bankasi", "teb"},
    "worldcard": {"yapi-kredi", "vakifbank"},
    "world": {"yapi-kredi", "vakifbank"},
    "bonus": {"teb"},
}


def _token(name):
    return _fold(re.sub(r"\s+(?:T\.?\s*)?A\.?\s*[ŞS]\.?$", "", name.strip(), flags=re.I))


def _statement_bank_keys(text, index, domains):
    """Ekstre başlığı ve kurumsal iletişim satırları. İşlem açıklamalarını tarama."""
    issuers, shared = set(), set()
    for number, raw in enumerate((text or "").splitlines()):
        line = " ".join(raw.casefold().replace("i\u0307", "i").split())
        if not line:
            continue
        domain = re.fullmatch(r"(?:web(?: sitesi)?\s*[:：]\s*)?(?:https?://)?(?:www\.)?([a-z0-9.-]+)/?", line)
        if domain and domain[1] in domains:
            issuers.add(domains[domain[1]])
        title = re.match(r"^(.{2,48}?)\s+(?:t\.?\s*)?a\.?\s*[şso]\b", line)
        if title:
            key = _token(title[1])
            if key in index:
                issuers.add(index[key])
        if number >= 12 or len(line) > 120:
            continue
        # Bazı Type3 yazı tiplerinde Ö, # olarak çözülür.
        heading = re.split(r"\b(?:hesap [öo#]zeti|ekstresi|ekstre)\b", line, maxsplit=1)[0]
        heading = re.sub(r"^(?:banka(?: ad[iı])?|kart[ıi] veren banka)\s*:\s*", "", heading)
        heading = re.sub(r"\s+(?:kredi kart[ıi]|kart[ıi])\s*$", "", heading.strip())
        key = _token(heading)
        if key in index:
            issuers.add(index[key])
        elif key in _SHARED_CARDS:
            shared.add(key)
    return issuers, shared


def statement_bank(text, model_name, *, card_history=None):
    index, domains = {}, {}
    for key, row in bank_settings().items():
        if not row["active"]:
            continue
        for label in (key, row["name"], row["original_name"], *row["previous"], *row["aliases"], *row["brands"]):
            index[_token(label)] = key
        if row["official_domain"]:
            domains[row["official_domain"]] = key
    issuers, shared = _statement_bank_keys(text, index, domains)
    model_key = _token(model_name) if isinstance(model_name, str) else ""
    if model_key in index:
        issuers.add(index[model_key])
    elif model_key in _LEGACY:
        issuers.add(_LEGACY[model_key])
    if len(issuers) > 1:
        return "Bilinmiyor"
    # Ortak marka veya son dört hane tek başına banka kimliği değildir.
    if not issuers and len(shared) == 1 and card_history is not None:
        issuers = card_history()
    if len(issuers) != 1:
        return "Bilinmiyor"
    key = next(iter(issuers))
    if any(key not in _SHARED_CARDS[brand] for brand in shared):
        return "Bilinmiyor"
    return canonical_bank(key)


def owner_key(bank, card):
    return f"{bank_key(bank)}:{card}"


def selectable_bank(name):
    """Liste dışındaki kayıtlar için geçerli bir seçim üretme."""
    return bank_names().get(bank_key(name), "")
