"""PDF alanlarını doğrula ve eksik bilgileri alternatif kaynaklardan tamamla."""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlmodel import select

from app.persistence.models import (
    CardBankName,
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
    is_valid_iso_date,
    is_valid_total_debt,
    labeled_dates,
    normalize_last4,
    recovery_excerpt,
    statement_needs_review,
    verified_evidence,
)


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
        return known_card_banks(session, labeled_card_last4)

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


def report_progress(deps, stage: str, message: str):
    if not deps.progress_callback:
        return
    try:
        deps.progress_callback(stage, message)
    except Exception:
        logging.getLogger(__name__).exception("Ekstre işleme ilerlemesi kaydedilemedi.")


def find_previous_statement(session, card_last_4, statement_date, bank_name):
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


def known_card_banks(session, card):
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


def _cut_discrepancy(session, candidate):
    cut = candidate.statement_date
    previous = find_previous_statement(session, candidate.card_last_4, cut, candidate.bank_name)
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
        report_progress(deps, "extracting", "Eksik alanlar özet sayfasında tekrar aranıyor...")
        try:
            alternate = deps.extract_text_from_pdf(file_path, cancel_event=cancel_event, mode=mode)
        except (deps.pdf_processing_error, OSError):
            continue
        if not alternate or alternate in sources:
            continue
        sources.append(alternate)
        yield alternate


class AnalysisFailure(Exception):
    """Beklenmeyen analiz hatasının yalnızca türünü dışarı aktar."""


def analyze(deps, extract, *args, cancel_event):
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
        raise AnalysisFailure(type(exc).__name__) from exc


def _targeted_fields(deps, evidence_text, missing, cancel_event):
    report_progress(deps, "analyzing", "Eksik alanlar belge satırlarıyla doğrulanıyor...")
    try:
        proof = analyze(
            deps, deps.extract_statement_fields, evidence_text, missing, cancel_event=cancel_event
        )
    except deps.gemini_cancelled_error as exc:
        raise deps.job_cancelled_error() from exc
    except deps.job_cancelled_error:
        raise
    except (deps.gemini_quota_error, deps.gemini_transient_error, AnalysisFailure):
        # İsteğe bağlı ikinci çağrı ilk analizi ve ödemeleri kaybettirmemeli.
        return {}
    return verified_evidence(evidence_text, missing, proof) if isinstance(proof, dict) else {}


def recover_candidate(session, deps, file_path, cancel_event, text, extracted):
    """Tek kayıt öncesinde yalnızca doğrulanamayan alanları tamamla."""
    values = extracted.copy()
    labels = _pdf_labels(text)
    (_, _, debt_ambiguous), _ = labels
    initial = build_statement_candidate(text, values, session=session, labels=labels)
    missing, conflicts, attempted, discrepancy = _recovery_targets(
        session, initial, text, values, debt_ambiguous
    )
    sources = [text]
    recovered_card = ""
    for alternate in _alternate_sources(deps, file_path, cancel_event, sources, missing):
        found = _read_alternate_fields(alternate, missing, conflicts, values)
        if found:
            values.update(found)
            missing -= found.keys()
            if "card_last_4_digits" in found:
                recovered_card = found["card_last_4_digits"]
                if (
                    "bank_name" in missing
                    and statement_bank(
                        text,
                        None,
                        card_history=lambda card=recovered_card: known_card_banks(session, card),
                    )
                    != "Bilinmiyor"
                ):
                    missing.remove("bank_name")

    evidence_text = recovery_excerpt(sources, missing) if missing else ""
    if evidence_text and deps.extract_statement_fields:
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
    return final
