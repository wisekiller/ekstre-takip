import logging
import re
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlmodel import select
from starlette.concurrency import run_in_threadpool

from app.core.account_scope import current_account
from app.core.config import MAX_UPLOAD_SIZE, SETTINGS
from app.core.locking import file_lock
from app.integrations.pdf import is_pdf_content
from app.jobs.queue import ensure_job_permission
from app.persistence.activity import get_client_ip as resolve_client_ip
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.database import account_session
from app.persistence.models import ActivityLog, CardClosure, Statement
from app.persistence.models.common import utcnow
from app.persistence.statement_files import archive_digest
from app.statements.banks import selectable_bank
from app.statements.card_status import card_statement_dates, latest_card_statement_dates
from app.statements.changes import history_page
from app.statements.editing import edit_statement_locked, editor_data, review_statement_locked
from app.statements.management import (
    InvalidStatementReviewError,
    StatementConflictError,
    StatementNotFoundError,
    delete_statements_locked,
    get_valid_file_path,
    persist_uploaded_pdf,
)
from app.statements.validation import (
    bank_identity,
    is_valid_iso_date,
    normalize_bank_name,
    statement_needs_review,
)
from app.web.dependencies import CsrfCheck, DbSession, PageLogin, require_gemini
from app.web.schemas import StatementEdit

router = APIRouter()


def _replacement_number(action, closure_mode, final_statement_expected, replacement_card_last_4):
    if action == "close" and closure_mode is None and final_statement_expected is None:
        raise HTTPException(422, "Kartı kapatma veya yeni karta aktarma seçeneğini seçin.")
    replacement = (
        (replacement_card_last_4 or "").strip()
        if action == "close" and closure_mode == "transfer"
        else None
    )
    if replacement is not None and not re.fullmatch(r"[0-9]{4}", replacement):
        raise HTTPException(422, "Yeni kartın son dört hanesini girin.")
    return replacement


def _validate_transfer(session, bank_key, replacement, cutoff, dates):
    if not cutoff:
        raise HTTPException(409, "Aktarım için eski kartın geçerli bir hesap kesim tarihi olmalı.")
    existing_transfer = session.exec(
        select(CardClosure).where(
            CardClosure.replacement_card_last_4 == replacement,
            CardClosure.replacement_bank_key == bank_key,
        )
    ).first()
    if existing_transfer or session.get(CardClosure, (bank_key, replacement)):
        raise HTTPException(409, "Yeni kart kapalı veya başka bir kart aktarımına bağlı.")
    if any(
        item.card_last_4 == replacement
        and is_valid_iso_date(item.statement_date)
        and item.statement_date <= cutoff
        for item in dates
    ):
        raise HTTPException(
            409,
            "Bu kartın aynı bankada önceki ekstreleri var. Yeni kartı kontrol edin.",
        )


@router.post("/statements/{statement_id}/card-status")
def change_card_status(
    statement_id: int,
    request: Request,
    action: Annotated[Literal["close", "open"], Form()],
    closure_mode: Annotated[
        Literal["close", "close_without_final", "transfer"] | None, Form()
    ] = None,
    replacement_card_last_4: Annotated[str | None, Form()] = None,
    final_statement_expected: Annotated[bool | None, Form()] = None,
    year: Annotated[int | None, Form(ge=1, le=9999)] = None,
    *,
    _: PageLogin,
    csrf: CsrfCheck,
):
    replacement = _replacement_number(
        action, closure_mode, final_statement_expected, replacement_card_last_4
    )
    message = None
    with (
        file_lock("pdf-processing"),
        file_lock("notification-delivery"),
        account_session() as session,
    ):
        statement = session.get(Statement, statement_id)
        if statement is None:
            raise HTTPException(404, "Ekstre bulunamadı.")
        card = statement.card_last_4
        if statement_needs_review(statement) or not card or len(card) != 4 or not card.isdigit():
            raise HTTPException(
                400, "Kart takibini değiştirmeden önce ekstre bilgilerini doğrulayın."
            )
        if replacement == card:
            raise HTTPException(422, "Yeni kartın son dört hanesi eski karttan farklı olmalı.")
        bank_key = bank_identity(statement.bank_name)[1]
        closure = session.get(CardClosure, (bank_key, card))
        if action == "open" and closure is not None:
            session.delete(closure)
            message = "Kart takibi yeniden açıldı"
        elif action == "close" and closure is None:
            dates = card_statement_dates(session, [card, replacement] if replacement else [card])
            dates = [item for item in dates if bank_identity(item.bank_name)[1] == bank_key]
            latest = latest_card_statement_dates(dates)
            cutoff = latest.get(card)
            if replacement:
                _validate_transfer(session, bank_key, replacement, cutoff, dates)
            session.add(
                CardClosure(
                    bank_key=bank_key,
                    card_last_4=card,
                    final_statement_expected=replacement is None
                    and closure_mode != "close_without_final",
                    statement_date_at_close=cutoff,
                    closed_at=utcnow(),
                    replacement_card_last_4=replacement,
                    replacement_bank_key=bank_key if replacement else None,
                )
            )
            message = (
                f"Ekstre takibi •••• {replacement} numaralı karta aktarıldı"
                if replacement
                else "Kart takibi kapatıldı"
            )
        if message:
            session.commit()
    if message:
        write_activity_log(message, f"Kart: •••• {card}", request)
    redirect_url = f"/?year={year}" if year else "/"
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        feedback = message or (
            "Kart takibi zaten kapalı" if action == "close" else "Kart takibi zaten açık"
        )
        return {"ok": True, "redirect": redirect_url, "message": f"{feedback}."}
    return RedirectResponse(url=redirect_url, status_code=303)


