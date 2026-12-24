import hashlib
import hmac
import logging
import time

import requests

from app.core.account_scope import current_account
from app.core.account_settings import integration_settings
from app.core.config import SETTINGS
from app.core.locking import file_lock
from app.persistence.database import Session, engine
from app.persistence.models import AppSetting

_LAST_WEBHOOK_ATTEMPTS = {}
NOTIFICATIONS_DISABLED = "Bu hesap için Telegram bildirimleri kapalı."


def telegram_notifications_enabled(db) -> bool:
    setting = db.get(AppSetting, "telegram_notifications_enabled")
    return setting is None or setting.value == "true"


def _parse_telegram_payload(data, status_code: int = 200):
    if not isinstance(data, dict):
        return False, "Telegram geçersiz bir yanıt döndürdü.", None
    if status_code >= 400 or not data.get("ok"):
        description = data.get("description") or "Telegram isteği başarısız oldu."
        suffix = f" (HTTP {status_code})" if status_code >= 400 else ""
        return False, f"{description}{suffix}", None
    return True, None, data.get("result")


def _telegram_credentials() -> tuple[str, str]:
    settings = integration_settings()
    return settings["telegram_bot_token"], settings["telegram_chat_id"]


def telegram_is_configured() -> bool:
    token, chat_id = _telegram_credentials()
    return bool(token and chat_id)


def get_telegram_webhook_secret() -> str:
    account = current_account.get()
    if account and not account.legacy:
        return hmac.new(
            SETTINGS.secret_key.encode(), f"telegram:{account.id}".encode(), hashlib.sha256
        ).hexdigest()
    configured_secret = SETTINGS.telegram_webhook_secret
    if configured_secret:
        return configured_secret
    app_secret = SETTINGS.secret_key
    return (
        hashlib.sha256(f"telegram-webhook:{app_secret}".encode()).hexdigest() if app_secret else ""
    )


class TelegramDeliveryUncertain(RuntimeError):
    pass


def _post(token: str, method: str, *, timeout: int = 30, track_delivery=False, **kwargs):
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/{method}", timeout=timeout, **kwargs
        )
        try:
            data = response.json()
        except ValueError:
            data = None
        if track_delivery and (
            response.status_code >= 500
            or not isinstance(data, dict)
            or not isinstance(data.get("ok"), bool)
        ):
            raise TelegramDeliveryUncertain(
                f"Telegram teslimi doğrulanamadı (HTTP {response.status_code})."
            )
        return _parse_telegram_payload(data, response.status_code)
    except requests.RequestException as exc:
        if track_delivery and not isinstance(exc, requests.ConnectTimeout):
            raise TelegramDeliveryUncertain(
                f"Telegram teslimi doğrulanamadı: {type(exc).__name__}."
            ) from exc
        status = exc.response.status_code if exc.response is not None else None
        suffix = f" (HTTP {status})" if status else ""
        return False, f"Telegram bağlantı hatası: {exc.__class__.__name__}{suffix}", None
    except ValueError:
        return False, "Telegram geçersiz bir yanıt döndürdü.", None


def _send(method, payload, *, files=None, track_delivery=False):
    with file_lock("telegram-send"):
        with Session(engine) as db:
            if not telegram_notifications_enabled(db):
                return False, NOTIFICATIONS_DISABLED, None
        token, chat_id = _telegram_credentials()
        if not token or not chat_id:
            return False, "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID tanımlı değil.", None
        payload["chat_id"] = chat_id
        if files:
            return _post(token, method, data=payload, files=files)
        return _post(token, method, timeout=10, track_delivery=track_delivery, json=payload)


def send_telegram_message_detailed(
    message: str, *, track_delivery=False
) -> tuple[bool, str | None, dict | None]:
    return _send("sendMessage", {"text": message}, track_delivery=track_delivery)


def send_telegram_file(
    filename: str, content: bytes, content_type: str, caption: str = ""
) -> tuple[bool, str | None, dict | None]:
    photo = content_type.startswith("image/")
    return _send(
        "sendPhoto" if photo else "sendDocument",
        {"caption": caption[:1024]},
        files={"photo" if photo else "document": (filename, content, content_type)},
    )


def delete_telegram_message(message_id: int) -> tuple[bool, str | None]:
    token, chat_id = _telegram_credentials()
    if not token or not chat_id:
        return False, "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID tanımlı değil."
    success, error, _ = _post(
        token, "deleteMessage", timeout=10, json={"chat_id": chat_id, "message_id": message_id}
    )
    return success, error


def configure_telegram_webhook() -> tuple[bool, str | None]:
    token, _ = _telegram_credentials()
    secret = get_telegram_webhook_secret()
    account = current_account.get()
    webhook_url = SETTINGS.telegram_webhook_url
    if account and not account.legacy and webhook_url:
        webhook_url = webhook_url.rstrip("/") + f"/{account.id}"
    if not token or not secret or not webhook_url:
        return False, "Telegram webhook ayarları eksik."
    success, error, _ = _post(
        token,
        "setWebhook",
        json={
            "url": webhook_url,
            "secret_token": secret,
            "allowed_updates": ["message"],
        },
    )
    return success, error


def ensure_telegram_webhook(force: bool = False):
    account = current_account.get()
    key = account.id if account else None
    last_attempt = _LAST_WEBHOOK_ATTEMPTS.get(key, 0)
    now = time.monotonic()
    if not force and (last_attempt == float("inf") or now - last_attempt < 900):
        return
    _LAST_WEBHOOK_ATTEMPTS[key] = now
    success, error = configure_telegram_webhook()
    if success:
        _LAST_WEBHOOK_ATTEMPTS[key] = float("inf")
    else:
        logging.getLogger(__name__).warning("Telegram webhook kurulumu ertelendi: %s", error)
