"""Merkezi banka tablosu. Anahtarlar kalıcıdır, takma adlar yalnızca girişte kullanılır."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import re
import unicodedata

from app.persistence.bank_catalog import installation_data, read_catalog


def _fold(name):
    text = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i"))
    return "".join(c for c in text if c.isalnum())


_catalog = ContextVar("bank_catalog", default=None)


@lru_cache(maxsize=1)
def _standalone_catalog():
    """Hesapsız PDF denetimi için yalıtılmış, boş bir SQLite kurulumu."""
    from sqlalchemy import create_engine
    from app.persistence.migrations import _migrate_28, _migrate_29, _migrate_30, _migrate_31

    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            sql = connection.exec_driver_sql
            sql("CREATE TABLE schema_migration(version INTEGER PRIMARY KEY, applied_at TEXT)")
            sql("CREATE TABLE appsetting(key TEXT, value TEXT)")
            _migrate_28(connection)
            _migrate_29(connection)
            _migrate_30(connection, fresh=True)
            _migrate_31(connection)
            return read_catalog(connection)
    finally:
        engine.dispose()


@contextmanager
def migration_bank_catalog():
    # Şema 24–25 sırasında hesap bağlantısını yeniden açma.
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
        return _standalone_catalog()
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
    return token


def bank_key(name):
    token = base_key(name)
    if not token:
        return ""
    settings = bank_settings()
    if _catalog.get() is False:
        token = installation_data()[1].get(token, token)
    if token in settings.old_keys:
        return settings.old_keys[token]
    if token in settings:
        return token
    if settings.identities is None:
        identities = {}
        for key, row in settings.items():
            for label in (key, row["name"], row["original_name"], *row["previous"], *row["identifiers"]):
                identities.setdefault(base_key(label), key)
        settings.identities = identities
    return settings.identities.get(token, token)


def canonical_bank(name):
    return selectable_bank(name) or "Bilinmiyor"


def _token(name):
    return _fold(re.sub(r"\s+(?:T\.?\s*)?A\.?\s*[ŞS]\.?$", "", name.strip(), flags=re.I))


def shared_tokens(settings):
    items = ((_token(label), brand) for label, brand in settings.shared.items())
    return dict(sorted(items, key=lambda pair: -len(pair[0])))


def brand_parts(token, brands):
    """Tam adla ortak marka ekini ayır. Tüm yazımlar aynı marka adına bağlanır."""
    for suffix, brand in brands.items():
        if token.endswith(suffix):
            return token[:-len(suffix)], brand
    return token, None


def _match(label, index, brands, issuers, shared):
    token = _token(label)
    prefix, brand = brand_parts(token, brands)
    if brand and not prefix:
        shared.add(brand)
        return
    issuers.update(index.get((prefix, brand), ()))
    if brand:
        # Açık banka adı, aynı satırdaki ortak marka ile de geçerlidir.
        issuers.update(index.get((prefix, None), ()))


def _statement_bank_keys(text, index, domains, brands):
    """Ekstre başlığı ve kurumsal iletişim satırları. İşlem açıklamalarını tarama."""
    issuers, shared = set(), set()
    for number, raw in enumerate((text or "").splitlines()):
        line = " ".join(raw.casefold().replace("i\u0307", "i").split())
        if not line:
            continue
        domain = re.fullmatch(r"(?:web(?: sitesi)?\s*[:：]\s*)?(?:https?://)?(?:www\.)?([a-z0-9.-]+)/?", line)
        if domain and domain[1] in domains:
            issuers.update(domains[domain[1]])
        title = re.match(r"^(.{2,48}?)\s+(?:t\.?\s*)?a\.?\s*[şso]\b", line)
        if title:
            _match(title[1], index, brands, issuers, shared)
        if number >= 12 or len(line) > 120:
            continue
        # Bazı Type3 yazı tiplerinde Ö, # olarak çözülür.
        heading = re.split(r"\b(?:hesap [öo#]zeti|ekstresi|ekstre)\b", line, maxsplit=1)[0]
        heading = re.sub(r"^(?:banka(?: ad[iı])?|kart[ıi] veren banka)\s*:\s*", "", heading)
        heading = re.sub(r"\s+(?:kredi kart[ıi]|kart[ıi])\s*$", "", heading.strip())
        _match(heading, index, brands, issuers, shared)
    return issuers, shared


def statement_bank(text, model_name, *, card_history=None):
    settings = bank_settings()
    brands = shared_tokens(settings)
    index, names, domains = {}, {}, {}
    eligible = {brand: set(keys) for brand, keys in settings.history.items()}
    for key, row in settings.items():
        if not row["active"]:
            continue
        for label in (key, row["name"], row["original_name"], *row["previous"], *row["identifiers"]):
            prefix, brand = brand_parts(_token(label), brands)
            index.setdefault((prefix, brand), set()).add(key)
            if label in (row["name"], row["original_name"]):
                names.setdefault((prefix, brand), set()).add(key)
            if brand and prefix and label in row["identifiers"]:
                eligible.setdefault(brand, set()).add(key)
        if row["official_domain"]:
            domains.setdefault(row["official_domain"], set()).add(key)

    issuers, shared = _statement_bank_keys(text, index, domains, brands)
    model = set()
    if isinstance(model_name, str) and base_key(model_name):
        _match(model_name, index, brands, model, set())
        if not model and _token(model_name) not in brands:
            # Tanınmayan model yanıtı ancak belgede açık ad veya alan adı varsa yok sayılır.
            explicit, _ = _statement_bank_keys(text, names, domains, brands)
            if len(explicit) != 1:
                return "Bilinmiyor"
    if issuers:
        # Ortak marka açık banka bilgisini geçersiz kılamaz.
        issuers.update(model)
    elif shared:
        if len(shared) != 1:
            return "Bilinmiyor"
        brand = next(iter(shared))
        # Ortak marka tek başına yeterli değil. Model, kart geçmişinden banka seçemez.
        issuers = card_history() if card_history else set()
        if len(issuers) != 1 or (model and model != issuers):
            return "Bilinmiyor"
        if not issuers.issubset(eligible.get(brand, set())):
            return "Bilinmiyor"
    else:
        issuers = model
    if len(issuers) != 1:
        return "Bilinmiyor"
    key = next(iter(issuers))
    return bank_names().get(key, "Bilinmiyor")


def owner_key(bank, card):
    return f"{bank_key(bank)}:{card}"


def selectable_bank(name):
    """Liste dışındaki kayıtlar için geçerli bir seçim üretme."""
    return bank_names().get(bank_key(name), "")
