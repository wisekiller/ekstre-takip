from dataclasses import dataclass
from datetime import time
import json
import os
import tempfile
import logging
from dotenv.parser import parse_stream
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values, load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
UI_DIR = PROJECT_ROOT / "app" / "ui"
ENV_FILE = PROJECT_ROOT / ".env"
load_dotenv(ENV_FILE, override=False)

EDITABLE_PARAMETER_DEFAULTS = {
    "MAIL_SCAN_TIME": "19:00",
    "DUE_REMINDER_TIME": "12:00",
    "DELAYED_MAIL_NOTIFICATION_TIME": "12:45",
}


class ConfigurationError(RuntimeError):
    pass


def _text(name: str, default: str = "", *, required: bool = False) -> str:
    value = os.environ.get(name, default).strip()
    if required and not value:
        raise ConfigurationError(f"{name} tanımlı olmalı.")
    return value


def _integer(name: str, default: int, *, minimum: int = 0, maximum: int | None = None) -> int:
    raw = _text(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} tam sayı olmalı.") from exc
    if value < minimum or (maximum is not None and value > maximum):
        upper = f" ve en fazla {maximum}" if maximum is not None else ""
        raise ConfigurationError(f"{name} en az {minimum}{upper} olmalı.")
    return value


def _boolean(name: str, default: bool = False) -> bool:
    raw = _text(name, "true" if default else "false").casefold()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} true/false olmalı.")


def _clock(name: str, default: str) -> time:
    raw = _text(name, default)
    try:
        hour, minute = (int(part) for part in raw.split(":"))
        return time(hour=hour, minute=minute)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"{name} HH:MM biçiminde olmalı.") from exc


def _parse_clock_value(name: str, value: str) -> time:
    try:
        hour, minute = (int(part) for part in value.split(":"))
        return time(hour=hour, minute=minute)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"{name} HH:MM biçiminde olmalı.") from exc


def read_env_parameters() -> dict[str, str]:
    try:
        values = dotenv_values(ENV_FILE)
    except OSError as exc:
        raise ConfigurationError(".env dosyası okunamadı.") from exc
    return {key: str(value) for key, value in values.items() if value is not None}


def runtime_clock(name: str) -> time:
    if name not in EDITABLE_PARAMETER_DEFAULTS:
        raise ConfigurationError("Desteklenmeyen çalışma zamanı parametresi.")
    raw = read_env_parameters().get(name, EDITABLE_PARAMETER_DEFAULTS[name]).strip()
    return _parse_clock_value(name, raw)


def clear_bootstrap_parameters():
    """Yalnızca ilk kurulumda dosyadaki iki geçici değeri kaldır."""
    if not ENV_FILE.is_file() or os.getenv("PYTHON_DOTENV_DISABLED") == "1":
        return
    temp = None
    try:
        with ENV_FILE.open(encoding="utf-8-sig", newline="") as source:
            bindings = list(parse_stream(source))
        if any(entry.error for entry in bindings):
            raise ValueError("Geçersiz yapılandırma")
        transient = {"APP_PASS", "APP_BOOTSTRAP"}
        if not any(entry.key in transient for entry in bindings):
            return
        with tempfile.NamedTemporaryFile(mode="w", dir=ENV_FILE.parent, encoding="utf-8",
                                         newline="", delete=False) as output:
            temp = Path(output.name)
            for entry in bindings:
                if entry.key not in transient:
                    output.write(entry.original.string)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, ENV_FILE)
    except (OSError, ValueError):
        logging.getLogger(__name__).warning("Kurulum tamamlandı. APP_PASS ve APP_BOOTSTRAP satırlarını elle kaldırın.")
    finally:
        if temp:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning("Geçici kurulum dosyası temizlenemedi.")


def _card_owners() -> dict[str, str]:
    raw = _text("CARD_OWNERS_JSON", "{}")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigurationError("CARD_OWNERS_JSON geçerli JSON olmalı.") from exc
    if not isinstance(parsed, dict):
        raise ConfigurationError("CARD_OWNERS_JSON bir JSON nesnesi olmalı.")
    result = {}
    for card, owner in parsed.items():
        last_four = str(card)[-4:]
        clean_owner = str(owner).strip()
        if not last_four.isdigit() or not clean_owner:
            raise ConfigurationError("CARD_OWNERS_JSON kart anahtarları dört rakam ve sahip adları dolu olmalı.")
        result[last_four] = clean_owner
    return result


def _timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigurationError(f"APP_TIMEZONE bilinmiyor: {name}") from exc


