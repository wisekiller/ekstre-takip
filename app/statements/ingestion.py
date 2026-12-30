import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.persistence.activity_events import changes, statement_detail
from app.persistence.database import Session
from app.persistence.models import (
    CardBankName,
    CardClosure,
    DelayedMailIgnore,
    NotificationOutbox,
    Statement,
)
from app.statements.banks import bank_key, delayed_key
from app.statements.payments import payments_from_extraction
from app.statements.recovery import (
    AnalysisFailure,
    analyze,
    find_previous_statement,
    known_card_banks,
    recover_candidate,
    report_progress,
)
from app.statements.validation import (
    card_label,
    extract_labeled_card_last4,
    extract_labeled_total_debt_details,
    extraction_warning_list,
    normalize_bank_name,
)


@dataclass(frozen=True)
class StatementProcessingDependencies:
    engine: Any
    max_upload_size: int
    job_cancelled_error: type[Exception]
    pdf_processing_error: type[Exception]
    gemini_cancelled_error: type[Exception]
    gemini_quota_error: type[Exception]
    gemini_transient_error: type[Exception]
    calculate_file_hash: Callable
    queue_archive: Callable
    is_pdf_content: Callable
    get_valid_file_path: Callable
    delete_file: Callable
    extract_text_from_pdf: Callable
    extract_statement_info: Callable
    format_card_display_name: Callable
    statement_deduplication_key: Callable
    statement_warning_list: Callable
    telegram_is_configured: Callable
    new_statement_notification: Callable
    enqueue_notification_in_session: Callable
    notify_unreadable_statement: Callable
    write_activity_log: Callable
    progress_callback: Callable | None = None
    defer_statement_notifications: bool = False
    on_statement_saved: Callable | None = None
    extract_statement_fields: Callable | None = None


def _write_log(deps: StatementProcessingDependencies, action: str, details: str):
    try:
        deps.write_activity_log(action, details)
    except Exception:
        logging.getLogger(__name__).exception("Aktivite kaydı yazılamadı: %s", action)


def _remove_file(deps: StatementProcessingDependencies, path: str | None):
    if path:
        result = deps.delete_file(path)
        if getattr(result, "status", None) == "failed":
            _write_log(
                deps,
                "pdf.cleanup",
                "Geçici dosya silinemedi",
            )


def _remove_temporary_file(deps: StatementProcessingDependencies, path: str | None):
    """Arşiv kopyasına dokunmadan yalnızca özgün geçici dosyayı sil."""
    if path and Path(path).is_file():
        _remove_file(deps, path)


def _restore_missing_statement_file(
    deps: StatementProcessingDependencies,
    statement: Statement,
    incoming_path: str,
) -> bool:
    if statement.source and deps.get_valid_file_path(statement.source):
        return False
    incoming_file = deps.get_valid_file_path(incoming_path)
    if not incoming_file:
        return False
    statement.source = incoming_file
    return True


def update_card_bank_mapping(session, card_last_4, bank_name):
    key = bank_key(bank_name)
    if key and card_last_4:
        session.exec(
            sqlite_insert(CardBankName)
            .values(
                bank_key=key,
                card_last_4=card_last_4,
                bank_name=normalize_bank_name(bank_name).partition(" (*")[0],
            )
            .on_conflict_do_nothing(index_elements=["bank_key", "card_last_4"])
        )


def _check_identity(session, bank, card, cut, warnings, exclude_id=None):
    key = bank_key(bank)
    if not key or not card:
        return
    known = known_card_banks(session, card)
    target = session.exec(
        select(CardClosure.card_last_4).where(
            CardClosure.replacement_card_last_4 == card, CardClosure.replacement_bank_key == key
        )
    ).first()
    if known and key not in known and not target:
        warnings.append("Bu kart sonu başka bir bankada kayıtlı. Bankayı doğrulayın.")
    if cut:
        existing = session.exec(
            select(Statement.bank_name).where(
                Statement.id != exclude_id,
                Statement.card_last_4 == card,
                Statement.statement_date == cut,
            )
        )
        if any(bank_key(name) == key for name in existing):
            warnings.append("Aynı döneme ait farklı belge. Mevcut ekstreyi kontrol edin.")
    if not warnings:
        update_card_bank_mapping(session, card, bank)


