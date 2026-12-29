import base64
import hashlib
import hmac
import json
import os
from datetime import time

from cryptography.fernet import Fernet
from sqlmodel import Session, select

from app.core.account_scope import account_scope, current_account
from app.core.config import (
    APP_USER,
    DEFAULTS,
    EDITABLE_PARAMETER_DEFAULTS,
    SETTINGS,
    runtime_clock,
)
from app.persistence.database import engine
from app.persistence.models import AccountIntegration, AppUser

SECRET_FIELDS = {"gemini_api_key", "email_password", "telegram_bot_token"}


def account_cipher(user_id: int, purpose: str = "hesap"):
    secret = os.environ.get("INTEGRATION_ENCRYPTION_KEY") or SETTINGS.secret_key
    key = hmac.new(secret.encode(), f"ekstre:{purpose}:{user_id}".encode(), hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def integration_settings():
    actor = current_account.get()
    if actor:
        with Session(engine) as db:
            record = db.get(AccountIntegration, actor.id)
            if record:
                values = json.loads(
                    account_cipher(actor.id).decrypt(record.encrypted_settings.encode())
                )
                if not isinstance(values, dict):
                    raise TypeError("Geçersiz hesap ayarları.")
                # A key restored after an upgrade can unlock previously unreadable settings.
                if "mail_enabled" not in values or "telegram_enabled" not in values:
                    return _account_preferences(values)
                return values
    result = {
        "gemini_api_key": "",
        "email_user": "",
        "email_password": "",
        "mail_folder": DEFAULTS["MAIL_FOLDER"],
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        **{key.lower(): value for key, value in EDITABLE_PARAMETER_DEFAULTS.items()},
    }
    if actor is None or actor.is_owner:
        for key in (
            "gemini_api_key",
            "email_user",
            "email_password",
            "telegram_bot_token",
            "telegram_chat_id",
        ):
            result[key] = getattr(SETTINGS, key)
        result["mail_folder"] = SETTINGS.mail_folder
        result.update(
            {
                key.lower(): runtime_clock(key).strftime("%H:%M")
                for key in EDITABLE_PARAMETER_DEFAULTS
            }
        )
    return _account_preferences(result)


def mail_ready(settings):
    return bool(
        settings.get("mail_enabled", True)
        and settings.get("email_user", "").strip()
        and settings.get("email_password", "").strip()
    )


def _account_preferences(settings):
    if not isinstance(settings, dict):
        raise TypeError("Geçersiz hesap ayarları.")
    settings.pop("app_name", None)
    # Eski hesaplarda açık bir tercih yoksa mevcut bağlantıyı koru.
    settings.setdefault("mail_enabled", mail_ready(settings))
    settings.setdefault(
        "telegram_enabled",
        bool(settings.get("telegram_bot_token") and settings.get("telegram_chat_id"))
        or DEFAULTS["TELEGRAM_ENABLED"],
    )
    return settings


def save_integration_settings(values):
    account = current_account.get()
    if not account:
        raise RuntimeError("Hesap oturumu gerekli.")
    encrypted = (
        account_cipher(account.id)
        .encrypt(json.dumps(_account_preferences(dict(values)), ensure_ascii=False).encode())
        .decode()
    )
    with Session(engine) as db:
        record = db.get(AccountIntegration, account.id)
        if record:
            record.encrypted_settings = encrypted
        else:
            db.add(AccountIntegration(user_id=account.id, encrypted_settings=encrypted))
        db.commit()


def account_clock(key: str):
    return time.fromisoformat(integration_settings()[key.lower()])


def gemini_service_key():
    account = current_account.get()
    if account is None or account.is_owner:
        return integration_settings()["gemini_api_key"].strip()
    if account.role == "admin":
        own_key = integration_settings()["gemini_api_key"].strip()
        if own_key:
            return own_key
    with Session(engine) as db:
        administrator = db.exec(select(AppUser).where(AppUser.username == APP_USER)).first()
    if administrator is None:
        return ""
    with account_scope(administrator):
        return integration_settings()["gemini_api_key"].strip()