@router.post("/upload")
async def upload_pdf(
    request: Request,
    file: Annotated[UploadFile, File()],
    _: PageLogin,
    csrf: CsrfCheck,
):
    ensure_job_permission("upload")
    await run_in_threadpool(require_gemini)
    if file.size is not None and file.size > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=413, detail=f"Dosya boyutu {SETTINGS.max_upload_mb} MB sınırını aşamaz."
        )

    original_name = Path(file.filename or "ekstre.pdf").name
    if not original_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Yalnızca PDF dosyaları yüklenebilir.")
    if file.content_type and file.content_type not in (
        "application/pdf",
        "application/octet-stream",
    ):
        raise HTTPException(status_code=415, detail="Dosyanın içerik türü PDF değil.")

    content = await file.read(MAX_UPLOAD_SIZE + 1)
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=413, detail=f"Dosya boyutu {SETTINGS.max_upload_mb} MB sınırını aşamaz."
        )
    if not is_pdf_content(content):
        raise HTTPException(status_code=415, detail="Dosya geçerli bir PDF imzası taşımıyor.")

    job_id = await run_in_threadpool(
        persist_uploaded_pdf,
        content,
        original_name,
        request,
    )
    return JSONResponse({"ok": True, "job_id": job_id}, status_code=202)


@router.get("/statements/{statement_id}/edit")
def get_statement_edit(statement_id: int, _: PageLogin, session: DbSession):
    try:
        return JSONResponse(
            editor_data(session, statement_id), headers={"Cache-Control": "no-store"}
        )
    except StatementNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except StatementConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/statements/{statement_id}/history")
def statement_history(
    statement_id: int, page: int = 1, oldest: bool = False, *, _: PageLogin, session: DbSession
):
    if session.get(Statement, statement_id) is None:
        raise HTTPException(404, "Ekstre bulunamadı.")
    return JSONResponse(
        history_page(session, statement_id, max(1, page), oldest),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/statements/{statement_id}/edit")
def save_statement_edit(
    statement_id: int, fields: StatementEdit, request: Request, _: PageLogin, csrf: CsrfCheck
):
    try:
        with (
            file_lock("pdf-processing"),
            file_lock("notification-delivery"),
            account_session() as session,
        ):
            warning = edit_statement_locked(session, statement_id, request, fields)
            if warning:
                return JSONResponse({"code": "confirmation", "detail": warning}, status_code=409)
    except StatementNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except StatementConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except InvalidStatementReviewError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "ok": True,
        "message": "Ekstre güncellendi.",
        "redirect": f"/?year={fields.statement_date[:4]}",
    }


@router.post("/review/{statement_id}")
def review_statement(
    statement_id: int,
    request: Request,
    bank_name: Annotated[str, Form()],
    card_last_4: Annotated[str, Form()],
    statement_date: Annotated[str, Form()],
    due_date: Annotated[str, Form()],
    next_statement_date: Annotated[str, Form()],
    total_debt: Annotated[str, Form()],
    manual_payment: Annotated[str | None, Form()] = None,
    *,
    session: DbSession,
    _: PageLogin,
    csrf: CsrfCheck,
):
    try:
        with file_lock("pdf-processing"), file_lock("notification-delivery"):
            review_statement_locked(
                statement_id,
                request,
                selectable_bank(bank_name),
                card_last_4,
                statement_date,
                due_date,
                next_statement_date,
                total_debt,
                session,
                manual_payment,
            )
    except StatementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StatementConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidStatementReviewError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    redirect_url = f"/?year={statement_date[:4]}"
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return {
            "ok": True,
            "message": "Ekstre bilgileri başarıyla güncellendi.",
            "redirect": redirect_url,
        }
    return RedirectResponse(url=redirect_url, status_code=303)


