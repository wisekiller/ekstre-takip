"""Ham metin, URL, argüman, traceback veya kişisel alanlar kuyruğa girmez."""

import logging
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from logging.handlers import QueueHandler, QueueListener
from queue import Full, Queue
from zipfile import BadZipFile

from app.core import log_store
from app.core.config import TURKEY_TIMEZONE
from app.core.log_diagnostics import KNOWN, OPERATIONS, REASONS, STAGES, diagnose
from app.version import VERSION

JOB = ContextVar("log_job", default="")
RETRY_DIAGNOSTIC = ContextVar("retry_diagnostic", default=None)


def elapsed_ms(start):
    return round((time.monotonic() - start) * 1000)


EVENTS = {
    "mail_deferred": ("Mail", "Mail taraması yeniden denenecek."),
    "invalid_job": ("İş kuyruğu", "Görev verisi okunamadı."),
    "session_failed": ("Oturum", "Oturum doğrulanamadı."),
    "access_denied": ("Oturum", "İstek reddedildi."),
    "login_failed": ("Oturum", "Giriş başarısız oldu."),
    "start": ("Uygulama", "Uygulama başlatılıyor."),
    "stop": ("Uygulama", "Uygulama kapatılıyor."),
    "ready": ("Uygulama", "Arka plan servisleri hazır."),
    "database": ("Veritabanı", "Veritabanı hazır."),
    "account_prepare_failed": ("Veritabanı", "Hesap verileri hazırlanamadı. Hesap atlandı."),
    "maintenance": ("Bakım", "Log bakımı tamamlandı."),
    "maintenance_error": ("Bakım", "Log bakımı tamamlanamadı. Yeniden denenecek."),
    "archive": ("Bakım", "Aylık ZIP arşivi oluşturuldu."),
    "rotation": ("Bakım", "Log dosyası kapatıldı."),
    "schedule": ("Zamanlayıcı", "Planlı mail taraması kuyruğa alındı."),
    "job_start": ("İş kuyruğu", "Görev işleme alındı."),
    "done": ("İş kuyruğu", "Görev tamamlandı."),
    "cancelled": ("İş kuyruğu", "Görev iptal edildi."),
    "deferred": ("İş kuyruğu", "Görev ertelendi."),
    "error": ("İş kuyruğu", "Görev tamamlanamadı."),
    "mail": ("Mail", "Mail taraması başlatıldı."),
    "connected": ("Mail", "Posta sunucusuna bağlantı kuruldu."),
    "scan": ("Mail", "Mail taraması tamamlandı."),
    "partial": ("Mail", "Mail taraması kısmen tamamlandı."),
    "mail_error": ("Mail", "Mail taraması başarısız oldu."),
    "telegram_webhook_failed": ("Telegram", "Webhook kurulumu ertelendi."),
    "delivery": ("Telegram", "Bildirim gönderilemedi."),
    "mail_item": ("Mail", "İleti işlenemedi."),
    "sent": ("Telegram", "Telegram isteği başarılı."),
    "send_error": ("Telegram", "Telegram isteği başarısız oldu."),
    "uncertain": ("Telegram", "Teslim durumu doğrulanamadı."),
    "pdf": ("PDF", "PDF metni okundu."),
    "ocr": ("PDF", "OCR işlemi başlatıldı."),
    "pdf_error": ("PDF", "PDF okunamadı."),
    "analysis": ("Gemini", "Analiz yanıtı alındı."),
    "quota": ("Gemini", "Kota veya token sınırına ulaşıldı."),
    "transient": ("Gemini", "Geçici servis veya bağlantı hatası."),
    "response": ("Gemini", "Yanıt doğrulanamadı."),
    "permanent": ("Gemini", "API isteği reddedildi."),
    "write_recovered": ("Uygulama", "Log yazımı yeniden başladı. Bazı kayıtlar eksik olabilir."),
    "overflow": ("Uygulama", "Log kuyruğu doldu. Bazı olaylar kaydedilemedi."),
    "failure": ("Uygulama", "İşlem sırasında hata oluştu."),
    "warning": ("Uygulama", "İşlem sırasında uyarı oluştu."),
}
MODULES = {"Web sunucusu", *(m for m, _ in EVENTS.values())}
LEVELS = ("INFO", "WARNING", "ERROR", "CRITICAL")
PREFIXES = {
    "app.jobs": "İş kuyruğu",
    "app.core.lifecycle": "Zamanlayıcı",
    "app.persistence": "Veritabanı",
    "app.notifications": "Telegram",
    "app.integrations.telegram": "Telegram",
    "app.mail": "Mail",
    "app.integrations.pdf": "PDF",
    "app.statements": "PDF",
    "app.integrations.gemini": "Gemini",
    "app.web": "Web sunucusu",
    "uvicorn": "Web sunucusu",
    "apscheduler": "Zamanlayıcı",
    "sqlalchemy": "Veritabanı",
}
ERRORS = {
    "InvalidToken",
    "MailScanError",
    "PermanentMailError",
    "RetryableJobError",
    "Timeout",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "gaierror",
    "SSLCertVerificationError",
    "IndexError",
    "AttributeError",
    "IsADirectoryError",
    "RequestException",
    "ValidationError",
    "QueueFullError",
    "CancelledError",
    "ReadTimeout",
    "TimeoutError",
    "ConnectTimeout",
    "ConnectionError",
    "ValueError",
    "TypeError",
    "KeyError",
    "RuntimeError",
    "OSError",
    "PermissionError",
    "FileNotFoundError",
    "OperationalError",
    "IntegrityError",
    "DatabaseError",
    "InvalidRequestError",
    "BadZipFile",
    "GeminiQuotaError",
    "GeminiTransientError",
    "GeminiPermanentError",
    "GeminiResponseError",
    "PDFProcessingError",
    "TelegramDeliveryUncertain",
    "SSLError",
    "HTTPError",
    "JSONDecodeError",
}
STATES = {
    "deferred": "Yeniden denenecek",
    "error": "Başarısız",
    "cancelled": "İptal edildi",
    "done": "Tamamlandı",
    "running": "İşleniyor",
}