def refresh_pending_notifications(
    session: Session,
    statement: Statement,
    *,
    new_statement_notification: Callable,
    statement_warning_list: Callable,
    manual_review: bool = False,
) -> None:
    for pending in session.exec(
        select(NotificationOutbox).where(NotificationOutbox.statement_id == statement.id)
    ).all():
        key = pending.notification_key
        if manual_review and (":due:" in key or key.endswith(":unreadable")):
            session.delete(pending)
        elif key.endswith(":created"):
            _, pending.message = new_statement_notification(
                statement,
                statement_warning_list(statement),
                previous=find_previous_statement(
                    session, statement.card_last_4, statement.statement_date, statement.bank_name
                ),
            )
            session.add(pending)


def process_statement_pdf(
    file_path: str,
    *,
    dependencies: StatementProcessingDependencies,
    mail_uid: str | None = None,
    source_hash: str | None = None,
    source_type: str | None = None,
    cancel_event=None,
):
    deps = dependencies
    if cancel_event and cancel_event.is_set():
        raise deps.job_cancelled_error()
    if not Path(file_path).is_file() or Path(file_path).stat().st_size > deps.max_upload_size:
        return {
            "status": "error",
            "bank_name": "Sorunlu ekstre",
            "message": f"PDF bulunamadı veya {deps.max_upload_size // (1024 * 1024)} MB sınırını aşıyor.",
        }
    with Path(file_path).open("rb") as pdf_file:
        if not deps.is_pdf_content(pdf_file.read(16)):
            return {
                "status": "error",
                "bank_name": "Sorunlu ekstre",
                "message": "Dosya geçerli bir PDF değil.",
            }
    source_type = source_type or ("mail_pdf" if mail_uid else "manual_pdf")
    file_md5 = source_hash or deps.calculate_file_hash(file_path)

    with Session(deps.engine) as session:
        existing_hash = session.exec(
            select(Statement).where(
                Statement.file_hash == file_md5,
                ~Statement.bank_name.startswith("HATA -"),
            )
        ).first()
        if existing_hash:
            return _recover_existing(session, deps, existing_hash, file_path, cancel_event)

        return _extract_document(
            session, deps, file_path, mail_uid, file_md5, cancel_event, source_type
        )


