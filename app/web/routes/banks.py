"""Hesaba özel banka tanımları ve logo yönetimi."""

import asyncio
import re
import socket
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import text
from sqlmodel import select

from app.core.account_settings import integration_settings
from app.core.locking import file_lock
from app.persistence.bank_catalog import read_catalog, store_bank
from app.persistence.database import account_session
from app.persistence.models import CardBankName, CardClosure, Statement
from app.persistence.statement_files import queue_archive_refresh
from app.statements.bank_logos import (
    MAX_LOGO_BYTES,
    bank_icon,
    convert_logo,
    default_icon,
    logo_path,
    valid_logo_key,
    write_logo,
)
from app.statements.banks import (
    bank_key,
    bank_names,
    bank_settings,
    base_key,
    brand_parts,
    shared_tokens,
)
from app.web.dependencies import require_api_login, require_csrf

router = APIRouter(prefix="/settings/banks", dependencies=[Depends(require_api_login)])


@router.get("")
def list_banks():
    rows = []
    for key, row in bank_settings().items():
        icon = bank_icon(key)
        rows.append(
            {
                "name": row["name"],
                "active": row["active"],
                "revision": row["revision"],
                "identifiers": [v for v in row["identifiers"] if v not in row["fixed_identifiers"]],
                "fixed_identifiers": row["fixed_identifiers"],
                "key": key,
                "builtin": row["builtin"],
                "icon": icon,
                "default_icon": default_icon(key),
                "original_name": row["original_name"],
                "domain": row["official_domain"],
                "custom_icon": icon.startswith("/settings/"),
            }
        )
    return {"banks": rows, "shared_brands": list(bank_settings().shared)}


@router.get("/{key}/logo")
def get_logo(key: str):
    if key in bank_names(include_inactive=True):
        try:
            with logo_path(key).open("rb") as stream:
                data = stream.read(MAX_LOGO_BYTES + 1)
            if len(data) <= MAX_LOGO_BYTES and data.startswith(b"\x89PNG\r\n\x1a\n"):
                return Response(
                    data, media_type="image/png", headers={"Cache-Control": "private, no-store"}
                )
        except (ValueError, OSError):
            pass
    raise HTTPException(404, "Logo bulunamadı.")


def _names(values):
    return list(dict.fromkeys(" ".join(part.split()) for part in values if part.strip()))


def _references(db):
    keys = set(db.exec(select(CardBankName.bank_key)))
    keys.update(db.exec(select(CardClosure.bank_key)))
    keys.update(db.exec(select(CardClosure.replacement_bank_key)))
    keys.update(bank_key(name) for name in db.exec(select(Statement.bank_name).distinct()))
    keys.update(k.partition(":")[0] for k in integration_settings().get("card_owners", {}))
    return keys


def _clean_domain(value):
    value = value.strip().lower()
    return value.removeprefix("www.") if value != "www." else value


def _validate_domain(domain, key, settings):
    if not domain:
        return
    if len(domain) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain
    ):
        raise ValueError("Geçersiz alan adı. Örneğin banka.com.tr")
    if any(other != key and row["official_domain"] == domain for other, row in settings.items()):
        raise ValueError("Bu alan adı başka bir bankaya ait.")


@router.post("/check-domain", dependencies=[Depends(require_csrf)])
async def check_domain(domain: Annotated[str, Form()] = "", key: Annotated[str, Form()] = ""):
    domain = _clean_domain(domain)
    if not domain:
        return {"valid": True}
    try:
        _validate_domain(domain, key, bank_settings())
    except ValueError:
        return {"valid": False}
    # Sadece tam alan adını çöz. Bu adrese HTTP bağlantısı kurma.
    try:
        lookup = asyncio.get_running_loop().getaddrinfo(domain + ".", None, type=socket.SOCK_STREAM)
        return {"valid": bool(await asyncio.wait_for(lookup, timeout=3))}
    except socket.gaierror as exc:
        return {"valid": False if exc.errno == socket.EAI_NONAME else None}
    except (TimeoutError, OSError):
        return {"valid": None}


def _validate(key, row, settings, references):
    shared = shared_tokens(settings)
    reserved = {base_key(ref) for ref in references if ref and ref != key}
    reserved.update(token for token, target in settings.old_keys.items() if target != key)
    for other, entry in settings.items():
        if other == key:
            continue
        reserved.update(
            base_key(v)
            for v in (
                other,
                entry["name"],
                entry["original_name"],
                *entry["previous"],
                *entry["identifiers"],
            )
        )
    reserved_rules = {brand_parts(token, shared) for token in reserved}
    qualified_prefixes = {prefix for prefix, brand in reserved_rules if brand and prefix}
    _validate_domain(row["official_domain"], key, settings)
    if len(row["identifiers"]) - len(row["fixed_identifiers"]) > 20:
        raise ValueError("En fazla 20 alternatif ad ve kart markası ekleyebilirsiniz.")
    for label in [row["name"], *row["identifiers"]]:
        token = base_key(label)
        if (
            not token
            or len(token) < 2
            or len(label) > 64
            or not re.fullmatch(r"[\w .&'’+-]+", label)
        ):
            raise ValueError(
                "Banka ve kart adları 2–64 karakter olmalı ve geçersiz işaret içermemeli."
            )
        if token in shared:
            raise ValueError(f"“{label}” ortak kart markası. Banka adını da ekleyin.")
        prefix, brand = brand_parts(token, shared)
        if (
            (prefix, brand) in reserved_rules
            or (brand and prefix in reserved)
            or (not brand and prefix in qualified_prefixes)
        ):
            raise ValueError(f"“{label}” başka bir bankada kullanılıyor.")