def event(code, level=logging.INFO, *, exc=None, **fields):
    logger = logging.getLogger("app.events")
    if not any(isinstance(handler, SafeQueue) for handler in logging.getLogger("app").handlers):
        return
    logger.log(
        level, code, extra={"event_code": code, "safe_fields": fields}, exc_info=exc, stacklevel=2
    )


def _checked(row):
    # Arşivden okurken de yalnızca desteklenen alanları kabul et.
    code = row.get("code")
    if not isinstance(code, str) or code not in EVENTS or row.get("level") not in LEVELS:
        return None
    stamp = datetime.fromisoformat(row["time"])
    if not stamp.tzinfo:
        return None
    module, message = EVENTS[code]
    if code in ("failure", "warning") and row.get("module") in MODULES:
        module = row["module"]
    result = {
        "time": stamp.isoformat(timespec="milliseconds"),
        "level": row["level"],
        "code": code,
        "module": module,
        "message": message,
    }
    for key, pattern in (
        ("job", r"[a-f0-9]{8,32}"),
        ("delivery_id", r"[a-f0-9]{16}"),
        ("version", r"\d{1,4}\.\d{1,4}\.\d{1,4}"),
        ("origin", r"app/(?:[a-z_]+/){0,3}[a-z_]+\.py · [a-zA-Z_]{1,64}"),
        ("source", r"app/(?:[a-z_]+/){0,3}[a-z_]+\.py · [a-zA-Z_]{1,64}"),
    ):
        if isinstance(row.get(key), str) and re.fullmatch(pattern, row[key]):
            result[key] = row[key]
    _diagnostics(row, result)
    for key, allowed in (("error", ERRORS), ("state", STATES)):
        if isinstance(row.get(key), str) and row[key] in allowed:
            result[key] = row[key]
    for key in ("attempt", "maximum", "count"):
        if type(row.get(key)) is int and 0 <= row[key] <= 10**7:
            result[key] = row[key]
    return result


