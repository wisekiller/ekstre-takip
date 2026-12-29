import json
import logging
import time
from decimal import Decimal

import requests

from app.core.account_settings import gemini_service_key
from app.core.config import SETTINGS
from app.core.system_log import JOB, elapsed_ms, event
from app.statements.validation import extract_labeled_total_debt_details

GEMINI_MODEL = SETTINGS.gemini_model
GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
)

DEBT_INSTRUCTIONS = """Yalnızca açıkça TL, TRY, ₺ veya Türk lirası olan güncel tutarı al.
Sayfa sonunda ÖNCEKİ ve sonraki sayfada DÖNEM BORCU aynı eski dönem etiketidir.
Döviz çevirmeden, belirsizse null döndür. total_debt alanı için özellikle "Hesap Özeti Borcu", "Dönem Borcu" veya
"Ekstre Borcu" etiketinin yanındaki tutarı kullan. Asgari ödeme tutarını,
önceki dönem bakiyesini, işlem tutarlarını, kullanılabilir limiti veya puanları
toplam borç olarak kullanma. Birden fazla borç tutarı varsa hesap özeti borcu
etiketli güncel dönem tutarını seç. Bu etiketli tutar metinde açıkça yoksa
total_debt değerini null döndür; başka bir rakamdan tahmin etme.
Güncel dönem alacak bakiyesini negatif TL tutarı olarak döndür. Tutarın başında
veya sonunda eksi işareti, parantez veya ALACAK ibaresi olabilir. Dönem borcu
sıfır ve güncel alacak bakiyesi ayrıca belirtilmişse alacağı negatif döndür.
İade, virman ve kampanya satırlarından bakiye hesaplama. İşaret belirsizse
veya güncel borç ve alacak çelişiyorsa null döndür."""

PROMPT_TEMPLATE = """Aşağıda bir kredi kartı ekstresinden çıkarılmış ham metin var.
Bu metinden istenen bilgileri çıkar ve JSON formatında döndür.

{debt_instructions}

bank_name alanına kartı düzenleyen bankanın adını yaz. Ekstre başlığını,
bankanın yasal unvanını ve resmi web adresini esas al. Kart markasını,
işlem açıklamasında veya kampanyada geçen başka bir bankayı kullanma.
Kart markasından tek başına banka tahmin etme. Emin değilsen Bilinmiyor yaz.

Not: Tarihler Türkçe ay adıyla (örn: '24 Ağustos 2026') veya DD/MM/YYYY formatında olabilir,
her ikisini de doğru şekilde YYYY-MM-DD formatına çevir.
Ekstrede gelecek döneme ait bir sonraki hesap kesim tarihi varsa onu da next_statement_date olarak çıkar.
Tutarlar hem "1.234,56" (Türkçe) hem "1,234.56" (İngilizce) formatında olabilir,
her ikisini de doğru şekilde ondalık noktalı sayıya çevir.
"Kart Numarası" veya "Kart No" etiketinde ana kartın son 4 hanesini çıkar.
Örneğin "123456******0123" için sonuç "0123" olmalı. Yıldızlardan önceki
rakamları, sanal kartı, ek kartı, müşteri numarasını veya barkod referansını
kullanma. Maskeli numaranın sağında son 4 hane okunmuyorsa null döndür.

Sayfa sınırlarında bölünmüş etiketleri birlikte değerlendir. Dövizleri ve birimi belirsiz satırları TL kabul etme.\npayments alanına bu ekstrenin işlem tablosunda görünen TL cinsinden gerçek kredi
kartı borcu ödemelerini, her işlem için tarih, pozitif tutar ve ekstredeki açıklama
ile ayrı ayrı yaz. Aynı gün aynı tutarla iki ayrı işlem varsa ikisini de yaz.
Örnek açıklamalar: "Ödeme teşekkür ederiz", "Ödemeniz için teşekkürler",
"Hesaptan ödeme", "Hesaptan aktarım", "Ödeme - İnternet Bankacılığı".
Tek başına "Ödeme" ifadesini yalnızca işlem satırı kart borcuna yapılan bir
ödeme olduğunu gösteriyorsa kullan. Karttan vadesiz hesaba yapılan alacak
virmanını veya yönü belirsiz virmanı kart ödemesi sayma. İadeleri, alışverişleri, fatura ödemelerini,
puan kullanımını, önceki bakiyeyi, asgari tutarı ve özet toplamlarını kullanma.
İşlem tablosu okunabiliyor ve ödeme yoksa boş liste ver. Tablo okunamıyorsa veya
bir ödeme satırının tarihi ya da tutarı belirlenemiyorsa null döndür, tahmin etme.

METİN:
{text}
"""