@router.post("/mark-paid/{statement_id}")
def mark_paid(
    statement_id: int,
    request: Request,
    is_paid: Annotated[bool, Form()],
    year: Annotated[str | None, Form()] = None,
    *,
    session: DbSession,
    _: PageLogin,
    csrf: CsrfCheck,
):
    statement = session.get(Statement, statement_id)
    if statement is None:
        raise HTTPException(status_code=404, detail="Ekstre bulunamadı.")
    if statement.is_paid != is_paid:
        old_status = "Ödendi" if statement.is_paid else "Ödenmedi"
        statement.is_paid = is_paid
        session.add(statement)
        session.commit()
        write_activity_log(
            "Ödeme durumu değiştirildi",
            f"Ekstre #{statement_id} ({normalize_bank_name(statement.bank_name)}) ödeme durumu değişti: "
            f"{old_status} -> {'Ödendi' if statement.is_paid else 'Ödenmedi'}; "
            f"Hesap kesim: {statement.statement_date or 'Yok'}; "
            f"Borç: {statement.total_debt if statement.total_debt is not None else 'Yok'} TL.",
            request,
        )
    redirect_url = "/?year=" + year if year else "/"
    return RedirectResponse(url=redirect_url, status_code=303)


def _verified_pdf(statement):
    path = get_valid_file_path(statement.source)
    if path and statement.archive_hash:
        try:
            if archive_digest(path) != statement.archive_hash:
                raise HTTPException(409, "PDF içeriği arşiv kaydıyla eşleşmiyor.")
        except OSError:
            return ""
    return path


@router.get("/view/{statement_id}")
@router.get("/view/{statement_id}/{display_name}")
def view_pdf(
    statement_id: int,
    request: Request,
    display_name: str | None = None,
    *,
    session: DbSession,
    _: PageLogin,
):
    statement = session.get(Statement, statement_id)
    if statement and statement.source:
        file_path = _verified_pdf(statement)
        if file_path:
            stored_name = Path(file_path).name
            log_action = "PDF görüntülendi"
            log_details = f"Ekstre #{statement_id} görüntülendi."
            session.add(
                ActivityLog(
                    action=log_action,
                    details=log_details,
                    username=current_account.get().username[:100],
                    client_ip=resolve_client_ip(request),
                )
            )
            try:
                session.commit()
            except Exception:
                session.rollback()
                logging.getLogger(__name__).exception(
                    "Görüntüleme logu yazılamadı: %s, ekstre #%s", log_action, statement_id
                )
            return FileResponse(
                path=file_path,
                filename=stored_name,
                media_type="application/pdf",
                content_disposition_type="inline",
            )
    raise HTTPException(status_code=404, detail="PDF dosyası bulunamadı.")


@router.get("/download/{statement_id}")
def download_pdf(
    statement_id: int,
    request: Request,
    session: DbSession,
    _: PageLogin,
):
    statement = session.get(Statement, statement_id)
    if statement and statement.source:
        file_path = _verified_pdf(statement)
        if file_path:
            write_activity_log("PDF indirildi", f"Ekstre #{statement_id} indirildi.", request)
            return FileResponse(
                path=file_path, filename=Path(file_path).name, media_type="application/pdf"
            )
    raise HTTPException(status_code=404, detail="PDF dosyası bulunamadı.")


@router.post("/delete/{statement_id}")
def delete_statement(
    statement_id: int,
    request: Request,
    year: Annotated[str | None, Form()] = None,
    *,
    session: DbSession,
    _: PageLogin,
    csrf: CsrfCheck,
):
    with file_lock("pdf-processing"):
        deleted = delete_statements_locked([statement_id], request, session)
    redirect_url = "/?year=" + year if year else "/"
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        if not deleted:
            raise HTTPException(status_code=404, detail="Silinecek ekstre bulunamadı.")
        return {"ok": True, "message": "Ekstre başarıyla silindi.", "redirect": redirect_url}
    return RedirectResponse(url=redirect_url, status_code=303)
