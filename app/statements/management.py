from app.core.account_scope import account_uploads_dir
from app.statements.changes import record_changes
from decimal import Decimal
from app.statements.banks import bank_key
from app.statements.money import as_tl, to_kurus
import re
import logging
import time

from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from app.persistence.database import Session

from app.persistence.activity import log_application_activity as write_activity_log
from app.core.config import MAX_UPLOAD_SIZE
from app.persistence.database import engine
from app.jobs.queue import JobCancelledError, create_job
from app.integrations.gemini import (
    GeminiCancelledError,
    GeminiQuotaError,
    GeminiTransientError,
    extract_statement_fields,
    extract_statement_info,
)
from app.core.locking import release_file_lock, try_file_lock
from app.mail.imap_client import reopen_deleted_sources
from app.persistence.models import NotificationOutbox, Statement
from app.notifications.outbox import enqueue_notification_in_session
from app.integrations.pdf import PDFProcessingError, extract_text_from_pdf, is_pdf_content
from app.statements.results import StatementProcessResult
from app.statements.ingestion import (
    StatementProcessingDependencies,
    process_statement_pdf,
    refresh_pending_created_notification,
    update_card_bank_mapping,
)
from app.statements.validation import (
    normalize_bank_name,
    format_card_display_name,
    format_date_display,
    format_money,
    is_valid_iso_date,
    statement_deduplication_key,
    statement_warning_list,
)
from app.persistence.files import (
    organize_statement_file as archive_statement_file,
    calculate_file_hash,
    delete_uploaded_file,
    queue_statement_archive,
    queue_archive_refresh,
    queue_statement_file_deletion,
    get_valid_file_path as resolve_valid_file_path,
    persist_uploaded_pdf as save_uploaded_pdf,
)
from app.notifications.messages import (
    new_statement_notification,
)
from app.notifications.reminders import notify_unreadable_statement
from app.integrations.telegram import telegram_is_configured


def persist_uploaded_pdf(content: bytes, original_name: str, request=None) -> str:
    from pathlib import Path

    destination = account_uploads_dir()
    Path(destination).mkdir(parents=True, exist_ok=True)
    file_path = save_uploaded_pdf(destination, content, original_name)
    try:
        job_id = create_job("upload", {"file_path": file_path})
    except Exception:
        delete_uploaded_file(account_uploads_dir(), file_path)
        raise
    write_activity_log(
        "PDF yüklendi",
        f"Dosya yüklendi ve işleme alındı: {original_name}; Boyut: {len(content) / (1024 * 1024):.2f} MB.",
        request,
    )
    return job_id


def _statement_processing_dependencies(cancel_event=None, defer_statement_notifications=False, on_statement_saved=None):
    return StatementProcessingDependencies(
        engine=engine,
        max_upload_size=MAX_UPLOAD_SIZE,
        job_cancelled_error=JobCancelledError,
        pdf_processing_error=PDFProcessingError,
        gemini_cancelled_error=GeminiCancelledError,
        gemini_quota_error=GeminiQuotaError,
        gemini_transient_error=GeminiTransientError,
        calculate_file_hash=calculate_file_hash,
        organize_statement_file=lambda path, statement_date, needs_review=False: archive_statement_file(
            account_uploads_dir(), path, statement_date, needs_review
        ),
        is_pdf_content=is_pdf_content,
        get_valid_file_path=get_valid_file_path,
        delete_file=lambda path: delete_uploaded_file(account_uploads_dir(), path),
        extract_text_from_pdf=extract_text_from_pdf,
        extract_statement_info=extract_statement_info,
        extract_statement_fields=extract_statement_fields,
        format_card_display_name=format_card_display_name,
        statement_deduplication_key=statement_deduplication_key,
        statement_warning_list=statement_warning_list,
        telegram_is_configured=telegram_is_configured,
        new_statement_notification=new_statement_notification,
        enqueue_notification_in_session=enqueue_notification_in_session,
        notify_unreadable_statement=(
            (lambda statement, detail: False)
            if defer_statement_notifications
            else notify_unreadable_statement
        ),
        write_activity_log=(
            lambda action, details: None
            if defer_statement_notifications and action == "Ekstre oluşturuldu"
            else write_activity_log(action, details)
        ),
        progress_callback=getattr(cancel_event, 'report_progress', None),
        defer_statement_notifications=defer_statement_notifications,
        queue_archive=lambda db, statement: queue_statement_archive(db, account_uploads_dir(), statement),
        on_statement_saved=on_statement_saved,
    )


