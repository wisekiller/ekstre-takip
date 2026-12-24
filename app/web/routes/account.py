import logging
import secrets
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.core.account_scope import account_scope, current_account
from app.core.auth import authenticate_user, update_password
from app.core.config import MIN_PASSWORD_LENGTH
from app.core.locking import file_lock
from app.core.system_log import event
from app.persistence.activity import get_client_ip
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.database import engine
from app.web.dependencies import CsrfCheck, PageLogin
from app.web.security import (
    active_session,
    clear_login_attempts,
    close_session,
    open_session,
    reserve_login,
    touch_session,
)
from app.web.templates import templates

router = APIRouter()


@router.post("/session/activity")
def session_activity(request: Request, _: PageLogin, csrf: CsrfCheck):
    touch_session(request.session)
    return {"ok": True}


@router.get("/login")
def login_page(request: Request):
    if active_session(request.session):
        return RedirectResponse(url="/", status_code=303)
    csrf_token = request.session.get("login_csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        request.session["login_csrf_token"] = csrf_token
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "error": (
                "Giriş sayfasının güvenlik süresi doldu. Lütfen bilgilerinizi yeniden girin."
                if request.query_params.get("expired") == "1"
                else None
            ),
            "success": request.query_params.get("password_changed") == "1",
            "csrf_token": csrf_token,
        },
    )


@router.post("/login")
def login_submit(
    request: Request,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()],
    remember: Annotated[bool, Form()] = False,
):
    expected_csrf_token = request.session.get("login_csrf_token")
    if not expected_csrf_token or not secrets.compare_digest(
        csrf_token.encode(), expected_csrf_token.encode()
    ):
        request.session.pop("login_csrf_token", None)
        return RedirectResponse(url="/login?expired=1", status_code=303)

    ip = get_client_ip(request)
    if len(username) > 100 or len(password) > 1024:
        raise HTTPException(400, "Giriş bilgileri çok uzun.")
    form_context = {
        "csrf_token": expected_csrf_token,
        "submitted_username": username,
        "remember_selected": remember,
    }
    if not reserve_login(ip, username):
        event(
            "login_failed",
            logging.WARNING,
            operation="login",
            reason="login_limit",
            http_status=429,
        )
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                **form_context,
                "error": "Çok fazla giriş denemesi yapıldı. Lütfen 15 dakika sonra tekrar deneyin.",
            },
            status_code=429,
        )

    user = authenticate_user(engine, username, password)
    if user:
        with account_scope(user):
            write_activity_log(
                "login.ok",
                "",
                request,
                username=username,
            )
        with file_lock("auth-users"):
            if not open_session(request.session, user, remember):
                raise HTTPException(409, "Şifre değişti. Yeniden giriş yapın.")
        clear_login_attempts(ip, user.username)
        request.session["login_arrival"] = True
        return RedirectResponse(url="/", status_code=303)

    event("login_failed", logging.WARNING, operation="login", reason="auth", http_status=401)
    return templates.TemplateResponse(
        request,
        "login.html",
        {**form_context, "error": "Hatalı kullanıcı adı veya şifre."},
        status_code=401,
    )


@router.post("/logout")
def logout(request: Request, _: PageLogin, csrf: CsrfCheck):
    write_activity_log("login.logout", "", request)
    close_session(request.session)
    return RedirectResponse(url="/login", status_code=303)


@router.post("/change-password")
def change_password(
    request: Request,
    current_password: Annotated[str, Form()],
    new_password: Annotated[str, Form()],
    confirm_password: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()],
    _: PageLogin,
):
    wants_json = request.headers.get("x-requested-with") == "XMLHttpRequest"
    expected_token = request.session.get("password_csrf_token")
    if not expected_token or not secrets.compare_digest(
        csrf_token.encode(), expected_token.encode()
    ):
        raise HTTPException(status_code=400, detail="Geçersiz istek.")
    if (
        not MIN_PASSWORD_LENGTH <= len(new_password) <= 1024
        or len(current_password) > 1024
        or new_password != confirm_password
    ):
        write_activity_log("password.rejected", "Yeni şifre doğrulaması başarısız.", request)
        if wants_json:
            return JSONResponse(
                {
                    "ok": False,
                    "detail": f"Yeni şifreler aynı olmalı ve en az {MIN_PASSWORD_LENGTH} karakter içermeli.",
                },
                status_code=400,
            )
        return RedirectResponse(url="/?password_error=1", status_code=303)

    user = update_password(engine, current_account.get().username, current_password, new_password)
    if not user:
        write_activity_log("password.rejected", "Mevcut şifre hatalı.", request)
        if wants_json:
            return JSONResponse({"ok": False, "detail": "Mevcut şifre hatalı."}, status_code=400)
        return RedirectResponse(url="/?password_error=2", status_code=303)

    write_activity_log("password.saved", "", request)
    request.session.clear()
    if wants_json:
        return {"ok": True, "message": "Şifreniz başarıyla güncellendi.", "redirect": "/login"}
    return RedirectResponse(url="/login?password_changed=1", status_code=303)
