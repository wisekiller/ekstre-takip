import json
from enum import StrEnum


class Feature(StrEnum):
    MANUAL_PDF = "manual_pdf"
    MAIL_PDF = "mail_pdf"
    TELEGRAM = "telegram"


FEATURE_LABELS = {
    Feature.MANUAL_PDF: "Manuel PDF yükleme",
    Feature.MAIL_PDF: "Gmail’den ekstre alma",
    Feature.TELEGRAM: "Telegram entegrasyonu",
}

FEATURE_DESCRIPTIONS = {
    Feature.TELEGRAM: "Telegram hesabını bağlayabilir, mesaj gönderebilir ve hatırlatmaları yönetebilir.",
    Feature.MANUAL_PDF: "Cihazından PDF ekstre yükleyebilir.",
    Feature.MAIL_PDF: "Ekstreleri elle veya otomatik taramayla alabilir.",
}


def disabled_features(value: str) -> frozenset[str]:
    try:
        items = json.loads(value)
    except (TypeError, ValueError):
        return frozenset(feature.value for feature in Feature)
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        return frozenset(feature.value for feature in Feature)
    return frozenset(items)
