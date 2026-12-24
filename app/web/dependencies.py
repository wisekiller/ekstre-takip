import logging
import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.core.account_scope import current_account
from app.core.account_settings import gemini_service_key
from app.core.system_log import event
from app.persistence.database import Session, get_session
from app.web.security import active_session


def require_gemini():
    if not gemini_service_key():
        admin = current_account.get().role == "admin"
        detail = (
            "Ayarlar → Entegrasyonlar bölümüne Gemini API anahtarınızı girin."
            if admin
            else "Gemini yapılandırması eksik. Yöneticinizle iletişime geçin."
        )
        raise HTTPException(409, detail)


class AuthenticationRequired(Exception):
    pass


def require_page_login(request: Request):
    if current_account.get() is None or not active_session(request.session):
        request.session.clear()
        raise AuthenticationRequired()


def require_api_login(request: Request):
    if current_account.get() is None or not active_session(request.session):
        request.session.clear()
        event(
            "session_failed",
            logging.WARNING,
            operation="session",
            reason="session",
            http_status=401,
        )
        raise HTTPException(status_code=401, detail="Oturum sona erdi. Yeniden giriş yapın.")


def require_admin(request: Request):
    require_api_login(request)
    actor = current_account.get()
    if not actor or actor.role != "admin":
        event("access_denied", logging.WARNING, operation="admin", reason="access", http_status=403)
        raise HTTPException(status_code=403, detail="Bu işlem yönetici yetkisi gerektirir.")


async def require_csrf(request: Request):
    expected = request.session.get("notification_csrf_token", "")
    supplied = request.headers.get("X-CSRF-Token", "")
    content_type = request.headers.get("content-type", "").lower()
    if not supplied and (
        content_type.startswith("application/x-www-form-urlencoded")
        or "multipart/form-data" in content_type
    ):
        supplied = str((await request.form()).get("csrf_token", ""))
    if not expected or not secrets.compare_digest(supplied.encode(), expected.encode()):
        event("access_denied", logging.WARNING, operation="csrf", reason="csrf", http_status=400)
        raise HTTPException(status_code=400, detail="Geçersiz istek.")


PageLogin = Annotated[None, Depends(require_page_login)]
ApiLogin = Annotated[None, Depends(require_api_login)]
CsrfCheck = Annotated[None, Depends(require_csrf)]
DbSession = Annotated[Session, Depends(get_session)]
