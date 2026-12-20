"""Merkezi banka tablosu. Anahtarlar kalıcıdır, takma adlar yalnızca girişte kullanılır."""
import re
import unicodedata

BANKS = {
    "akbank": ("Akbank", "Akbank T.A.Ş.", "Akbank Axess", "Axess", "Axess Platinum", "Axess Gold", "Axess Classic", "Wings"),
    "halkbank": ("Halkbank", "Halk Bankası", "Türkiye Halk Bankası", "Paraf", "Paraf Gold", "Paraf Platinum"),
    "is-bankasi": ("İş Bankası", "Türkiye İş Bankası", "İşbank", "İş Bank"),
    "qnb": ("QNB", "ONB", "ONB Bank", "ONB Banka", "ONB Bankası", "QNB Bank", "QNB Bankası", "QNB Finansbank", "Finansbank", "CardFinans", "QNB Türkiye"),
    "teb": ("TEB", "TEB Bank", "TEB Bankası", "CEPTETEB", "CEPTETEB Bank", "CEPTETEB Bankası", "Türk Ekonomi Bankası", "TEB Bonus", "TEB Maximum"),
    "vakifbank": ("VakıfBank", "Vakıf Bankası", "Türkiye Vakıflar Bankası", "VakıfBank Worldcard"),
    "yapi-kredi": ("Yapı Kredi", "Yapı ve Kredi Bankası", "Yapı Kredi Bankası", "Yapı Kredi Worldcard"),
    "ziraat-bankasi": ("Ziraat Bankası", "Ziraat", "T.C. Ziraat Bankası", "Ziraat Bank", "Ziraatbank", "Bankkart", "Bankkart Combo"),
}


BANK_ICONS = {
    "akbank": "akbank", "halkbank": "halkbank", "is-bankasi": "isbank", "qnb": "qnb",
    "teb": "teb", "vakifbank": "vakifbank", "yapi-kredi": "yapikredi", "ziraat-bankasi": "ziraatbank",
}


def _fold(name):
    text = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i"))
    return "".join(c for c in text if c.isalnum())


_INDEX = {_fold(alias): key for key, names in BANKS.items() for alias in (*names, key)}

# Eski kart kimlikleri korunur. Bu eşlemeler otomatik tanıma listesine eklenmez.
_INDEX.update({
    "kuveytturk": "kuveyt-turk", "garantibbva": "garanti-bbva", "turkiyefinans": "turkiye-finans",
    "vakifkatilim": "vakif-katilim", "ziraatkatilim": "ziraat-katilim", "albarakaturk": "albaraka",
    "garanti": "garanti-bbva", "garantibankasi": "garanti-bbva", "ingbank": "ing",
})


def bank_key(name):
    base = (name or "").partition(" (*")[0]
    token = _fold(re.sub(r"\s+(?:T\.?\s*)?A\.?\s*[ŞS]\.?$", "", base.strip(), flags=re.I))
    if not token or token in {"bilinmiyor", "bilinmeyen", "bilinmeyenbanka", "diger", "other"} or base.casefold().startswith("hata -"):
        return ""
    return _INDEX.get(token, token)


def canonical_bank(name):
    return BANKS.get(bank_key(name), ("Bilinmiyor",))[0]


_DOMAINS = {
    "akbank.com": "akbank", "halkbank.com.tr": "halkbank", "isbank.com.tr": "is-bankasi",
    "qnb.com.tr": "qnb", "qnbfinansbank.com": "qnb", "teb.com.tr": "teb",
    "cepteteb.com.tr": "teb", "vakifbank.com.tr": "vakifbank", "yapikredi.com.tr": "yapi-kredi",
    "ziraatbank.com.tr": "ziraat-bankasi",
}
_SHARED_CARDS = {
    "maximum": {"is-bankasi", "teb"},
    "worldcard": {"yapi-kredi", "vakifbank"},
    "world": {"yapi-kredi", "vakifbank"},
    "bonus": {"teb"},
}


def _statement_bank_keys(text):
    """Ekstre başlığı ve kurumsal iletişim satırları. İşlem açıklamalarını tarama."""
    issuers, shared = set(), set()
    for index, raw in enumerate((text or "").splitlines()):
        line = " ".join(raw.casefold().replace("i\u0307", "i").split())
        if not line:
            continue
        domain = re.fullmatch(r"(?:web(?: sitesi)?\s*[:：]\s*)?(?:https?://)?(?:www\.)?([a-z0-9.-]+)/?", line)
        if domain and domain[1] in _DOMAINS:
            issuers.add(_DOMAINS[domain[1]])
        title = re.match(r"^(.{2,48}?)\s+(?:t\.?\s*)?a\.?\s*[şso]\b", line)
        if title:
            key = bank_key(title[1])
            if key in BANKS:
                issuers.add(key)
        if index >= 12 or len(line) > 120:
            continue
        # Bazı Type3 yazı tiplerinde Ö, # olarak çözülür.
        heading = re.split(r"\b(?:hesap [öo#]zeti|ekstresi|ekstre)\b", line, maxsplit=1)[0]
        heading = re.sub(r"^(?:banka(?: ad[iı])?|kart[ıi] veren banka)\s*:\s*", "", heading)
        heading = re.sub(r"\s+(?:kredi kart[ıi]|kart[ıi])\s*$", "", heading.strip())
        key = bank_key(heading)
        if key in BANKS:
            issuers.add(key)
        elif key in _SHARED_CARDS:
            shared.add(key)
    return issuers, shared


def statement_bank(text, model_name, *, card_history=None):
    issuers, shared = _statement_bank_keys(text)
    model_key = bank_key(model_name) if isinstance(model_name, str) else ""
    if model_key in _INDEX.values():
        issuers.add(model_key)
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
    return BANKS.get(bank_key(name), ("",))[0]