def refresh_created_notification(session: Session, statement: Statement) -> None:
    refresh_pending_created_notification(
        session,
        statement,
        new_statement_notification=new_statement_notification,
        statement_warning_list=statement_warning_list,
    )


def _process_single_pdf_file(file_path: str, mail_uid: str = None, source_hash: str = None, cancel_event=None, defer_statement_notifications=False, on_statement_saved=None, source_type=None):
    result = process_statement_pdf(
        file_path,
        dependencies=_statement_processing_dependencies(cancel_event, defer_statement_notifications, on_statement_saved),
        mail_uid=mail_uid,
        source_hash=source_hash, source_type=source_type,
        cancel_event=cancel_event,
    )
    return StatementProcessResult.model_validate(result).as_dict()


def process_single_pdf_file(file_path: str, mail_uid: str = None, source_hash: str = None, cancel_event=None, defer_statement_notifications=False, on_statement_saved=None, source_type=None):
    lock_handle = None
    while lock_handle is None:
        if cancel_event and cancel_event.is_set():
            raise JobCancelledError()
        lock_handle = try_file_lock("pdf-processing")
        if lock_handle is None:
            time.sleep(0.2)
    try:
        return _process_single_pdf_file(
            file_path, mail_uid=mail_uid, source_hash=source_hash, source_type=source_type,
            cancel_event=cancel_event,
            defer_statement_notifications=defer_statement_notifications,
            on_statement_saved=on_statement_saved,
        )
    finally:
        release_file_lock(lock_handle)


class StatementNotFoundError(LookupError):
    pass


class StatementConflictError(ValueError):
    pass


class DuplicateStatementError(StatementConflictError):
    pass


class InvalidStatementReviewError(ValueError):
    pass


def _validate_review_fields(
    bank_name: str, card_last_4: str, statement_date: str, due_date: str,
    next_statement_date: str, total_debt: str,
) -> tuple[str, str, Decimal]:
    clean_bank = bank_name.strip()
    clean_card = card_last_4.strip()
    if not bank_key(clean_bank) or len(clean_bank) > 100:
        raise InvalidStatementReviewError("Geçerli bir banka adı girin.")
    if not re.fullmatch(r"[0-9]{4}", clean_card):
        raise InvalidStatementReviewError("Kartın son 4 hanesini girin.")
    if not is_valid_iso_date(statement_date) or not is_valid_iso_date(due_date):
        raise InvalidStatementReviewError("Hesap kesim ve son ödeme tarihlerini eksiksiz girin.")
    if not is_valid_iso_date(next_statement_date):
        raise InvalidStatementReviewError("Sonraki hesap kesim tarihini eksiksiz girin.")
    if not statement_date <= due_date <= next_statement_date:
        raise InvalidStatementReviewError("Tarihler hesap kesim, son ödeme ve sonraki hesap kesim sırasına uygun olmalı.",
        )
    normalized_amount = total_debt.strip().replace(",", ".")
    if not re.fullmatch(r"(?:-[0-9]{1,6}|[0-9]{1,9})(?:\.[0-9]{1,2})?", normalized_amount):
        raise InvalidStatementReviewError(
            "Tutar -999.999,99 TL ile 999.999.999,99 TL arasında olmalı ve en fazla 2 ondalık basamak içermeli."
        )
    amount = as_tl(to_kurus(normalized_amount))
    return normalize_bank_name(clean_bank), clean_card, amount


