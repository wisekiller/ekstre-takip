import math
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy.orm import load_only
from sqlmodel import func, select

from app.core.account_scope import account_uploads_dir
from app.persistence.card_owners import active_card_owners
from app.persistence.models import Statement, StatementChange
from app.persistence.statement_files import missing_sources
from app.statements.bank_logos import bank_icon
from app.statements.banks import bank_settings, selectable_bank
from app.statements.card_status import closed_card_statuses
from app.statements.money import as_tl
from app.statements.payments import (
    automatic_payment_kurus,
    cycle_payments,
    month_payment_summary,
    review_payment_targets,
)
from app.statements.validation import (
    CREDIT_WARNING,
    MONTH_NAMES,
    bank_name_is_unknown,
    card_owner_name,
    format_date_display,
    format_date_long,
    format_datetime_display,
    format_money,
    format_period,
    is_valid_iso_date,
    is_valid_total_debt,
    statement_needs_review,
    statement_warning_list,
)
from app.statements.validation import bank_identity as _bank_identity


def dashboard_statements(session):
    # Yıl seçimi ve önceki dönem karşılaştırması için diğer yılların özet alanları da gerekir.
    return session.exec(
        select(Statement).options(
            load_only(
                Statement.id,
                Statement.bank_name,
                Statement.card_last_4,
                Statement.statement_date,
                Statement.due_date,
                Statement.next_statement_date,
                Statement.total_debt_kurus,
                Statement.payment_transactions,
                Statement.manual_payment_total_kurus,
                Statement.extraction_warnings,
                Statement.manually_reviewed,
                Statement.created_at,
            )
        )
    ).all()


def year_statistics(session, year, today):
    rows = [
        row
        for row in dashboard_statements(session)
        if not statement_needs_review(row)
        and is_valid_iso_date(row.statement_date)
        and row.statement_date <= today.isoformat()
    ]
    years = sorted({int(row.statement_date[:4]) for row in rows}, reverse=True)
    selected = year if year in years else (years[0] if years else today.year)
    # Ödemeler sonraki yılın ilk ekstresinde de yer alabilir.
    _, payments, _ = cycle_payments(rows, set(), closed_card_statuses(session))
    months = [None] * 12
    owners = active_card_owners(session)
    banks = {}
    missing = 0
    for row in rows:
        if int(row.statement_date[:4]) != selected:
            continue
        name, key = _bank_identity(row.bank_name)
        owner = card_owner_name(row.bank_name, row.card_last_4, owners)
        group = (key, owner)
        if group not in banks:
            banks[group] = {
                "owner": owner,
                "name": name,
                "logo": bank_icon(key),
                "count": 0,
                "paid": None,
                "missing": 0,
                "cards": {},
            }
        bank = banks[group]
        bank["count"] += 1
        card = bank["cards"].setdefault(
            row.card_last_4,
            {
                "number": row.card_last_4,
                "owner": owner,
                "missing": [],
            },
        )
        amount = payments.get(id(row))
        if amount is None:
            missing += 1
            bank["missing"] += 1
            card["missing"].append(row.statement_date)
            continue
        cents = int(amount * 100)
        index = int(row.statement_date[5:7]) - 1
        months[index] = (months[index] or 0) + cents
        bank["paid"] = (bank["paid"] or 0) + cents
    for bank in banks.values():
        bank["cards"] = list(bank["cards"].values())
    known = [amount for amount in months if amount is not None]
    return {
        "years": years,
        "year": selected,
        "months": months,
        "missing": missing,
        "paid": sum(known) if known else None,
        "total": sum(b["count"] for b in banks.values()),
        "banks": sorted(banks.values(), key=lambda b: (-b["count"], b["name"], b["owner"])),
    }


