"""Veritabanında kuruş, gösterim ve eski API sınırında TL."""

from decimal import Decimal, InvalidOperation

MIN_BALANCE = Decimal("-999999.99")


def to_kurus(value):
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Geçersiz tutar") from exc
    if not amount.is_finite() or not MIN_BALANCE <= amount <= Decimal("92233720368547758.07"):
        raise ValueError("Tutar saklama sınırını aşıyor.")
    cents = int(amount * 100)
    if Decimal(cents) / 100 != amount:
        raise ValueError("Tutar kuruştan daha hassas olamaz.")
    return cents


def as_tl(cents):
    return None if cents is None else Decimal(cents) / 100
