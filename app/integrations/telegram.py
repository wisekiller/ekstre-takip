import hashlib
import hmac
import logging
import time

import requests

from app.core.account_scope import current_account, feature_allowed
from app.core.account_settings import integration_settings
from app.core.config import DEFAULTS, SETTINGS
from app.core.locking import file_lock
from app.core.permissions import Feature, disabled_features
from app.core.system_log import elapsed_ms, event
from app.persistence.database import GlobalSession, Session, engine
from app.persistence.models import AppSetting, AppUser

WEBHOOK_RETRY_SECONDS = 15 * 60
_LAST_WEBHOOK_ATTEMPTS = {}
NOTIFICATIONS_DISABLED = "Bu hesap için Telegram bildirimleri kapalı."


def telegram_access_current() -> bool:
    if not feature_allowed(Feature.TELEGRAM):
        return False
    account = current_account.get()
    if account is None:
        return True
    with GlobalSession(engine) as db:
        user = db.get(AppUser, account.id)
        return bool(
            user
            and user.active
            and not user.deletion_pending
            and Feature.TELEGRAM not in disabled_features(user.disabled_features)
        )


def telegram_notifications_enabled(db) -> bool:
    if not telegram_access_current():
        return False
    setting = db.get(AppSetting, "telegram_notifications_enabled")
    return (
        DEFAULTS["TELEGRAM_NOTIFICATIONS_ENABLED"] if setting is None else setting.value == "true"
    )


def telegram_chat_enabled(db) -> bool:
    setting = db.get(AppSetting, "telegram_chat_enabled")
    if setting is None:
        return DEFAULTS["TELEGRAM_CHAT_ENABLED"]
    return setting.value.strip().casefold() in {"1", "true", "yes", "on"}


def _parse_telegram_payload(data, status_code: int = 200):
    if not isinstance(data, dict):
        return False, "Telegram geçersiz bir yanıt döndürdü.", None
    if status_code >= 400 or not data.get("ok"):
        description = data.get("description") or "Telegram isteği başarısız oldu."
        suffix = f" (HTTP {status_code})" if status_code >= 400 else ""
        return False, f"{description}{suffix}", None
    return True, None, data.get("result")


def _telegram_credentials(settings=None) -> tuple[str, str]:
    if not feature_allowed(Feature.TELEGRAM):
        return "", ""
    if settings is None:
        settings = integration_settings()
    if not settings["telegram_enabled"]:
        return "", ""
    return settings["telegram_bot_token"], settings["telegram_chat_id"]


def telegram_target(settings=None):
    token, chat = _telegram_credentials(settings)
    bot_id, _, _ = token.partition(":")
    return f"{bot_id}:{chat}" if bot_id and chat else ""


def telegram_is_configured(settings=None) -> bool:
    token, chat_id = _telegram_credentials(settings)
    return bool(token and chat_id)


def get_telegram_webhook_secret() -> str:
    account = current_account.get()
    if account and not account.is_owner:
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


def _post(token, method, *, timeout=30, track_delivery=False, delivery=None, **kwargs):
    started = time.monotonic()
    diagnostic = delivery if delivery is not None else {}
    diagnostic.update(operation=method, timeout_seconds=timeout)
    if method == "setWebhook":
        diagnostic.update(retry_after_seconds=WEBHOOK_RETRY_SECONDS, state="deferred")
    try:
        result = _request_telegram(
            token,
            method,
            timeout=timeout,
            track_delivery=track_delivery,
            diagnostic=diagnostic,
            **kwargs,
        )
    except TelegramDeliveryUncertain as exc:
        if delivery is None:
            event(
                "uncertain", logging.ERROR, exc=exc, duration_ms=elapsed_ms(started), **diagnostic
            )
        raise
    if delivery is not None:
        return result
    diagnostic["duration_ms"] = elapsed_ms(started)
    if not result[0]:
        code = "telegram_webhook_failed" if method == "setWebhook" else "send_error"
        event(code, logging.WARNING, **diagnostic)
    elif method.startswith("send"):
        event("sent", **diagnostic)
    return result