def card_year_history(session, statement_id, today, last=None, count=12):
    # Kullanıcının açık yıl filtresinden bağımsız. Aynı son dört hanedeki diğer bankaları ayır.
    columns = load_only(
        Statement.id,
        Statement.bank_name,
        Statement.card_last_4,
        Statement.statement_date,
        Statement.due_date,
        Statement.next_statement_date,
        Statement.total_debt_kurus,
        Statement.manually_reviewed,
        Statement.extraction_warnings,
        Statement.is_paid,
        Statement.manual_payment_total_kurus,
        Statement.payment_transactions,
    )
    anchor = session.get(Statement, statement_id, options=[columns])
    if not anchor or statement_needs_review(anchor):
        return None
    bank, key = _bank_identity(anchor.bank_name)
    # Ödeme sonraki ekstrede, kart değişiminde ise yeni kartta kayıtlı olabilir.
    statuses = closed_card_statuses(session)
    status = statuses.get((key, anchor.card_last_4))
    numbers = [anchor.card_last_4]
    if status and status.transfer:
        numbers.append(status.transfer.target_last_4)
    query = select(Statement).options(columns).where(Statement.card_last_4.in_(numbers))
    rows = [
        row
        for row in session.exec(
            query.order_by(Statement.statement_date.desc(), Statement.id.desc())
        )
        if _bank_identity(row.bank_name)[1] == key and not statement_needs_review(row)
    ]
    _, payments, _ = cycle_payments(rows, set(), statuses)
    rows = [row for row in rows if row.card_last_4 == anchor.card_last_4]
    # Son 12 kesim ayının özeti, grafik için seçilen tarihlerden bağımsızdır.
    first_year, first_index = divmod(today.year * 12 + today.month - 12, 12)
    first_day = f"{first_year:04d}-{first_index + 1:02d}-01"
    annual = {"count": 0, "known": 0, "paid": None, "missing": []}
    current_day = today.isoformat()
    year, month = (
        (last.year, last.month) if last else map(int, rows[0].statement_date[:7].split("-"))
    )
    months = {}
    for n in range(count - 1, -1, -1):
        shift, index = divmod(month - 1 - n, 12)
        period = f"{year + shift:04d}-{index + 1:02d}"
        months[period] = {
            "key": period,
            "label": MONTH_NAMES[period[5:]],
            "year": year + shift,
            "debt": None,
            "records": [],
        }
    for row in rows:
        payment = payments.get(id(row))
        cents = int(payment * 100) if payment is not None else None
        if first_day <= row.statement_date <= current_day:
            annual["count"] += 1
            if cents is not None:
                annual["known"] += 1
                annual["paid"] = (annual["paid"] or 0) + cents
            else:
                annual["missing"].append(
                    {
                        "period": format_period(row.statement_date),
                        "cut": format_date_display(row.statement_date),
                    }
                )
        bucket = months.get(row.statement_date[:7])
        if not bucket:
            continue
        bucket["debt"] = (bucket["debt"] or 0) + max(0, row.total_debt_kurus)
        bucket["records"].append(
            {
                "cut": format_date_display(row.statement_date),
                "due": format_date_display(row.due_date),
                "payment": cents,
                "amount": row.total_debt_kurus,
                "paid": row.is_paid,
            }
        )
    return {
        "bank": bank,
        "card": anchor.card_last_4,
        "closed": status is not None,
        "annual": annual,
        "months": list(months.values()),
    }


