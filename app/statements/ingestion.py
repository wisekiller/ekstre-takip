import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.persistence.database import Session
from app.persistence.models import (
    CardBankName,
    CardClosure,
    DelayedMailIgnore,
    NotificationOutbox,
    Statement,
)
from app.statements.banks import bank_key, statement_bank
from app.statements.money import as_tl, to_kurus
from app.statements.payments import payments_from_extraction
from app.statements.validation import (
    DATE_LABELS,
    extract_labeled_card_last4,
    extract_labeled_card_last4_details,
    extract_labeled_total_debt_details,
    extraction_warning_list,
    format_money,
    is_valid_iso_date,
    is_valid_total_debt,
    labeled_dates,
    normalize_bank_name,
    normalize_last4,
    recovery_excerpt,
    statement_needs_review,
    verified_evidence,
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


@dataclass(frozen=True)
class StatementCandidate:
    bank_name: str
    card_last_4: str
    statement_date: str | None
    due_date: str | None
    next_statement_date: str | None
    total_debt: Decimal | None
    payments: str | None
    warnings: list[str]
    diagnostics: list[str]


def _pdf_labels(text):
    return extract_labeled_total_debt_details(text), extract_labeled_card_last4_details(text)


def build_statement_candidate(
    text: str, extracted: dict, *, session=None, recovered_card="", labels=None
) -> StatementCandidate:
    extracted = extracted.copy()
    diagnostics = []
    (labeled_total_debt, _, debt_ambiguous), (labeled_card_last4, card_field_unreadable) = (
        labels or _pdf_labels(text)
    )
    if debt_ambiguous:
        diagnostics.append(
            "PDF'de güncel borç adayları uyuşmuyor; tutar kontrol için boş bırakıldı."
        )
        extracted["total_debt"] = None
        extracted["total_debt_ambiguous"] = True
    elif labeled_total_debt is not None and extracted.get("total_debt") != labeled_total_debt:
        diagnostics.append("Gemini ve etiketli PDF tutarı farklı; PDF değeri kullanıldı.")
        extracted["total_debt"] = labeled_total_debt

    labeled_card_last4 = labeled_card_last4 or recovered_card
    model_card = extracted.get("card_last_4_digits")
    card_last_4 = normalize_last4(model_card) if isinstance(model_card, str) else ""
    if labeled_card_last4:
        if card_last_4 != labeled_card_last4:
            diagnostics.append("Gemini ve etiketli PDF kart sonu farklı; PDF değeri kullanıldı.")
        card_last_4 = labeled_card_last4
    elif card_field_unreadable:
        card_last_4 = ""

    def card_history():
        if session is None or not labeled_card_last4:
            return set()
        return _known_card_banks(session, labeled_card_last4)

    bank_name = statement_bank(text, extracted.get("bank_name"), card_history=card_history)
    warnings = extraction_warning_list(extracted, bank_name, card_last_4)
    for field in ("statement_date", "due_date", "next_statement_date"):
        if not is_valid_iso_date(extracted.get(field)):
            extracted[field] = None
    amount = extracted.get("total_debt")
    amount = as_tl(to_kurus(amount)) if is_valid_total_debt(amount) else None

    return StatementCandidate(
        bank_name=bank_name,
        card_last_4=card_last_4,
        statement_date=extracted.get("statement_date"),
        due_date=extracted.get("due_date"),
        next_statement_date=extracted.get("next_statement_date"),
        total_debt=amount,
        payments=payments_from_extraction(extracted.get("payments")),
        warnings=warnings,
        diagnostics=diagnostics,
    )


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
                "PDF temizliği başarısız",
                f"Dosya silinemedi: {Path(path).name}; {getattr(result, 'error', '')[:300]}",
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


def _report_progress(deps: StatementProcessingDependencies, stage: str, message: str):
    if not deps.progress_callback:
        return
    try:
        deps.progress_callback(stage, message)
    except Exception:
        logging.getLogger(__name__).exception("Ekstre işleme ilerlemesi kaydedilemedi.")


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


def _find_previous_statement(session, card_last_4, statement_date, bank_name):
    if not card_last_4 or not statement_date or not bank_key(bank_name):
        return None
    candidates = session.exec(
        select(Statement)
        .where(
            Statement.card_last_4 == card_last_4,
            Statement.statement_date < statement_date,
        )
        .order_by(Statement.statement_date.desc())
    )
    return next(
        (
            row
            for row in candidates
            if bank_key(row.bank_name) == bank_key(bank_name) and not statement_needs_review(row)
        ),
        None,
    )


def _known_card_banks(session, card):
    known = set(session.exec(select(CardBankName.bank_key).where(CardBankName.card_last_4 == card)))
    known.update(
        bank_key(row.bank_name)
        for row in session.exec(
            select(Statement).where(
                Statement.card_last_4 == card, Statement.extraction_warnings.is_(None)
            )
        )
        if not statement_needs_review(row)
    )
    known.discard("")
    return known


def _check_identity(session, bank, card, cut, warnings, exclude_id=None):
    key = bank_key(bank)
    if not key or not card:
        return
    known = _known_card_banks(session, card)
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
                previous=_find_previous_statement(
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


def _cut_discrepancy(session, candidate):
    cut = candidate.statement_date
    previous = _find_previous_statement(session, candidate.card_last_4, cut, candidate.bank_name)
    if not previous or not is_valid_iso_date(previous.next_statement_date):
        return None
    expected = previous.next_statement_date
    if abs((date.fromisoformat(cut) - date.fromisoformat(expected)).days) <= 3:
        return None
    # Atlanan aylar yeniden okumayı tetikler, tek başına kontrol sebebi olmaz.
    return "ay_ici" if cut[:7] == expected[:7] else "farkli_ay"


def _recovery_targets(session, initial, text, values, debt_ambiguous):
    missing = {k for k in DATE_LABELS if not getattr(initial, k)}
    model_bank = values.get("bank_name")
    if initial.bank_name == "Bilinmiyor" and statement_bank("", model_bank) == "Bilinmiyor":
        missing.add("bank_name")
    if len(initial.card_last_4) != 4:
        missing.add("card_last_4_digits")
    if initial.total_debt is None and not debt_ambiguous:
        missing.add("total_debt")

    dates = labeled_dates(text)
    conflicts = {k for k, choices in dates.items() if len(choices) > 1}
    if (
        initial.statement_date
        and initial.due_date
        and initial.next_statement_date
        and not initial.statement_date <= initial.due_date <= initial.next_statement_date
    ):
        missing.update(DATE_LABELS)
    discrepancy = None if dates["statement_date"] else _cut_discrepancy(session, initial)
    if discrepancy:
        missing.add("statement_date")
    attempted = missing | conflicts
    for key, choices in dates.items():
        if len(choices) == 1:
            value = next(iter(choices))
            if value != values.get(key):
                attempted.add(key)
                values[key] = value
            missing.discard(key)
    missing -= conflicts
    return missing, conflicts, attempted, discrepancy


def _read_alternate_fields(alternate, missing, conflicts, values):
    found = {}
    for key, choices in labeled_dates(alternate).items():
        if key in missing and len(choices) > 1:
            conflicts.add(key)
            missing.remove(key)
        elif key in missing and len(choices) == 1:
            found[key] = next(iter(choices))
    if "bank_name" in missing:
        bank = statement_bank(alternate, None)
        if bank != "Bilinmiyor":
            found["bank_name"] = bank
    if "card_last_4_digits" in missing and (card := extract_labeled_card_last4(alternate)):
        found["card_last_4_digits"] = card
    if "total_debt" in missing:
        debt, candidates, ambiguous = extract_labeled_total_debt_details(alternate)
        if ambiguous and candidates:
            missing.remove("total_debt")
            values["total_debt_ambiguous"] = True
            values["total_debt"] = None
        elif debt is not None and not ambiguous:
            found["total_debt"] = debt
    return found


def _alternate_sources(deps, file_path, cancel_event, sources, missing):
    for mode in ("pdfium", "ocr"):
        if not missing:
            break
        if cancel_event and cancel_event.is_set():
            raise deps.job_cancelled_error()
        _report_progress(deps, "extracting", "Eksik alanlar özet sayfasında tekrar aranıyor...")
        try:
            alternate = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event, mode=mode)
        except (deps.pdf_processing_error, OSError):
            logging.getLogger(__name__).info("ekstre_analiz hata=%s", mode)
            continue
        if not alternate or alternate in sources:
            continue
        sources.append(alternate)
        yield mode, alternate


class _AnalysisFailure(Exception):
    """Beklenmeyen analiz hatasının yalnızca türünü dışarı aktar."""


def _analyze(deps, extract, *args, cancel_event):
    try:
        return extract(*args, cancel_event=cancel_event)
    except (
        deps.gemini_cancelled_error,
        deps.job_cancelled_error,
        deps.gemini_quota_error,
        deps.gemini_transient_error,
    ):
        raise
    except Exception as exc:
        raise _AnalysisFailure(type(exc).__name__) from exc


def _targeted_fields(deps, evidence_text, missing, cancel_event):
    _report_progress(deps, "analyzing", "Eksik alanlar belge satırlarıyla doğrulanıyor...")
    try:
        proof = _analyze(
            deps, deps.extract_statement_fields, evidence_text, missing, cancel_event=cancel_event
        )
    except deps.gemini_cancelled_error as exc:
        raise deps.job_cancelled_error() from exc
    except deps.job_cancelled_error:
        raise
    except (deps.gemini_quota_error, deps.gemini_transient_error, _AnalysisFailure) as exc:
        # İsteğe bağlı ikinci çağrı ilk analizi ve ödemeleri kaybettirmemeli.
        kind = str(exc) if isinstance(exc, _AnalysisFailure) else type(exc).__name__
        logging.getLogger(__name__).info("ekstre_analiz hata=hedefli tur=%s", kind)
        return {}
    return verified_evidence(evidence_text, missing, proof) if isinstance(proof, dict) else {}


def _recover_candidate(session, deps, file_path, cancel_event, text, extracted):
    """Tek kayıt öncesinde yalnızca doğrulanamayan alanları tamamla."""
    values = extracted.copy()
    labels = _pdf_labels(text)
    (_, _, debt_ambiguous), _ = labels
    initial = build_statement_candidate(text, values, session=session, labels=labels)
    missing, conflicts, attempted, discrepancy = _recovery_targets(
        session, initial, text, values, debt_ambiguous
    )
    stage = "yerel" if attempted else "ilk"
    sources = [text]
    recovered_card = ""
    for mode, alternate in _alternate_sources(deps, file_path, cancel_event, sources, missing):
        found = _read_alternate_fields(alternate, missing, conflicts, values)
        if found:
            stage = mode
            values.update(found)
            missing -= found.keys()
            if "card_last_4_digits" in found:
                recovered_card = found["card_last_4_digits"]
                if (
                    "bank_name" in missing
                    and statement_bank(
                        text,
                        None,
                        card_history=lambda card=recovered_card: _known_card_banks(session, card),
                    )
                    != "Bilinmiyor"
                ):
                    missing.remove("bank_name")

    evidence_text = recovery_excerpt(sources, missing) if missing else ""
    if evidence_text and deps.extract_statement_fields:
        stage = "hedefli"
        found = _targeted_fields(deps, evidence_text, missing, cancel_event)
        values.update(found)
        recovered_card = found.get("card_last_4_digits", recovered_card)
        missing -= found.keys()

    final = (
        build_statement_candidate(
            text, values, session=session, recovered_card=recovered_card, labels=labels
        )
        if attempted
        else initial
    )
    if conflicts:
        final.warnings.append("PDF üzerinde çelişkili tarihler")
    if "statement_date" in missing and discrepancy == "ay_ici":
        final.warnings.append("Hesap kesim tarihi önceki ekstreyle uyuşmuyor")
    return final, stage, attempted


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
    validated, stage, attempted = _recover_candidate(
        session, deps, file_path, cancel_event, text, extracted
    )
    for diagnostic in validated.diagnostics:
        logging.getLogger(__name__).debug("%s", diagnostic)
    _report_progress(deps, "saving", "Ekstre doğrulanıp veritabanına kaydediliyor...")
    bank_name = validated.bank_name
    card_last_4 = validated.card_last_4
    extraction_warnings = validated.warnings
    statement_date = validated.statement_date
    next_statement_date = validated.next_statement_date
    total_debt = validated.total_debt
    payments = validated.payments
    _check_identity(session, bank_name, card_last_4, statement_date, extraction_warnings)
    bank_display_name = deps.format_card_display_name(bank_name, card_last_4)
    previous_statement = _find_previous_statement(session, card_last_4, statement_date, bank_name)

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
    if cancel_event and cancel_event.is_set():
        raise deps.job_cancelled_error()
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
            resolved_delay_key = (
                f"delayed-mail:{previous_statement.bank_name}:"
                f"{previous_statement.next_statement_date[:10]}"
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
    logging.getLogger(__name__).info(
        "ekstre_analiz sonuc=%s asama=%s alanlar=%s",
        "kontrol" if extraction_warnings else "basarili",
        stage,
        ",".join(sorted(attempted)) or "-",
    )
    _write_log(
        deps,
        "Ekstre oluşturuldu",
        f"Ekstre #{statement.id} kaydedildi.",
    )
    return {
        "status": "added",
        "statement_id": statement.id,
        "bank_name": bank_display_name,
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
                previous_amount = existing_hash.total_debt
                existing_hash.total_debt = None
                corrected_fields.append(
                    f"Toplam borç: {format_money(previous_amount)} → doğrulanamadı; kontrol gerekli"
                )
            if (
                not debt_ambiguous
                and labeled_amount is not None
                and existing_hash.total_debt != labeled_amount
            ):
                previous_amount = existing_hash.total_debt
                existing_hash.total_debt = labeled_amount
                corrected_fields.append(
                    f"Toplam borç: {format_money(previous_amount)} → {format_money(labeled_amount)}"
                )
            if labeled_card_last4 and existing_hash.card_last_4 != labeled_card_last4:
                old_card_last4 = existing_hash.card_last_4 or "Okunamadı"
                bank_name = existing_hash.bank_name.split(" (*", 1)[0]
                existing_hash.card_last_4 = labeled_card_last4
                existing_hash.bank_name = deps.format_card_display_name(
                    bank_name, labeled_card_last4
                )
                corrected_fields.append(
                    f"Kartın son 4 hanesi: {old_card_last4} → {labeled_card_last4}"
                )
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
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    logging.getLogger(__name__).exception(
                        "PDF'den doğrulanan ekstre alanları kaydedilemedi.",
                    )
                else:
                    _write_log(
                        deps,
                        "Ekstre alanları doğrulandı",
                        f"Ekstre #{existing_hash.id} aynı PDF yeniden taranırken düzeltildi:\n"
                        + "\n".join(f"• {field}" for field in corrected_fields),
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
                _report_progress(deps, "analyzing", "Ekstredeki ödemeler Gemini ile okunuyor...")
                payment_result = deps.extract_statement_info(
                    existing_text, cancel_event=cancel_event
                )
                if cancel_event and cancel_event.is_set():
                    raise deps.job_cancelled_error()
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
                "Kayıtlı ekstrenin ödeme bilgileri okunamadı: %s", type(exc).__name__
            )
    return payments_added


def _recover_existing(session, deps, existing_hash, file_path, cancel_event):
    existing_text = _recheck_fields(session, deps, existing_hash, file_path, cancel_event)
    payments_added = _recover_payments(
        session, deps, existing_hash, file_path, cancel_event, existing_text
    )
    file_restored = _restore_missing_statement_file(deps, existing_hash, file_path)
    if file_restored:
        existing_hash.archive_hash = None
        session.add(existing_hash)
        deps.queue_archive(session, existing_hash)
        session.commit()
    if deps.get_valid_file_path(existing_hash.source) != deps.get_valid_file_path(file_path):
        _remove_temporary_file(deps, file_path)
    return {
        "status": "duplicate",
        "bank_name": normalize_bank_name(existing_hash.bank_name),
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


def _extract_document(session, deps, file_path, mail_uid, file_md5, cancel_event, source_type):
    previous_error = session.exec(
        select(Statement).where(
            Statement.file_hash == file_md5,
            Statement.bank_name.startswith("HATA -"),
        )
    ).first()
    old_path = deps.get_valid_file_path(previous_error.source) if previous_error else ""

    extraction_error = None
    extraction_started = time.monotonic()
    _report_progress(
        deps,
        "extracting",
        "PDF metni okunuyor; gerekirse OCR uygulanıyor...",
    )
    try:
        text = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event)
    except deps.pdf_processing_error as exc:
        text, extraction_error = "", str(exc)
    finally:
        extraction_elapsed = time.monotonic() - extraction_started
        logging.getLogger(__name__).info(
            "PDF metin/OCR aşaması %.2f saniyede tamamlandı.",
            extraction_elapsed,
        )

    if cancel_event and cancel_event.is_set():
        raise deps.job_cancelled_error()

    if not text or len(text.strip()) < 10:
        logging.getLogger(__name__).info("ekstre_analiz sonuc=hata asama=pdf")
        statement = _save_failed_statement(
            session,
            deps,
            file_path,
            mail_uid,
            file_md5,
            source_type,
            previous_error,
            old_path,
            "HATA - Metin çıkarılamadı",
            "PDF metni doğrulanamadı.",
        )
        _write_log(
            deps,
            "PDF işlenemedi",
            f"Dosya okunamadı; çıkarılan metin yetersiz. Hata: {extraction_error or 'PDF metni çıkarılamadı.'}; Dosya: {Path(file_path).name}",
        )
        deps.notify_unreadable_statement(
            statement,
            f"Dosya: {Path(file_path).name}\n{extraction_error or 'PDF okunamadı.'}",
        )
        return {
            "status": "added",
            "statement_id": statement.id,
            "bank_name": "Okunamayan ekstre",
            "file_name": Path(file_path).name,
            "message": extraction_error or "PDF'den yeterli metin çıkarılamadı.",
            "needs_review": True,
        }

    gemini_started = time.monotonic()
    _report_progress(deps, "analyzing", "Ekstre bilgileri Gemini ile analiz ediliyor...")
    try:
        extracted = _analyze(deps, deps.extract_statement_info, text, cancel_event=cancel_event)
    except deps.gemini_cancelled_error as exc:
        raise deps.job_cancelled_error() from exc
    except (deps.gemini_quota_error, deps.gemini_transient_error) as exc:
        logging.getLogger(__name__).info("ekstre_analiz sonuc=ertelendi asama=ilk")
        if mail_uid:
            _remove_file(deps, file_path)
        return {
            "status": "retry",
            "retryable": True,
            "bank_name": "Ertelenen ekstre",
            "file_name": Path(file_path).name,
            "message": str(exc),
        }
    except (_AnalysisFailure, deps.job_cancelled_error):
        logging.getLogger(__name__).info("ekstre_analiz sonuc=hata asama=ilk")
        statement = _save_failed_statement(
            session,
            deps,
            file_path,
            mail_uid,
            file_md5,
            source_type,
            previous_error,
            old_path,
            "HATA - Gemini Yanıtlayamadı",
            "Gemini yanıtı doğrulanamadı. Bilgileri belgeden kontrol edin.",
        )
        _write_log(
            deps,
            "PDF işlenemedi",
            f"Gemini analiz hatası oluştu. Dosya: {Path(file_path).name}",
        )
        deps.notify_unreadable_statement(
            statement,
            "Gemini yanıtı doğrulanamadı.",
        )
        return {
            "status": "added",
            "statement_id": statement.id,
            "bank_name": "Sorunlu ekstre",
            "file_name": Path(file_path).name,
            "message": "Gemini yanıtı doğrulanamadı.",
            "needs_review": True,
        }
    finally:
        gemini_elapsed = time.monotonic() - gemini_started
        logging.getLogger(__name__).info(
            "Gemini analiz aşaması %.2f saniyede tamamlandı.",
            gemini_elapsed,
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
