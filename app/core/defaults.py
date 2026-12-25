"""Paket varsayılanları. Kurulum kontrolü için yalnız standart kitaplık gerekir."""

import json
import re
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_FILE = Path(__file__).resolve().parents[1] / "defaults/settings.json"
_GROUPS = {
    "application": {"APP_NAME", "APP_TIMEZONE", "HTTPS"},
    "preferences": {
        "TELEGRAM_ENABLED",
        "TELEGRAM_NOTIFICATIONS_ENABLED",
        "TELEGRAM_CHAT_ENABLED",
        "TELEGRAM_REMINDER_DAYS",
        "DEFAULT_SETTINGS_TAB",
    },
    "session": {"SESSION_IDLE_MINUTES", "SESSION_MAX_DAYS", "MIN_PASSWORD_LENGTH"},
    "gemini": {"GEMINI_TIMEOUT_SECONDS", "GEMINI_MAX_RETRIES", "GEMINI_MAX_INPUT_CHARS"},
    "mail": {"MAIL_FOLDER", "IMAP_SERVER", "IMAP_PORT", "MAIL_SCAN_TIME"},
    "notifications": {"DUE_REMINDER_TIME", "DELAYED_MAIL_NOTIFICATION_TIME"},
    "limits": {"MAX_UPLOAD_MB", "MAX_MAIL_MB", "MAX_ATTACHMENT_MB", "MAX_TELEGRAM_FILE_MB"},
    "pdf": {"PDF_MAX_PAGES", "PDF_TIMEOUT_SECONDS", "OCR_STAGE_TIMEOUT_SECONDS", "OCR_LANGUAGE"},
    "logging": {
        "LOG_RETENTION_YEARS",
        "LOG_MAX_TOTAL_MB",
        "LOG_APPLICATION_MAX_MB",
        "LOG_ERROR_MAX_MB",
        "LOG_ARCHIVE_INTERVAL_MONTHS",
    },
    "jobs": {"JOB_MAX_PENDING", "FAILED_UPLOAD_RETENTION_DAYS"},
}
CLOCK_KEYS = ("MAIL_SCAN_TIME", "DUE_REMINDER_TIME", "DELAYED_MAIL_NOTIFICATION_TIME")
_BOUNDS = {
    "LOG_RETENTION_YEARS": (1, 50),
    "LOG_ARCHIVE_INTERVAL_MONTHS": (1, 12),
    "LOG_APPLICATION_MAX_MB": (1, 64),
    "LOG_ERROR_MAX_MB": (1, 64),
    "MIN_PASSWORD_LENGTH": (8, 1024),
    "GEMINI_MAX_RETRIES": (1, 10),
    "GEMINI_MAX_INPUT_CHARS": (100, None),
    "IMAP_PORT": (1, 65535),
}


class ConfigurationError(RuntimeError):
    pass


class DefaultsError(ConfigurationError):
    def __init__(self, message):
        super().__init__(f"Yapılandırma hatası\n\napp/defaults/settings.json {message}")


class MissingDefaultsError(DefaultsError):
    pass


def checked_integer(name, value):
    minimum, maximum = _BOUNDS.get(name, (1, None))
    if type(value) is not int:
        raise ConfigurationError(f"{name} tam sayı olmalı.")
    if value < minimum or (maximum is not None and value > maximum):
        upper = f" ve en fazla {maximum}" if maximum is not None else ""
        raise ConfigurationError(f"{name} en az {minimum}{upper} olmalı.")
    return value


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DefaultsError(f"içinde {key} birden fazla kez tanımlanmış.")
        result[key] = value
    return result


def _check_keys(data, keys, group):
    if not isinstance(data, dict):
        raise DefaultsError(f"içinde {group} bir nesne olmalı.")
    if extra := data.keys() - keys:
        raise DefaultsError(f"içinde bilinmeyen anahtar {min(extra)}.")
    if missing := keys - data.keys():
        raise DefaultsError(f"içinde {min(missing)} eksik.")


def _validate_preference(name, value):
    if name == "DEFAULT_SETTINGS_TAB":
        if value not in (
            "integrations",
            "telegram",
            "parameters",
            "database",
            "statistics",
            "security",
        ):
            raise DefaultsError("içinde DEFAULT_SETTINGS_TAB geçersiz.")
    elif name == "TELEGRAM_REMINDER_DAYS":
        if (
            not isinstance(value, list)
            or any(type(n) is not int or n not in (7, 3, 1, 0, -1) for n in value)
            or len(set(value)) != len(value)
        ):
            raise DefaultsError("içinde TELEGRAM_REMINDER_DAYS geçersiz.")
    elif type(value) is not bool:
        raise DefaultsError(f"içinde {name} true veya false olmalı.")


def _validate(name, value):
    if name in _GROUPS["preferences"] or name == "HTTPS":
        _validate_preference(name, value)
    elif name in CLOCK_KEYS:
        if not isinstance(value, str) or not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value
        ):
            raise DefaultsError(f"içinde {name} HH:MM biçiminde olmalı.")
    elif name in {"APP_NAME", "APP_TIMEZONE", "MAIL_FOLDER", "IMAP_SERVER", "OCR_LANGUAGE"}:
        if not isinstance(value, str) or not value.strip() or value.strip() != value:
            raise DefaultsError(f"içinde {name} boş ya da kenarlarında boşluk olan metin olamaz.")
        if name == "APP_TIMEZONE":
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise DefaultsError("içinde APP_TIMEZONE geçersiz.") from exc
    else:
        try:
            checked_integer(name, value)
        except ConfigurationError as exc:
            raise DefaultsError(f"içinde {exc}") from exc


@cache
def load_defaults():
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    except FileNotFoundError:
        raise MissingDefaultsError(
            "dosyası bulunamadı.\n\n"
            "Lütfen uygulama kurulumunu onarın veya\n"
            "aynı sürümün yapılandırma dosyasını geri yükleyin."
        ) from None
    except OSError as exc:
        raise DefaultsError("okunamadı. Dosya izinlerini kontrol edin.") from exc
    except UnicodeDecodeError as exc:
        raise DefaultsError("UTF-8 biçiminde olmalı.") from exc
    except json.JSONDecodeError as exc:
        raise DefaultsError(
            f"geçersiz JSON içeriyor (satır {exc.lineno}, sütun {exc.colno})."
        ) from exc
    _check_keys(data, set(_GROUPS), "kök")
    result = {}
    for group, keys in _GROUPS.items():
        _check_keys(data[group], keys, group)
        for name, value in data[group].items():
            _validate(name, value)
            result[name] = value
    if result["LOG_MAX_TOTAL_MB"] < result["LOG_APPLICATION_MAX_MB"] + result["LOG_ERROR_MAX_MB"]:
        raise DefaultsError("içinde toplam log kotası iki aktif dosyayı kapsamalı.")
    return result


if __name__ == "__main__":
    try:
        load_defaults()
    except DefaultsError as error:
        raise SystemExit(str(error)) from None