def _save_new_statement(
    session,
    deps,
    file_path,
    mail_uid,
    file_md5,
    source_type,
    cancel_event,
    previous_error,
    old_path,
    text,
    extracted,
):
    validated = recover_candidate(session, deps, file_path, cancel_event, text, extracted)
    for diagnostic in validated.diagnostics:
        logging.getLogger(__name__).debug("%s", diagnostic)
    report_progress(deps, "saving", "Ekstre doğrulanıp veritabanına kaydediliyor...")
    bank_name = validated.bank_name
    card_last_4 = validated.card_last_4
    extraction_warnings = validated.warnings
    statement_date = validated.statement_date
    next_statement_date = validated.next_statement_date
    total_debt = validated.total_debt
    payments = validated.payments
    _check_identity(session, bank_name, card_last_4, statement_date, extraction_warnings)
    bank_display_name = deps.format_card_display_name(bank_name, card_last_4)
    previous_statement = find_previous_statement(session, card_last_4, statement_date, bank_name)

    statement = Statement(
        bank_name=bank_display_name,
        card_last_4=card_last_4 or None,
        statement_date=statement_date,
        due_date=validated.due_date,
        next_statement_date=next_statement_date,
        total_debt=total_debt,
        payment_transactions=payments,
        source=file_path,
        source_type=source_type,
        mail_uid=mail_uid,
        file_hash=file_md5,
        extraction_warnings=json.dumps(extraction_warnings, ensure_ascii=False)
        if extraction_warnings
        else None,
        deduplication_key=None
        if extraction_warnings
        else deps.statement_deduplication_key(
            card_last_4,
            bank_name,
            statement_date,
            total_debt,
        ),
    )
    _check_cancelled(deps, cancel_event)
    try:
        session.add(statement)
        session.flush()
        deps.queue_archive(session, statement)
        if deps.on_statement_saved:
            deps.on_statement_saved(session, statement, bool(extraction_warnings))
        if deps.telegram_is_configured() and not deps.defer_statement_notifications:
            key, message = deps.new_statement_notification(
                statement, deps.statement_warning_list(statement), previous=previous_statement
            )
            deps.enqueue_notification_in_session(session, statement.id, key, message)
        if previous_error:
            session.delete(previous_error)
        if previous_statement and previous_statement.next_statement_date:
            resolved_delay_key = delayed_key(
                previous_statement.bank_name,
                previous_statement.card_last_4,
                previous_statement.next_statement_date[:10],
            )
            ignored_delay = session.get(DelayedMailIgnore, resolved_delay_key)
            if ignored_delay:
                session.delete(ignored_delay)
        session.commit()
    except IntegrityError:
        session.rollback()
        # Çakışma farklı bir belgenin silinmesi için yeterli kanıt değildir.
        raise

    if previous_error and old_path and os.path.realpath(old_path) != os.path.realpath(file_path):
        _remove_file(deps, old_path)
    _write_log(
        deps,
        "statement.created",
        statement_detail(statement),
    )
    return {
        "status": "added",
        "statement_id": statement.id,
        "bank_name": card_label(bank_name, card_last_4),
        "statement_date": statement_date,
        "total_debt": float(total_debt) if total_debt is not None else None,
        "needs_review": bool(extraction_warnings),
    }


def _recheck_fields(session, deps, existing_hash, file_path, cancel_event):
    existing_text = None
    # Aynı PDF’yi yeni ekstre saymadan, etiketli tutarla önceki hatalı okumayı düzelt.
    if not existing_hash.manually_reviewed:
        try:
            existing_text = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event)
            labeled_amount, _, debt_ambiguous = extract_labeled_total_debt_details(existing_text)
            labeled_card_last4 = extract_labeled_card_last4(existing_text)
            corrected_fields = []
            if debt_ambiguous and existing_hash.total_debt is not None:
                existing_hash.total_debt = None
                corrected_fields.append("Dönem borcu")
            if (
                not debt_ambiguous
                and labeled_amount is not None
                and existing_hash.total_debt != labeled_amount
            ):
                existing_hash.total_debt = labeled_amount
                corrected_fields.append("Dönem borcu")
            if labeled_card_last4 and existing_hash.card_last_4 != labeled_card_last4:
                bank_name = existing_hash.bank_name.split(" (*", 1)[0]
                existing_hash.card_last_4 = labeled_card_last4
                existing_hash.bank_name = deps.format_card_display_name(
                    bank_name, labeled_card_last4
                )
                corrected_fields.append("Kart")
            if corrected_fields:
                refreshed_warnings = extraction_warning_list(
                    {
                        "statement_date": existing_hash.statement_date,
                        "due_date": existing_hash.due_date,
                        "next_statement_date": existing_hash.next_statement_date,
                        "total_debt": existing_hash.total_debt,
                        "total_debt_ambiguous": debt_ambiguous,
                    },
                    existing_hash.bank_name.split(" (*", 1)[0],
                    existing_hash.card_last_4 or "",
                )
                with session.no_autoflush:
                    _check_identity(
                        session,
                        existing_hash.bank_name,
                        existing_hash.card_last_4,
                        existing_hash.statement_date,
                        refreshed_warnings,
                        existing_hash.id,
                    )
                existing_hash.deduplication_key = (
                    None
                    if refreshed_warnings
                    else deps.statement_deduplication_key(
                        existing_hash.card_last_4,
                        existing_hash.bank_name,
                        existing_hash.statement_date,
                        existing_hash.total_debt,
                    )
                )
                existing_hash.extraction_warnings = (
                    json.dumps(refreshed_warnings, ensure_ascii=False)
                    if refreshed_warnings
                    else None
                )
                session.add(existing_hash)
                deps.queue_archive(session, existing_hash)
                refresh_pending_notifications(
                    session,
                    existing_hash,
                    new_statement_notification=deps.new_statement_notification,
                    statement_warning_list=deps.statement_warning_list,
                )
                try:
                    _check_cancelled(deps, cancel_event)
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    logging.getLogger(__name__).exception(
                        "PDF'den doğrulanan ekstre alanları kaydedilemedi.",
                    )
                else:
                    _write_log(
                        deps,
                        "statement.corrected",
                        statement_detail(existing_hash, changes(corrected_fields)),
                    )
        except deps.job_cancelled_error:
            raise
        except Exception:
            # Ödemeler aynı oturumda kaydedilirken yarım kalan alanları da kaydetme.
            session.rollback()
            logging.getLogger(__name__).exception(
                "Kayıtlı ekstre tutarı yeniden doğrulanamadı.",
            )
    return existing_text


