"""Read-only provider checks. Never send a statement or a Telegram message."""

import base64
import imaplib
import re
import ssl

import requests

from app.core.config import SETTINGS
from app.mail.imap_client import IMAP_PORT, IMAP_SERVER, mailbox_argument

IMAP_CHECK_TIMEOUT = 10


def folder_names(lines):
    def decode(match):
        part = match[1]
        if not part:
            return "&"
        return base64.b64decode(part + "===", altchars=b"+,").decode("utf-16-be")

    names = []
    for entry in lines or ():
        line, literal = entry if isinstance(entry, tuple) and len(entry) == 2 else (entry, None)
        if not isinstance(line, bytes):
            continue
        match = re.fullmatch(rb'\(([^)]*)\) (?:"[^"]*"|NIL) (.+)', line)
        if not match or b"\\noselect" in match[1].lower():
            continue
        try:
            raw = literal if isinstance(literal, bytes) else match[2]
            value = raw.decode("utf-8")
            if literal is None and value.startswith('"') and value.endswith('"'):
                value = re.sub(r"\\(.)", r"\1", value[1:-1])
            name = re.sub(r"&([A-Za-z0-9+,]*)-", decode, value) if raw.isascii() else value
            if name and not any(c in name for c in "\r\n\x00"):
                names.append(name)
        except ValueError:
            continue
    return names


def _mail(values):
    with imaplib.IMAP4_SSL(
        IMAP_SERVER, IMAP_PORT, timeout=IMAP_CHECK_TIMEOUT, ssl_context=ssl.create_default_context()
    ) as mail:
        mail.login(values["email_user"], values["email_password"].replace(" ", ""))
        status, lines = mail.list('""', "*")
        folders = folder_names(lines) if status == "OK" else []
        folder = values["mail_folder"]
        if not folder:
            return {"ok": False, "folders": folders, "message": "Gmail klasörünü seçin."}
        status, count = mail.select(mailbox_argument(folder), readonly=True)
        if status != "OK":
            return {
                "ok": False,
                "folders": folders,
                "message": "Klasör bulunamadı. Listeden seçin.",
            }
        size = count[0] if count else None
        message = (
            f"Klasörde {int(size)} ileti var."
            if size and size.isdigit()
            else "Klasöre erişim doğrulandı."
        )
        return {"ok": True, "folders": folders, "message": message}


def _response(result):
    if result.status_code != 200:
        return {}
    data = result.json()
    return data if isinstance(data, dict) else {}


def _http_error(status, message):
    if status == 429:
        return "İstek sınırına ulaşıldı. Daha sonra tekrar deneyin."
    if status >= 500:
        return "Servise geçici olarak ulaşılamıyor. Daha sonra tekrar deneyin."
    return message


def check_service(service, values):
    try:
        if service == "mail":
            return _mail(values)
        if service == "gemini":
            result = requests.get(
                f"https://generativelanguage.googleapis.com/v1beta/models/{SETTINGS.gemini_model}",
                headers={"x-goog-api-key": values["gemini_api_key"]},
                timeout=(4, 8),
                allow_redirects=False,
            )
            methods = _response(result).get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" in methods:
                return {"ok": True, "message": "Model erişimi doğrulandı."}
            error = "API anahtarını ve model erişimini kontrol edin."
        else:
            token = values["telegram_bot_token"]
            if not re.fullmatch(r"[0-9]+:[\w-]+", token, re.ASCII):
                return {"ok": False, "message": "Bot anahtarını kontrol edin."}
            result = requests.post(
                f"https://api.telegram.org/bot{token}/getChat",
                json={"chat_id": values["telegram_chat_id"]},
                timeout=(4, 8),
                allow_redirects=False,
            )
            if _response(result).get("ok") is True:
                return {"ok": True, "message": "Bot ve sohbet doğrulandı."}
            error = "Bot anahtarını ve sohbet kimliğini kontrol edin. Botla sohbeti başlatın."
        error = _http_error(result.status_code, error)
    except imaplib.IMAP4.abort:
        error = "Gmail bağlantısı kesildi. Tekrar deneyin."
    except imaplib.IMAP4.error:
        error = "Gmail adresini ve uygulama şifresini kontrol edin."
    except (requests.RequestException, OSError, ValueError):
        error = "Bağlantı kurulamadı. Ağınızı kontrol edip tekrar deneyin."
    return {"ok": False, "message": error}