def review_groups(statement, warnings, payment_target=None):
    """Okuma anındaki uyarılara göre alanları ayır, düzenlerken sıralama değişmesin."""
    attention, read = [], []
    card = statement.card_last_4 or ""
    debt = statement.total_debt
    paid = getattr(statement, "manual_payment_total_kurus", None)
    if paid is None:
        paid = automatic_payment_kurus(statement, payment_target)
    fields = (
        ("bank_name", "Banka adı", selectable_bank(statement.bank_name), "bank"),
        ("card_last_4", "Kartın son 4 hanesi", card, "card"),
        ("statement_date", "Hesap kesim tarihi", statement.statement_date, "date"),
        ("due_date", "Son ödeme tarihi", statement.due_date, "date"),
        (
            "next_statement_date",
            "Sonraki hesap kesim tarihi",
            statement.next_statement_date,
            "date",
        ),
        ("total_debt", "Toplam borç", f"{debt:.2f}" if is_valid_total_debt(debt) else "", "amount"),
        (
            "manual_payment",
            "Önceki dönem ödemesi",
            f"{as_tl(paid):.2f}" if paid is not None else "",
            "payment",
        ),
    )
    for name, label, raw_value, kind in fields:
        value = "" if kind == "date" and not is_valid_iso_date(raw_value) else raw_value
        flagged = (
            not value
            or label in warnings
            or (kind == "date" and "Tarih sıralaması" in warnings)
            or (
                kind == "amount"
                and ("Borç tutarı doğrulanamadı" in warnings or CREDIT_WARNING in warnings)
            )
            or (kind == "card" and not (len(card) == 4 and card.isascii() and card.isdigit()))
        )
        group = attention if flagged else read
        group.append({"name": name, "label": label, "value": value, "kind": kind})
    return attention, read


def _load_visible_details(session, groups):
    visible_items = [item for group in groups.values() for item in group]
    new_details = {}
    for start in range(0, len(visible_items), 500):
        ids = [item.id for item in visible_items[start : start + 500]]
        for row in session.exec(
            select(
                Statement.id,
                Statement.is_paid,
                Statement.source,
                Statement.source_type,
                Statement.mail_uid,
            ).where(Statement.id.in_(ids))
        ).all():
            new_details[row.id] = row._mapping
    for item in visible_items:
        if item.id in new_details:
            vars(item).update(new_details[item.id])
    for key, items in groups.items():
        groups[key] = [item for item in items if item.id in new_details]
    review_ids = [item.id for item in groups.get("0000-00", ())]
    review_text = {}
    history_counts = {}
    for start in range(0, len(review_ids), 500):
        ids = review_ids[start : start + 500]
        history_counts.update(
            session.exec(
                select(StatementChange.statement_id, func.count(StatementChange.id))
                .where(StatementChange.statement_id.in_(ids))
                .group_by(StatementChange.statement_id)
            ).all()
        )
        review_text.update(
            session.exec(
                select(Statement.id, Statement.raw_text).where(Statement.id.in_(ids))
            ).all()
        )
    for item in groups.get("0000-00", ()):
        item.raw_text = review_text.get(item.id)
        item.history_count = history_counts.get(item.id, 0)


def review_date_message(statement):
    cut, due, following = (
        statement.statement_date,
        statement.due_date,
        statement.next_statement_date,
    )
    errors = []
    if cut and due and due < cut:
        errors.append("Son ödeme tarihi, hesap kesim tarihinden önce olamaz.")
    if cut and following and following < cut:
        errors.append("Sonraki hesap kesim tarihi, mevcut hesap kesim tarihinden önce olamaz.")
    elif due and following and due > following:
        errors.append("Son ödeme tarihi, sonraki hesap kesim tarihinden sonra olamaz.")
    return (
        " ".join(errors)
        or "Hesap kesim, son ödeme ve sonraki hesap kesim tarihlerini kontrol edin."
    )