def _recover_payments(session, deps, existing_hash, file_path, cancel_event, existing_text):
    payments_added = False
    if (
        existing_hash.payment_transactions is None
        and existing_hash.manual_payment_total_kurus is None
    ):
        try:
            if existing_text is None:
                existing_text = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event)
            if existing_text and len(existing_text.strip()) >= 10:
                report_progress(deps, "analyzing", "Ekstredeki ödemeler Gemini ile okunuyor...")
                payment_result = deps.extract_statement_info(
                    existing_text, cancel_event=cancel_event
                )
                _check_cancelled(deps, cancel_event)
                payments = payments_from_extraction(payment_result.get("payments"))
                if payments is not None:
                    existing_hash.payment_transactions = payments
                    session.add(existing_hash)
                    session.commit()
                    payments_added = True
        except deps.gemini_cancelled_error as exc:
            raise deps.job_cancelled_error() from exc
        except deps.job_cancelled_error:
            raise
        except Exception as exc:  # noqa: BLE001 - Ek ödeme verisi kaydedilemezse bütün işlemi geri al.
            session.rollback()
            logging.getLogger(__name__).warning(
                "Kayıtlı ekstrenin ödeme bilgileri okunamadı: %s",
                type(exc).__name__,
                extra={"diagnostic_exception": exc},
            )
    return payments_added


def _recover_existing(session, deps, existing_hash, file_path, cancel_event):
    existing_text = _recheck_fields(session, deps, existing_hash, file_path, cancel_event)
    payments_added = _recover_payments(
        session, deps, existing_hash, file_path, cancel_event, existing_text
    )
    _check_cancelled(deps, cancel_event)
    file_restored = _restore_missing_statement_file(deps, existing_hash, file_path)
    if file_restored:
        existing_hash.archive_hash = None
        session.add(existing_hash)
        deps.queue_archive(session, existing_hash)
        _check_cancelled(deps, cancel_event)
        session.commit()
    if deps.get_valid_file_path(existing_hash.source) != deps.get_valid_file_path(file_path):
        _remove_temporary_file(deps, file_path)
    return {
        "status": "duplicate",
        "bank_name": card_label(existing_hash.bank_name, existing_hash.card_last_4),
        "message": "Kayıtlı ekstrenin ödeme bilgileri güncellendi."
        if payments_added
        else "Ekstre zaten kayıtlı.",
    }