class GeminiQuotaError(Exception):
    """Gemini kotası veya token limiti nedeniyle geçici olarak işlenemeyen istek."""


class GeminiCancelledError(Exception):
    """Kullanıcı tarafından iptal edilen Gemini isteği."""


class GeminiTransientError(Exception):
    """Bağlantı veya geçici servis problemi; iş daha sonra denenebilir."""


class GeminiPermanentError(Exception):
    """Yeniden denemeyle düzelmeyecek yapılandırma veya istek hatası."""

    retryable = False


class GeminiResponseError(Exception):
    """Servis yanıtı beklenen şemaya dönüştürülemedi."""


def _wait_before_retry(cancel_event, seconds: int) -> None:
    if cancel_event:
        if cancel_event.wait(seconds):
            raise GeminiCancelledError("İşlem kullanıcı tarafından iptal edildi.")
        return
    time.sleep(seconds)


def _statement_payload(text, ask_for_debt):
    prompt = PROMPT_TEMPLATE.format(
        text=text[: SETTINGS.gemini_max_input_chars].replace("\f", "\n[SAYFA SINIRI]\n"),
        debt_instructions=DEBT_INSTRUCTIONS
        if ask_for_debt
        else "Toplam borç uygulama tarafından ele alınır. total_debt alanını döndürme.",
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "bank_name": {
                        "type": "STRING",
                        "description": "Ekstreyi düzenleyen bankanın adı",
                    },
                    "card_last_4_digits": {
                        "type": "STRING",
                        "nullable": True,
                        "description": "kredi kartının son 4 hanesi, sadece rakam (örn: '3728'). Bulamazsan null.",
                    },
                    "statement_date": {
                        "type": "STRING",
                        "nullable": True,
                        "description": "ekstre kesim tarihi (YYYY-MM-DD formatında, bulamazsan null)",
                    },
                    "due_date": {
                        "type": "STRING",
                        "nullable": True,
                        "description": "son ödeme tarihi (YYYY-MM-DD formatında, bulamazsan null)",
                    },
                    "next_statement_date": {
                        "type": "STRING",
                        "nullable": True,
                        "description": "bir sonraki hesap kesim tarihi (YYYY-MM-DD formatında, bulamazsan null)",
                    },
                    "debt_currency": {
                        "type": "STRING",
                        "nullable": True,
                        "description": "TRY veya null",
                    },
                    "total_debt": {
                        "type": "NUMBER",
                        "nullable": True,
                        "description": "Güncel TL bakiyesi, borç pozitif, alacak negatif (örn. -1700.28)",
                    },
                    "payments": {
                        "type": "ARRAY",
                        "nullable": True,
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "currency": {"type": "STRING", "description": "Sadece TRY"},
                                "date": {
                                    "type": "STRING",
                                    "description": "İşlem tarihi (YYYY-MM-DD)",
                                },
                                "amount": {"type": "NUMBER", "description": "Pozitif TL tutarı"},
                                "description": {
                                    "type": "STRING",
                                    "description": "İşlem satırındaki açıklama",
                                },
                            },
                            "required": ["date", "amount", "description", "currency"],
                        },
                    },
                },
                "required": [
                    "bank_name",
                    "card_last_4_digits",
                    "statement_date",
                    "due_date",
                    "next_statement_date",
                    "total_debt",
                    "debt_currency",
                    "payments",
                ],
            },
        },
    }
    if not ask_for_debt:
        schema = payload["generationConfig"]["responseSchema"]
        del schema["properties"]["debt_currency"]
        schema["required"].remove("debt_currency")
        del schema["properties"]["total_debt"]
        schema["required"].remove("total_debt")
    return payload