def _display_item(
    statement, previous_by_object, card_statuses, card_owners, missing, payment_target=None
):
    amount = statement.total_debt
    if amount is not None and not math.isfinite(amount):
        amount = None
    extraction_warnings = statement.review_warnings
    warning_text = ", ".join(w for w in extraction_warnings if w != CREDIT_WARNING)
    if CREDIT_WARNING in extraction_warnings:
        warning_text = "Alacak bakiyesi onay bekliyor." + (
            f" {warning_text}" if warning_text else ""
        )
    elif warning_text:
        warning_text = f"Veri kontrolü gerekli — {warning_text}"
    needs_review = statement.needs_review
    fields = review_groups(statement, extraction_warnings, payment_target) if needs_review else None
    if fields and any(field["kind"] == "payment" for field in fields[0]):
        warning_text = (warning_text + "\nÖdenen tutar okunamadı. Bu alan isteğe bağlıdır.").strip()
    if statement.manually_reviewed:
        source_type = "OE" if statement.mail_uid else "ME"
    else:
        source_type = "O" if statement.mail_uid else "M"
    previous = previous_by_object.get(id(statement))
    if previous is None or previous.total_debt is None or amount is None:
        debt_trend = "unknown"
        debt_trend_text = "Karşılaştırılabilecek önceki dönem borcu bulunamadı."
    else:
        delta = statement.total_debt_kurus - previous.total_debt_kurus
        debt_trend = "up" if delta > 0 else "down" if delta < 0 else "same"
        label = "Önceki borç" if delta else "Önceki borçla aynı"
        debt_trend_text = f"{label}: {format_money(previous.total_debt)} ({format_date_display(previous.statement_date)})"
        if previous.card_last_4 != statement.card_last_4:
            debt_trend_text += f"\nÖnceki kart •••• {previous.card_last_4}"

    bank_display_name, bank_slug = _bank_identity(statement.bank_name)
    created_at_display = format_datetime_display(statement.created_at)
    source_label = (
        "Otomatik mail taraması ile eklendi"
        if statement.mail_uid
        else "Manuel PDF yükleme ile eklendi"
    )
    tooltip_lines = [f"Eklenme türü: {source_label}", f"Eklenme zamanı: {created_at_display}"]
    card_status = card_statuses.get((bank_slug, statement.card_last_4))
    return {
        "id": statement.id,
        "bank_name": "-" if bank_name_is_unknown(statement.bank_name) else bank_display_name,
        "bank_slug": bank_slug,
        "bank_icon_url": bank_icon(bank_slug),
        "statement_date": format_date_long(statement.statement_date),
        "statement_date_raw": statement.statement_date or "",
        "due_date": format_date_long(statement.due_date),
        "due_date_raw": statement.due_date or "",
        "next_statement_date": format_date_long(statement.next_statement_date),
        "next_statement_date_raw": statement.next_statement_date or "",
        "total_debt": amount,
        "debt_trend": debt_trend,
        "debt_trend_text": debt_trend_text,
        "is_paid": statement.is_paid,
        "created_at": created_at_display,
        "created_date": created_at_display.split(" ", 1)[0],
        "created_at_sort": statement.created_at.isoformat() if statement.created_at else "",
        "source_type": source_type,
        "source_tooltip": "\n".join(tooltip_lines),
        "extraction_warnings": extraction_warnings,
        "credit_warning": CREDIT_WARNING if CREDIT_WARNING in extraction_warnings else None,
        "extraction_warning_text": warning_text,
        "needs_review": needs_review,
        "history_count": getattr(statement, "history_count", 0),
        "review_groups": fields,
        "payment_period": format_period(payment_target.statement_date) if payment_target else "",
        "card_last_4": statement.card_last_4 or "",
        "card_status": card_status.status if card_status else "active",
        "card_closed_at_display": format_datetime_display(card_status.closed_at)
        if card_status and card_status.closed_at
        else None,
        "replacement_card_last_4": card_status.transfer.target_last_4
        if card_status and card_status.transfer
        else None,
        "card_owner": card_owner_name(statement.bank_name, statement.card_last_4, card_owners),
        "raw_text": getattr(statement, "raw_text", None) or "",
        "file_missing": statement.source in missing,
        "review_date_message": review_date_message(statement)
        if "Tarih sıralaması" in extraction_warnings
        else "",
        "file_name": Path(statement.source).name if statement.source else "Bilinmeyen dosya",
        "is_mail_document": getattr(statement, "source_type", None) == "mail_body",
    }


def _statement_year(statement):
    for value in (statement.statement_date, statement.due_date):
        if value and len(value) >= 4:
            return value[:4]
    return str(statement.created_at.year) if statement.created_at else None