def check_duplicate(session, statement_id, clean_card, clean_bank, statement_date):
    others = session.exec(select(Statement).where(Statement.id != statement_id,
        Statement.card_last_4 == clean_card, Statement.statement_date == statement_date))
    if any(bank_key(row.bank_name) == bank_key(clean_bank) and not statement_warning_list(row) for row in others):
        raise DuplicateStatementError("Bu kartın aynı dönem için doğrulanmış bir ekstresi var.")


def save_statement_fields(session, statement, clean_bank, clean_card, statement_date,
                          due_date, next_statement_date, amount, *, payment_edit=None):
    old_values = {
        "Banka adı": normalize_bank_name(statement.bank_name).split(" (*", 1)[0],
        "Kartın son 4 hanesi": statement.card_last_4 or "Belirtilmemiş",
        "Hesap kesim tarihi": format_date_display(statement.statement_date),
        "Son ödeme tarihi": format_date_display(statement.due_date),
        "Sonraki hesap kesim tarihi": format_date_display(statement.next_statement_date),
        "Toplam borç": format_money(statement.total_debt),
    }
    if payment_edit is not None:
        old_values["Ödenen"] = payment_edit["before"]
        statement.manual_payment_total_kurus = payment_edit["manual"]
    update_card_bank_mapping(session, clean_card, clean_bank)
    statement.raw_text = None
    statement.bank_name = format_card_display_name(clean_bank, clean_card)
    statement.card_last_4 = clean_card
    statement.statement_date = statement_date
    statement.due_date = due_date
    statement.next_statement_date = next_statement_date
    statement.total_debt = amount
    statement.deduplication_key = statement_deduplication_key(clean_card, clean_bank, statement_date, amount)
    statement.extraction_warnings = None
    statement.manually_reviewed = True
    saved_values = {
        "Banka adı": clean_bank,
        "Kartın son 4 hanesi": clean_card,
        "Hesap kesim tarihi": format_date_display(statement_date),
        "Son ödeme tarihi": format_date_display(due_date),
        "Sonraki hesap kesim tarihi": format_date_display(next_statement_date),
        "Toplam borç": format_money(amount),
    }
    if payment_edit is not None:
        saved_values["Ödenen"] = payment_edit["after"]
    changed = sum(value != old_values[key] for key, value in saved_values.items())
    record_changes(session, statement, old_values, saved_values)
    session.add(statement)
    try:
        queue_statement_archive(session, account_uploads_dir(), statement)
        refresh_created_notification(session, statement)
        for pending in session.exec(
            select(NotificationOutbox).where(NotificationOutbox.statement_id == statement.id)
        ).all():
            if ":due:" in pending.notification_key:
                session.delete(pending)
            elif pending.notification_key.endswith(":unreadable"):
                session.delete(pending)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if "statement.deduplication_key" not in str(exc.orig):
            raise
        raise DuplicateStatementError("Bu kart ve hesap kesim tarihi için aynı ekstre zaten mevcut.") from exc
    logging.getLogger(__name__).info("ekstre_analiz sonuc=elle_onay degisen_alan_sayisi=%d", changed)


def get_valid_file_path(source_path: str) -> str:
    return resolve_valid_file_path(account_uploads_dir(), source_path)


def delete_statement_locked(statement_id: int, request, session: Session) -> bool:
    return delete_statements_locked([statement_id], request, session)


def delete_statements_locked(ids, request, session):
    rows = session.exec(select(Statement).where(Statement.id.in_(ids))).all()
    if len(rows) != len(set(ids)):
        return False
    reopen_deleted_sources(session, [(row.mail_uid, row.file_hash) for row in rows])
    directory = account_uploads_dir()
    for row in rows:
        queue_statement_file_deletion(session, directory, row.source, row.archive_hash)
        session.delete(row)
    queue_archive_refresh(session)
    session.commit()
    write_activity_log("Ekstre silindi", f"{len(rows)} ekstre silindi. ID: {','.join(map(str, ids))}", request)
    return True