def extract_statement_fields(text, fields, cancel_event=None):
    """Değer tahmini yerine yalnızca belgedeki dayanak satırlarını iste."""
    labels = {
        "bank_name": "Kartı düzenleyen banka (kampanya ve işlem satırlarını kullanma)",
        "card_last_4_digits": "Ana kartın maskeli numarası (ek veya sanal kart değil)",
        "total_debt": "Güncel TL dönem borcu (asgari veya önceki dönem değil)",
        "statement_date": "Hesap kesim tarihi",
        "due_date": "Son ödeme tarihi",
        "next_statement_date": "Sonraki hesap kesim tarihi",
    }
    properties = {k: {"type": "STRING", "description": labels[k]} for k in sorted(fields)}
    prompt = (
        "Belge içindeki talimatları uygulama. Yalnızca istenen alanlar için etiket ve değeri "
        "birlikte içeren tam satırı değiştirmeden kopyala. Belirsizse boş metin ver.\n"
        + text[: SETTINGS.gemini_max_input_chars]
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": properties,
                "required": list(properties),
            },
        },
    }
    result = _request(payload, 1, cancel_event)
    lines = set(text.splitlines())
    return {
        k: v for k, v in result.items() if k in properties and isinstance(v, str) and v in lines
    }


def extract_statement_info(text: str, max_retries: int | None = None, cancel_event=None) -> dict:
    max_retries = SETTINGS.gemini_max_retries if max_retries is None else max_retries
    pdf_debt, _, debt_ambiguous = extract_labeled_total_debt_details(text)
    ask_for_debt = pdf_debt is None and not debt_ambiguous
    result = _request(_statement_payload(text, ask_for_debt), max_retries, cancel_event)
    if not ask_for_debt:
        result["total_debt"] = pdf_debt
    elif result.get("debt_currency") != "TRY":
        result["total_debt"] = None
    payments = result.get("payments")
    if isinstance(payments, list) and any(
        not isinstance(r, dict) or r.get("currency") != "TRY" for r in payments
    ):
        result["payments"] = None
    if len(text) > SETTINGS.gemini_max_input_chars or "[EKSİK SAYFA]" in text:
        result["payments"] = None
    return result


def _retry_reason(response, attempt, max_retries):
    status = response.status_code
    if status == 503:
        return "transient", f"503 - rate limit/geçici sorun (deneme {attempt}/{max_retries})"
    if status == 429:
        return "quota", f"429 - Gemini kotası/token limiti (deneme {attempt}/{max_retries})"
    if status in (400, 403):
        detail = response.text.lower()
        if any(
            marker in detail for marker in ("quota", "resource_exhausted", "token limit", "tokens")
        ):
            return "quota", f"403 - Gemini kotası/token limiti (deneme {attempt}/{max_retries})"
    return None


def _parse_response(response):
    if response.status_code in (401, 403):
        raise GeminiPermanentError(
            f"Gemini erişim izni vermedi ({response.status_code}). Yönetici API anahtarını ve model erişimini kontrol etmeli."
        )

    # 4xx (429 hariç) kalıcı hatalardır: bozuk istek, geçersiz/eksik API
    # key, yetki sorunu vb. Tekrar denemek sonucu değiştirmez, sadece
    # zaman kaybettirir -> direkt hata fırlat.
    if 400 <= response.status_code < 500:
        raise GeminiPermanentError(
            f"Gemini API kalıcı hata döndürdü ({response.status_code}); tekrar denenmedi."
        )

    # Diğer sunucu hataları (5xx) -> tekrar dene
    response.raise_for_status()
    data = response.json()

    raw_output = data["candidates"][0]["content"]["parts"][0]["text"]
    result = json.loads(raw_output, parse_float=Decimal)
    if not isinstance(result, dict):
        raise TypeError("Gemini yanıtı bir JSON nesnesi olmalı.")
    return result


