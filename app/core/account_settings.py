import base64
import hashlib
import hmac
import json
import os
from datetime import time

from cryptography.fernet import Fernet
from sqlmodel import Session, select

from app.core.account_scope import account_scope, current_account
from app.core.config import APP_USER, DEFAULTS, EDITABLE_PARAMETER_DEFAULTS, SETTINGS, runtime_clock
from app.persistence.database import engine
from app.persistence.models import AccountIntegration, AppSetting, AppUser

SECRET_FIELDS = {"gemini_api_key", "email_password", "telegram_bot_token"}
PANEL_NAME_KEY = "global_panel_name"


def _cipher(user_id: int):
    secret = os.environ.get("INTEGRATION_ENCRYPTION_KEY") or SETTINGS.secret_key
    key = hmac.new(secret.encode(), f"ekstre:hesap:{user_id}".encode(), hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def integration_settings():
    actor = current_account.get()
    if actor:
        with Session(engine) as db:
            record = db.get(AccountIntegration, actor.id)
            if record:
                settings = json.loads(_cipher(actor.id).decrypt(record.encrypted_settings.encode()))
                settings.setdefault("card_owners_enabled", bool(settings.get("card_owners")))
                return _resolve_legacy_owners(settings)
    result = {
        "gemini_api_key": "",
        "email_user": "",
        "email_password": "",
        "mail_folder": DEFAULTS["MAIL_FOLDER"],
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "app_name": SETTINGS.app_name,
        "card_owners": {},
        "card_owners_enabled": False,
        **{key.lower(): value for key, value in EDITABLE_PARAMETER_DEFAULTS.items()},
    }
    if actor is None or actor.legacy:
        for key in (
            "gemini_api_key",
            "email_user",
            "email_password",
            "telegram_bot_token",
            "telegram_chat_id",
        ):
            result[key] = getattr(SETTINGS, key)
        result["card_owners"] = dict(SETTINGS.card_owners)
        result["card_owners_enabled"] = bool(result["card_owners"])
        result["mail_folder"] = SETTINGS.mail_folder
        result.update(
            {
                key.lower(): runtime_clock(key).strftime("%H:%M")
                for key in EDITABLE_PARAMETER_DEFAULTS
            }
        )
    return _resolve_legacy_owners(result)


def _resolve_legacy_owners(settings):
    owners = settings.get("card_owners", {})
    legacy = [card for card in owners if card.isdigit()]
    if legacy:
        from app.persistence.database import account_session
        from app.persistence.models import Statement
        from app.statements.banks import bank_key

        if current_account.get() is None:
            return settings
        with account_session() as db:
            pairs = db.exec(
                select(Statement.card_last_4, Statement.bank_name)
                .where(Statement.card_last_4.in_(legacy))
                .distinct()
            ).all()
        for card in legacy:
            keys = {bank_key(name) for suffix, name in pairs if suffix == card and bank_key(name)}
            if len(keys) == 1:
                owners.setdefault(f"{keys.pop()}:{card}", owners.pop(card))
    return settings


PDF_LIMIT_KEY = "global_pdf_max_pages"


def pdf_page_limit() -> int:
    with Session(engine) as db:
        record = db.get(AppSetting, PDF_LIMIT_KEY)
        return int(record.value) if record else SETTINGS.pdf_max_pages


def shared_panel_name() -> str:
    with Session(engine) as db:
        setting = db.get(AppSetting, PANEL_NAME_KEY)
        return (setting.value if setting else "") or SETTINGS.app_name


def migrate_panel_name(db, legacy_settings):
    if db.get(AppSetting, PANEL_NAME_KEY) is None:
        previous_name = (legacy_settings.get("app_name") or "").strip()
        if previous_name and previous_name != SETTINGS.app_name:
            db.add(AppSetting(key=PANEL_NAME_KEY, value=previous_name))
            db.commit()


def save_integration_settings(
    values, *, panel_name: str | None = None, pdf_limit: int | None = None
):
    account = current_account.get()
    if not account:
        raise RuntimeError("Hesap oturumu gerekli.")
    encrypted = (
        _cipher(account.id).encrypt(json.dumps(values, ensure_ascii=False).encode()).decode()
    )
    with Session(engine) as db:
        record = db.get(AccountIntegration, account.id)
        if record:
            record.encrypted_settings = encrypted
        else:
            db.add(AccountIntegration(user_id=account.id, encrypted_settings=encrypted))
        if pdf_limit is not None:
            if account.role != "admin" or pdf_limit < 1:
                raise ValueError("Geçersiz PDF sınırı.")
            db.merge(AppSetting(key=PDF_LIMIT_KEY, value=str(pdf_limit)))
        if panel_name is not None:
            setting = db.get(AppSetting, PANEL_NAME_KEY)
            if setting:
                setting.value = panel_name
            else:
                db.add(AppSetting(key=PANEL_NAME_KEY, value=panel_name))
        db.commit()


def account_clock(key: str):
    return time.fromisoformat(integration_settings()[key.lower()])


def active_card_owners():
    settings = integration_settings()
    return settings["card_owners"] if settings["card_owners_enabled"] else {}


def gemini_service_key():
    account = current_account.get()
    if account is None or account.legacy:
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