def group_statements_by_month(
    statements, month_panels, selected_year, session, *, card_statuses, extra_month_keys=()
):
    card_owners = active_card_owners()
    catalog = bank_settings()
    statements = [
        SimpleNamespace(**statement.model_dump(), total_debt=statement.total_debt)
        for statement in statements
    ]
    for statement in statements:
        for field in ("statement_date", "due_date", "next_statement_date"):
            if getattr(statement, field) and not is_valid_iso_date(getattr(statement, field)):
                setattr(statement, field, None)
        statement.review_warnings = statement_warning_list(statement)
        statement.needs_review = bank_name_is_unknown(statement.bank_name) or bool(
            statement.review_warnings
        )
        statement.year = _statement_year(statement)
    review_items = {id(item) for item in statements if item.needs_review}

    previous_by_object, payments_by_object, transferred_sources = cycle_payments(
        statements,
        review_items,
        card_statuses,
    )
    review_targets = review_payment_targets(statements, review_items, card_statuses)
    all_panel_keys = {panel.month_key for panel in month_panels if panel.month_key}
    all_panel_keys.update(extra_month_keys)
    available_years_set = {key[:4] for key in all_panel_keys if len(key) >= 4}
    available_years_set.update(item.year for item in statements if item.year)

    sorted_years = sorted(available_years_set, reverse=True)
    if not selected_year and sorted_years:
        selected_year = sorted_years[0]

    groups = defaultdict(list)
    panel_keys = {
        key
        for key in all_panel_keys
        if len(key) >= 7 and (not selected_year or key[:4] == selected_year)
    }

    for statement in statements:
        needs_review = statement.needs_review
        year = statement.year or "Bilinmiyor"
        if selected_year and year != selected_year and not needs_review:
            continue
        key = "0000-00" if needs_review else statement.statement_date[:7]
        groups[key].append(statement)

    _load_visible_details(session, groups)

    missing = missing_sources(
        account_uploads_dir(), {item.source for items in groups.values() for item in items}
    )
    all_keys = sorted(
        set(groups).union(panel_keys),
        key=lambda key: (key == "0000-00", key),
        reverse=True,
    )

    result = []
    for key in all_keys:
        items = sorted(
            groups[key],
            key=lambda statement: (
                not bool(statement.review_warnings),
                statement.due_date is None,
                statement.due_date or "9999-12-31",
                _bank_identity(statement.bank_name)[0].casefold(),
            ),
        )
        if key == "0000-00":
            label = "Kontrol gerekli"
        else:
            year, month = key.split("-")
            label = f"{MONTH_NAMES.get(month, month)} {year}"

        display_items = [
            _display_item(
                item,
                previous_by_object,
                card_statuses,
                card_owners,
                missing,
                review_targets.get(item.id),
            )
            for item in items
        ]
        for row, item in zip(display_items, items, strict=True):
            bank = catalog.get(row["bank_slug"], {})
            row["search_names"] = " ".join(
                [*bank.get("identifiers", ()), *bank.get("previous", ())]
            )
            row["debt_kurus"] = max(0, item.total_debt_kurus or 0)
            row["paid_kurus"] = int((payments_by_object.get(id(item)) or 0) * 100)
        payment_total, payment_sections = month_payment_summary(
            [item for item in items if id(item) not in review_items],
            payments_by_object,
            card_statuses,
            transferred_sources,
        )
        amounts = [item.total_debt_kurus for item in items if item.total_debt_kurus is not None]
        total = Decimal(sum(max(amount, 0) for amount in amounts)) / 100
        result.append(
            {
                "label": label,
                "key": key,
                "statements": display_items,
                "total": total,
                "unknown_count": len(display_items) - len(amounts),
                "payment_total": payment_total,
                "payment_sections": payment_sections,
            }
        )

    return result, sorted_years, selected_year