def _save_failed_statement(
    session,
    deps,
    file_path,
    mail_uid,
    file_md5,
    source_type,
    previous_error,
    old_path,
    error_name,
    message,
):
    statement = previous_error or Statement(bank_name=error_name)
    statement.bank_name = error_name
    # Kuyruk kaynağı göreli yola çevirir. Temizlikte ilk çözümlenen yolu karşılaştır.
    source = deps.get_valid_file_path(file_path) or file_path
    statement.source = source
    statement.source_type = source_type
    statement.archive_hash = None
    statement.mail_uid = mail_uid
    statement.file_hash = file_md5
    statement.raw_text = message
    session.add(statement)
    session.flush()
    deps.queue_archive(session, statement)
    if deps.on_statement_saved:
        deps.on_statement_saved(session, statement, True)
    session.commit()
    if old_path and os.path.realpath(old_path) != os.path.realpath(source):
        _remove_file(deps, old_path)
    return statement


def _check_cancelled(deps, cancel_event):
    if cancel_event and getattr(cancel_event, "check_now", cancel_event.is_set)():
        raise deps.job_cancelled_error()


def _extract_document(session, deps, file_path, mail_uid, file_md5, cancel_event, source_type):
    previous_error = session.exec(
        select(Statement).where(
            Statement.file_hash == file_md5,
            Statement.bank_name.startswith("HATA -"),
        )
    ).first()
    old_path = deps.get_valid_file_path(previous_error.source) if previous_error else ""

    extraction_error = None
    report_progress(
        deps,
        "extracting",
        "PDF metni okunuyor; gerekirse OCR uygulanıyor...",
    )
    try:
        text = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event)
    except deps.pdf_processing_error as exc:
        text, extraction_error = "", str(exc)
    _check_cancelled(deps, cancel_event)

    def save_failure(error_name, raw_text, label, message, activity, detail=None):
        _check_cancelled(deps, cancel_event)
        statement = _save_failed_statement(
            session,
            deps,
            file_path,
            mail_uid,
            file_md5,
            source_type,
            previous_error,
            old_path,
            error_name,
            raw_text,
        )
        _write_log(deps, "pdf.failed", activity)
        deps.notify_unreadable_statement(statement, detail or message)
        return {
            "status": "added",
            "statement_id": statement.id,
            "bank_name": label,
            "file_name": Path(file_path).name,
            "message": message,
            "needs_review": True,
        }

    if not text or len(text.strip()) < 10:
        return save_failure(
            "HATA - Metin çıkarılamadı",
            "PDF metni doğrulanamadı.",
            "Okunamayan ekstre",
            extraction_error or "PDF'den yeterli metin çıkarılamadı.",
            "PDF metni okunamadı",
            f"Dosya: {Path(file_path).name}\n{extraction_error or 'PDF okunamadı.'}",
        )

    report_progress(deps, "analyzing", "Ekstre bilgileri Gemini ile analiz ediliyor...")
    try:
        extracted = analyze(deps, deps.extract_statement_info, text, cancel_event=cancel_event)
    except deps.gemini_cancelled_error as exc:
        raise deps.job_cancelled_error() from exc
    except (deps.gemini_quota_error, deps.gemini_transient_error) as exc:
        _check_cancelled(deps, cancel_event)
        if mail_uid:
            _remove_file(deps, file_path)
        return {
            "status": "retry",
            "retryable": True,
            "_diagnostic": getattr(exc, "diagnostic", None),
            "bank_name": "Ertelenen ekstre",
            "file_name": Path(file_path).name,
            "message": str(exc),
        }
    except AnalysisFailure:
        return save_failure(
            "HATA - Gemini Yanıtlayamadı",
            "Gemini yanıtı doğrulanamadı. Bilgileri belgeden kontrol edin.",
            "Sorunlu ekstre",
            "Gemini yanıtı doğrulanamadı.",
            "Ekstre analizi tamamlanamadı",
        )

    return _save_new_statement(
        session,
        deps,
        file_path,
        mail_uid,
        file_md5,
        source_type,
        cancel_event,
        previous_error,
        old_path,
        text,
        extracted,
    )