def _diagnostics(row, result):
    if row.get("code") == "account_prepare_failed" and type(row.get("account_id")) is int:
        result["account_id"] = row["account_id"]
    for key, allowed in (
        ("stage", STAGES),
        ("scan_type", {"Manuel", "Otomatik"}),
        ("operation", OPERATIONS),
        ("reason", REASONS),
        ("context", KNOWN.values()),
    ):
        if isinstance(row.get(key), str) and row[key] in allowed:
            result[key] = row[key]
    for key, low, high in (
        ("http_status", 100, 599),
        ("line", 1, 100000),
        ("origin_line", 1, 100000),
        ("duration_ms", 0, 864000000),
        ("api_duration_ms", 0, 864000000),
        ("wait_ms", 0, 31536000000),
        ("timeout_seconds", 1, 86400),
        ("api_attempt", 1, 1000),
        ("api_maximum", 1, 1000),
        ("retry_after_seconds", 0, 604800),
    ):
        if type(row.get(key)) is int and low <= row[key] <= high:
            result[key] = row[key]
    if isinstance(row.get("causes"), list):
        causes = [item for item in row["causes"][:4] if isinstance(item, str) and item in ERRORS]
        if causes:
            result["causes"] = causes


def public_record(row):
    try:
        result = _checked(row)
    except (TypeError, ValueError, KeyError):
        return None
    if result and "stage" in result:
        result["stage"] = STAGES[result["stage"]]
    if result and "state" in result:
        result["state"] = STATES[result["state"]]
    if result and "reason" in result:
        result["reason"] = REASONS[result["reason"]]
    return result


class SafeQueue(QueueHandler):
    dropped = 0

    def prepare(self, record):
        code = getattr(record, "event_code", None)
        module = next((m for p, m in PREFIXES.items() if record.name.startswith(p)), "Uygulama")
        if code not in EVENTS:
            code = "failure" if record.levelno >= logging.ERROR else "warning"
        row = {"job": JOB.get(), **getattr(record, "safe_fields", {})}
        diagnose(record, row)
        if record.exc_info and type(record.exc_info[1]).__module__.startswith(
            ("sqlite3", "sqlalchemy")
        ):
            module = "Veritabanı"
        path = record.pathname.replace("\\", "/").rsplit("/app/", 1)[-1]
        row.update(
            time=datetime.fromtimestamp(record.created, TURKEY_TIMEZONE).isoformat(),
            version=VERSION,
            code=code,
            module=module,
            level=record.levelname,
            source=f"app/{path} · {record.funcName}",
        )
        return _checked(row)

    def emit(self, record):
        if record.levelno < logging.WARNING and record.name != "app.events":
            return
        try:
            row = self.prepare(record)
            if not row:
                return
            self.enqueue(row)
            if self.dropped and not self.queue.full():
                self.enqueue(
                    {
                        "time": row["time"],
                        "code": "overflow",
                        "level": "WARNING",
                        "count": min(self.dropped, 10**7),
                    }
                )
                self.dropped = 0
        except (Full, ValueError, TypeError, KeyError, OverflowError):
            self.dropped += 1


class Writer:
    failed = False

    def handle(self, row):
        try:
            rotations = log_store.append(row)
            if self.failed:
                log_store.append(
                    {"time": row["time"], "level": "WARNING", "code": "write_recovered"}
                )
                self.failed = False
            if rotations:
                log_store.append(
                    {"time": row["time"], "level": "INFO", "code": "rotation", "count": rotations}
                )
        except (OSError, ValueError, RuntimeError, BadZipFile):
            # Günlük yazma hatasını aynı kuyruğa tekrar gönderme.
            self.failed = True


class Listener(QueueListener):
    def enqueue_sentinel(self):
        self.queue.put(self._sentinel)


@contextmanager
def logging_session():
    queue = Queue(maxsize=4096)
    handler = SafeQueue(queue)
    listener = Listener(queue, Writer())
    names = ("app", "uvicorn.error", "apscheduler", "sqlalchemy")
    loggers = [logging.getLogger(name) for name in names]
    previous = [(logger.level, logger.propagate) for logger in loggers]
    listener.start()
    for logger in loggers:
        logger.addHandler(handler)
    loggers[0].setLevel(logging.INFO)
    loggers[0].propagate = False
    try:
        event("start")
        yield
    except Exception as exc:
        event("failure", logging.ERROR, exc=exc)
        raise
    finally:
        event("stop")
        for logger, (level, propagate) in zip(loggers, previous, strict=True):
            logger.removeHandler(handler)
            logger.setLevel(level)
            logger.propagate = propagate
        listener.stop()
        handler.close()