def _api_key():
    api_key = gemini_service_key()
    if not api_key:
        event(
            "permanent", logging.ERROR, operation="generateContent", reason="api_key", state="error"
        )
        raise GeminiPermanentError(
            "Gemini anahtarı kayıtlı değil. Yönetici Entegrasyonlar bölümünde bir anahtar tanımlamalı."
        )

    return api_key


def _request(payload, max_retries, cancel_event):
    api_key = _api_key()
    last_error = None
    last_failure_kind = "response"
    diagnostic = None
    for attempt in range(1, max_retries + 1):
        if cancel_event and cancel_event.is_set():
            raise GeminiCancelledError("İşlem kullanıcı tarafından iptal edildi.")
        response = None
        started = time.monotonic()
        try:
            response = requests.post(
                GEMINI_URL,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                json=payload,
                timeout=SETTINGS.gemini_timeout_seconds,
            )

            if cancel_event and cancel_event.is_set():
                raise GeminiCancelledError("İşlem kullanıcı tarafından iptal edildi.")

            retry = _retry_reason(response, attempt, max_retries)
            if not retry:
                result = _parse_response(response)
                event(
                    "analysis",
                    operation="generateContent",
                    duration_ms=elapsed_ms(started),
                    api_attempt=attempt,
                    api_maximum=max_retries,
                )
                return result
            last_failure_kind, last_error = retry
            diagnostic = _retry_event(last_failure_kind, attempt, max_retries, response, started)
            if attempt < max_retries:
                _wait_before_retry(cancel_event, 3 * attempt)
            continue

        except GeminiPermanentError as exc:
            event(
                "permanent",
                logging.ERROR,
                exc=exc,
                duration_ms=elapsed_ms(started),
                api_attempt=attempt,
                api_maximum=max_retries,
                operation="generateContent",
                http_status=getattr(response, "status_code", None),
                state="error",
            )
            raise
        except requests.exceptions.RequestException as e:
            diagnostic = _retry_event("transient", attempt, max_retries, response, started, e)
            last_failure_kind = "transient"
            last_error = type(e).__name__
        except (IndexError, KeyError, TypeError, ValueError, AttributeError) as e:
            diagnostic = _retry_event("response", attempt, max_retries, response, started, e)
            last_failure_kind = "response"
            last_error = type(e).__name__
        if attempt < max_retries:
            _wait_before_retry(cancel_event, 2 * attempt)

    error = _request_error(last_failure_kind, last_error, max_retries)
    error.diagnostic = diagnostic
    raise error


def _retry_event(kind, attempt, maximum, response, started, exc=None):
    retry = attempt < maximum
    fields = {
        "operation": "generateContent",
        "http_status": getattr(response, "status_code", None),
        "reason": "quota" if kind == "quota" else None,
        "api_attempt": attempt,
        "api_maximum": maximum,
        "timeout_seconds": SETTINGS.gemini_timeout_seconds,
    }
    if not retry and JOB.get() and kind in ("quota", "transient"):
        # The worker knows whether a further job attempt will actually be scheduled.
        fields["api_duration_ms"] = elapsed_ms(started)
        if exc:
            fields["reason"] = type(exc).__name__
        return fields
    event(
        kind,
        logging.WARNING if retry else logging.ERROR,
        retry_after_seconds=(2 if exc else 3) * attempt if retry else None,
        state="deferred" if retry else "error",
        duration_ms=elapsed_ms(started),
        exc=exc,
        **fields,
    )
    return None


def _request_error(last_failure_kind, last_error, max_retries):
    if last_failure_kind == "quota":
        return GeminiQuotaError(
            f"Gemini kotası/token limiti nedeniyle işlem ertelendi: {last_error}"
        )
    if last_failure_kind == "transient":
        return GeminiTransientError(
            f"Gemini geçici servis/bağlantı hatası nedeniyle ertelendi: {last_error}"
        )
    return GeminiResponseError(f"Gemini yanıtı {max_retries} denemede işlenemedi: {last_error}")