@dataclass(frozen=True)
class AppSettings:
    app_name: str
    timezone_name: str
    timezone: ZoneInfo
    app_user: str
    app_password: str
    app_bootstrap: bool
    secret_key: str
    https: bool
    database_url: str
    session_idle_minutes: int
    session_max_days: int
    min_password_length: int
    gemini_api_key: str
    gemini_model: str
    gemini_timeout_seconds: int
    gemini_max_retries: int
    gemini_max_input_chars: int
    email_user: str
    email_password: str
    mail_folder: str
    imap_server: str
    imap_port: int
    mail_scan_time: time
    telegram_bot_token: str
    telegram_chat_id: str
    telegram_webhook_url: str
    telegram_webhook_secret: str
    due_reminder_time: time
    delayed_mail_notification_time: time
    uploads_dir: str
    locks_dir: str
    max_upload_mb: int
    max_mail_mb: int
    max_attachment_mb: int
    max_telegram_file_mb: int
    pdf_max_pages: int
    pdf_timeout_seconds: int
    ocr_stage_timeout_seconds: int
    ocr_language: str
    job_max_pending: int
    failed_upload_retention_days: int
    card_owners: dict[str, str]

    def resolve_project_path(self, configured_path: str) -> Path:
        path = Path(configured_path)
        return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_mail_bytes(self) -> int:
        return self.max_mail_mb * 1024 * 1024

    @property
    def max_attachment_bytes(self) -> int:
        return self.max_attachment_mb * 1024 * 1024

    @property
    def max_telegram_file_bytes(self) -> int:
        return self.max_telegram_file_mb * 1024 * 1024


def load_settings() -> AppSettings:
    timezone_name = _text("APP_TIMEZONE", "Europe/Istanbul")
    secret_key = _text("SECRET_KEY", required=True)
    if len(secret_key) < 32:
        raise ConfigurationError("SECRET_KEY en az 32 karakter olmalı.")
    return AppSettings(
        app_name=_text("APP_NAME", "Kredi Kartı Ekstre Takibi"),
        timezone_name=timezone_name,
        timezone=_timezone(timezone_name),
        app_user=_text("APP_USER", required=True),
        app_password=_text("APP_PASS"),
        app_bootstrap=_boolean("APP_BOOTSTRAP"),
        secret_key=secret_key,
        https=_boolean('HTTPS', default=True),
        database_url=_text("DATABASE_URL", "sqlite:///./data/database/kredi_ekstre.db"),
        session_idle_minutes=_integer("SESSION_IDLE_MINUTES", 30, minimum=1),
        session_max_days=_integer("SESSION_MAX_DAYS", 7, minimum=1),
        min_password_length=_integer("MIN_PASSWORD_LENGTH", 10, minimum=8, maximum=1024),
        gemini_api_key=_text("GEMINI_API_KEY"),
        gemini_model=_text("GEMINI_MODEL", required=True),
        gemini_timeout_seconds=_integer("GEMINI_TIMEOUT_SECONDS", 30, minimum=1),
        gemini_max_retries=_integer("GEMINI_MAX_RETRIES", 5, minimum=1, maximum=10),
        gemini_max_input_chars=_integer("GEMINI_MAX_INPUT_CHARS", 15_000, minimum=100),
        email_user=_text("EMAIL_USER"),
        email_password=_text("EMAIL_PASS"),
        mail_folder=_text("MAIL_FOLDER", "Kredi Kart Ekstre"),
        imap_server=_text("IMAP_SERVER", "imap.gmail.com"),
        imap_port=_integer("IMAP_PORT", 993, minimum=1, maximum=65535),
        mail_scan_time=_clock("MAIL_SCAN_TIME", "19:00"),
        telegram_bot_token=_text("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_text("TELEGRAM_CHAT_ID"),
        telegram_webhook_url=_text("TELEGRAM_WEBHOOK_URL"),
        telegram_webhook_secret=_text("TELEGRAM_WEBHOOK_SECRET"),
        due_reminder_time=_clock("DUE_REMINDER_TIME", "12:00"),
        delayed_mail_notification_time=_clock("DELAYED_MAIL_NOTIFICATION_TIME", "12:45"),
        uploads_dir=_text("UPLOADS_DIR", "data/uploads"),
        locks_dir=_text("LOCKS_DIR", "data/locks"),
        max_upload_mb=_integer("MAX_UPLOAD_MB", 15, minimum=1),
        max_mail_mb=_integer("MAX_MAIL_MB", 22, minimum=1),
        max_attachment_mb=_integer("MAX_ATTACHMENT_MB", 15, minimum=1),
        max_telegram_file_mb=_integer("MAX_TELEGRAM_FILE_MB", 20, minimum=1),
        pdf_max_pages=_integer("PDF_MAX_PAGES", 5, minimum=1),
        pdf_timeout_seconds=_integer("PDF_TIMEOUT_SECONDS", 150, minimum=1),
        ocr_stage_timeout_seconds=_integer("OCR_STAGE_TIMEOUT_SECONDS", 20, minimum=1),
        ocr_language=_text("OCR_LANGUAGE", "tur"),
        job_max_pending=_integer("JOB_MAX_PENDING", 10, minimum=1),
        failed_upload_retention_days=_integer("FAILED_UPLOAD_RETENTION_DAYS", 30, minimum=1),
        card_owners=_card_owners(),
    )


SETTINGS = load_settings()
TURKEY_TIMEZONE = SETTINGS.timezone
APP_USER = SETTINGS.app_user
APP_PASS = SETTINGS.app_password
MAX_UPLOAD_SIZE = SETTINGS.max_upload_bytes
MIN_PASSWORD_LENGTH = SETTINGS.min_password_length
UPLOADS_DIR = str(SETTINGS.resolve_project_path(SETTINGS.uploads_dir))