def _new_bank(settings, name, action):
    key = settings.old_keys.get(base_key(name), base_key(name))
    if action != "save" or key in settings or not valid_logo_key(key):
        raise ValueError("Geçerli ve benzersiz bir banka adı girin.")
    if sum(not row["builtin"] for row in settings.values()) >= 100:
        raise ValueError("Banka sınırına ulaşıldı.")
    settings[key] = {
        "name": name,
        "original_name": name,
        "builtin": False,
        "active": True,
        "logo": "",
        "identifiers": [],
        "fixed_identifiers": [],
        "official_domain": "",
        "previous": [],
    }
    return key


def _delete_bank(db, key, row):
    if row["builtin"]:
        raise ValueError("Hazır banka silinemez.")
    if key in _references(db):
        raise ValueError("Bu banka kullanımda olduğu için silinemez.")
    db.connection().exec_driver_sql("DELETE FROM banks WHERE bank_key=?", (key,))


def _update(db, settings, key, name, identifiers, domain, action, replace_rules):
    name = " ".join(name.split())
    if not key:
        key = _new_bank(settings, name, action)
    if key not in settings:
        raise ValueError("Banka bulunamadı.")
    row = settings[key]
    if action == "delete":
        _delete_bank(db, key, row)
        return key
    if action == "enable" and not row["active"]:
        db.connection().exec_driver_sql("UPDATE banks SET is_active=1 WHERE bank_key=?", (key,))
        return key
    if action != "save":
        raise ValueError("Geçersiz işlem.")
    if replace_rules or identifiers:
        row["identifiers"] = _names([*row["fixed_identifiers"], *identifiers])
    if domain is not None:
        row["official_domain"] = _clean_domain(domain)
    if name != row["name"]:
        previous = base_key(row["name"])
        if previous not in row["previous"]:
            row["previous"].append(previous)
        queue_archive_refresh(db)
    row["name"] = name
    _validate(key, row, settings, _references(db))
    store_bank(db.connection(), key, row)
    return key


async def _reject_legacy_fields(request: Request):
    # Eski bir sekmenin tanımları sessizce silmesine izin verme.
    form = await request.form()
    if {"aliases", "brands", "domains"}.intersection(form) or form.get("action") == "reset":
        raise HTTPException(400, "Banka ayarları değişti. Sayfayı yenileyip tekrar deneyin.")


def _commit_with_logo(db, key, action, image, reset_logo):
    path = None
    if action == "delete" or (action == "save" and (image or reset_logo)):
        path = logo_path(key)
        before = path.read_bytes() if path.is_file() else None
        write_logo(path, image if action == "save" else None)
    try:
        db.commit()
    except Exception:
        if path:
            write_logo(path, before)
        raise


@router.post("", dependencies=[Depends(require_csrf), Depends(_reject_legacy_fields)])
def save_bank(
    *,
    key: Annotated[str, Form()] = "",
    name: Annotated[str, Form()] = "",
    identifiers: Annotated[list[str], Form(default_factory=list)],
    domain: Annotated[list[str], Form(default_factory=list)],
    action: Annotated[str, Form()] = "save",
    logo: UploadFile | None = None,
    reset_logo: Annotated[bool, Form()] = False,
    replace_rules: Annotated[bool, Form()] = False,
    rules_version: Annotated[str, Form()] = "",
    revision: Annotated[str, Form()] = "",
):
    try:
        if replace_rules and rules_version != "2":
            raise ValueError("Banka ayarları değişti. Sayfayı yenileyip tekrar deneyin.")
        image = None
        if logo:
            data = logo.file.read(MAX_LOGO_BYTES + 1)
            if len(data) > MAX_LOGO_BYTES:
                raise HTTPException(413, "Logo en fazla 2 MB olabilir.")
            image = convert_logo(data)
        with file_lock("pdf-processing"), account_session() as db:
            settings = read_catalog(db.connection())
            # Aynı hesap kilidi altında sürümü kontrol et ve yaz. Logo ve silme de korunur.
            if key and (not revision or settings.get(key, {}).get("revision") != revision):
                raise HTTPException(
                    409, "Banka kaydı değişti. Banka Yönetimi’ni kapatıp yeniden açın."
                )
            if len(domain) > 1:
                raise ValueError("Yalnızca bir resmî alan adı girin. Gerekirse sayfayı yenileyin.")
            key = _update(
                db,
                settings,
                key,
                name,
                identifiers,
                domain[0] if domain else None,
                action,
                replace_rules,
            )
            if action != "delete":
                db.connection().exec_driver_sql(
                    "UPDATE banks SET revision=lower(hex(randomblob(16))) WHERE bank_key=?", (key,)
                )
            db.exec(text("UPDATE dashboard_revision SET revision = revision + 1 WHERE id = 1"))
            _commit_with_logo(db, key, action, image, reset_logo)
        bank_settings(refresh=True)
        return {"key": key, **list_banks()}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            500, "Logo kaydedilemedi. Klasör izinlerini ve boş alanı kontrol edin."
        ) from exc