def _telegram_reason(data, status):
    if not isinstance(data, dict):
        return "invalid_response" if status < 400 else None
    if data.get("ok"):
        return None
    description = data.get("description")
    if isinstance(description, str):
        for marker, reason in (
            ("bad webhook: failed to resolve host", "webhook_dns"),
            ("an https url must be provided", "webhook_https"),
            ("webhook can be set up only on ports", "webhook_port"),
            ("chat not found", "chat_missing"),
            ("bot was blocked by the user", "blocked"),
        ):
            if marker in description.lower():
                return reason
    if status >= 400:
        return None
    return "rejected" if data.get("ok") is False else "invalid_response"


def _request_telegram(token, method, *, timeout, track_delivery, diagnostic, **kwargs):
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/{method}", timeout=timeout, **kwargs
        )
        diagnostic["http_status"] = response.status_code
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
        if response.status_code == 429 and isinstance(data, dict):
            parameters = data.get("parameters")
            delay = parameters.get("retry_after") if isinstance(parameters, dict) else None
            if type(delay) is int and 0 < delay <= 604800:
                diagnostic["retry_after_seconds"] = delay
        diagnostic["reason"] = _telegram_reason(data, response.status_code)
        return _parse_telegram_payload(data, response.status_code)
    except requests.RequestException as exc:
        if track_delivery and not isinstance(exc, requests.ConnectTimeout):
            raise TelegramDeliveryUncertain(
                f"Telegram teslimi doğrulanamadı: {type(exc).__name__}."
            ) from exc
        status = exc.response.status_code if exc.response is not None else None
        diagnostic.update(exc=exc, http_status=status)
        suffix = f" (HTTP {status})" if status else ""
        return False, f"Telegram bağlantı hatası: {exc.__class__.__name__}{suffix}", None
    except ValueError as exc:
        diagnostic.update(exc=exc, reason="invalid_response")
        return False, "Telegram geçersiz bir yanıt döndürdü.", None


def _send(method, payload, *, files=None, track_delivery=False, delivery=None):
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
        return _post(
            token,
            method,
            timeout=10,
            track_delivery=track_delivery,
            delivery=delivery,
            json=payload,
        )


def send_telegram_message_detailed(
    message: str, *, track_delivery=False, delivery=None
) -> tuple[bool, str | None, dict | None]:
    return _send("sendMessage", {"text": message}, track_delivery=track_delivery, delivery=delivery)


def send_telegram_file(
    filename: str, content: bytes, content_type: str, caption: str = ""
) -> tuple[bool, str | None, dict | None]:
    photo = content_type.startswith("image/")
    return _send(
        "sendPhoto" if photo else "sendDocument",
        {"caption": caption[:1024]},
        files={"photo" if photo else "document": (filename, content, content_type)},
    )


def delete_telegram_message(message_id: int, expected_chat: str) -> tuple[bool, str | None]:
    token, chat_id = _telegram_credentials()
    if not token or not chat_id:
        return False, "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID tanımlı değil."
    if chat_id != expected_chat:
        return False, "Mesaj farklı bir Telegram sohbetine ait."
    success, error, _ = _post(
        token, "deleteMessage", timeout=10, json={"chat_id": chat_id, "message_id": message_id}
    )
    return success, error


def configure_telegram_webhook() -> tuple[bool, str | None]:
    token, _ = _telegram_credentials()
    secret = get_telegram_webhook_secret()
    account = current_account.get()
    webhook_url = SETTINGS.telegram_webhook_url
    if account and not account.is_owner and webhook_url:
        webhook_url = webhook_url.rstrip("/") + f"/{account.id}"
    if not token or not secret or not webhook_url:
        if token:
            event(
                "telegram_webhook_failed",
                logging.WARNING,
                operation="setWebhook",
                reason="webhook_url" if not webhook_url else "webhook_secret",
                state="deferred",
                retry_after_seconds=WEBHOOK_RETRY_SECONDS,
            )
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
    if not force and (last_attempt == float("inf") or now - last_attempt < WEBHOOK_RETRY_SECONDS):
        return
    if not telegram_is_configured():
        return
    _LAST_WEBHOOK_ATTEMPTS[key] = now
    success, _ = configure_telegram_webhook()
    if success:
        _LAST_WEBHOOK_ATTEMPTS[key] = float("inf")
