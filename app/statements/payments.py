import itertools
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from app.statements.banks import owner_key
from app.statements.validation import bank_identity, format_money, is_valid_iso_date

_NON_PAYMENT = re.compile(
    r"iade|asgari|son ödeme tarihi|fatura\s+ödem|bankkart\s+lira|puan",
    re.IGNORECASE,
)


def payments_from_extraction(rows):
    """Okunamayan sonucu NULL, okunan ve ödemesiz sonucu boş liste olarak saklar."""
    if not isinstance(rows, list):
        return None
    payments = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        description = row.get("description")
        if not isinstance(description, str) or not description.strip():
            return None
        if _NON_PAYMENT.search(description):
            continue
        transaction_date = row.get("date")
        if not is_valid_iso_date(transaction_date):
            return None
        try:
            amount = abs(Decimal(str(row.get("amount"))))
        except InvalidOperation:
            return None
        if not amount.is_finite() or not 0 < amount <= 999_999_999_999:
            return None
        cents = amount * 100
        if cents != cents.to_integral_value():
            return None
        payments.append(
            {
                "date": transaction_date,
                "amount_kurus": int(cents),
                "description": description.strip()[:300],
            }
        )
    return json.dumps(payments, ensure_ascii=False)


def matching_cycle(previous, source, *, transferred=False):
    start = date.fromisoformat(previous.statement_date)
    end = date.fromisoformat(source.statement_date)
    expected = previous.next_statement_date
    if not transferred:
        if not 15 <= (end - start).days <= 45:
            return False
        if expected and abs((end - date.fromisoformat(expected)).days) > 7:
            return False
    return True


def automatic_payment_kurus(source, previous=None):
    if source.payment_transactions is None:
        return None
    try:
        rows = json.loads(source.payment_transactions)
        if not isinstance(rows, list) or any(
            not isinstance(row, dict)
            or type(row.get("amount_kurus")) is not int
            or row["amount_kurus"] <= 0
            or not is_valid_iso_date(row.get("date"))
            or (previous and not previous.statement_date <= row["date"] <= source.statement_date)
            for row in rows
        ):
            return None
        return sum(row["amount_kurus"] for row in rows)
    except (ValueError, TypeError):
        return None


def payments_for_cycle(previous, source, *, transferred=False, targets=None):
    if not matching_cycle(previous, source, transferred=transferred):
        return None
    if targets is not None:
        targets[source.id] = previous
    cents = getattr(source, "manual_payment_total_kurus", None)
    if cents is None:
        cents = automatic_payment_kurus(source, previous)
    return Decimal(cents) / 100 if cents is not None else None


def month_payment_summary(
    items, payments_by_object, card_owners, card_statuses, transferred_sources
):
    total = Decimal(0)
    paid, waiting, unknown = [], [], []
    statements = sorted(
        items,
        key=lambda item: (
            item.due_date or "9999-12-31",
            bank_identity(item.bank_name)[0].casefold(),
            item.card_last_4 or "",
        ),
    )
    for item in statements:
        bank, bank_slug = bank_identity(item.bank_name)
        card = item.card_last_4
        label = bank
        if card:
            saved_owner = item.bank_name.partition(f" (*{card} ")[2].removesuffix(")")
            owner = card_owners.get(owner_key(item.bank_name, card)) or saved_owner
            label = f"{bank} (*{card}{' ' + owner if owner else ''})"
        item_key = id(item)
        amount = payments_by_object.get(item_key)
        card_status = card_statuses.get((bank_slug, card))
        source = transferred_sources.get(item_key)
        if source:
            label += f" → {bank_identity(source.bank_name)[0]} (*{source.card_last_4})"
        if amount is not None and (amount or source):
            total += amount
            paid.append((item.id, f"{label} · {format_money(amount)}"))
        elif amount is None:
            if item_key in payments_by_object:
                unknown.append((item.id, label))
            elif card_status and card_status.status == "awaiting_replacement":
                transfer = card_status.transfer
                if (
                    bank_slug == transfer.bank_key
                    and (item.statement_date or "") >= transfer.previous_date
                ):
                    waiting.append((item.id, f"{label} → {bank} (*{transfer.target_last_4})"))
            elif card_status is None or card_status.status == "awaiting_final_statement":
                waiting.append((item.id, label))

    sections = [("Ödenen", paid), ("Ekstre bekleniyor", waiting), ("Ödeme bilgisi eksik", unknown)]
    return total, [(heading, rows) for heading, rows in sections if rows]


def _link_transferred_payments(
    cycles_by_card, card_statuses, payments, targets, previous_by_object
):
    transferred_sources = {}
    for (bank, card), status in card_statuses.items():
        transfer = status.transfer
        if not transfer or transfer.bank_key != bank:
            continue
        sources = cycles_by_card.get((transfer.bank_key, transfer.target_last_4), ())
        source = next(
            (item for item in sources if item.statement_date > transfer.previous_date), None
        )
        if source is None:
            continue
        previous_cycles = cycles_by_card.get((transfer.bank_key, card), ())
        previous = next(
            (
                item
                for item in reversed(previous_cycles)
                if transfer.previous_date <= item.statement_date < source.statement_date
            ),
            None,
        )
        if previous is None or id(previous) in payments:
            continue
        transferred_sources[id(previous)] = source
        if (
            sources[0] is not source
            or sum(item.statement_date == source.statement_date for item in sources) > 1
            or sum(item.statement_date == previous.statement_date for item in previous_cycles) > 1
        ):
            payments[id(previous)] = None
        else:
            # Borç karşılaştırması, ödeme tutarı okunamasa da kart aktarımını izler.
            previous_by_object[id(source)] = previous
            payments[id(previous)] = payments_for_cycle(
                previous, source, transferred=True, targets=targets
            )
    return transferred_sources


def cycle_payments(statements, review_items, card_statuses, *, targets=None):
    previous_by_object = {}
    payment_cycles_by_card = defaultdict(list)
    payments_by_object = {}
    for statement in statements:
        if statement.card_last_4 and statement.statement_date and id(statement) not in review_items:
            key = bank_identity(statement.bank_name)[1], statement.card_last_4
            payment_cycles_by_card[key].append(statement)
    for card_cycles in payment_cycles_by_card.values():
        card_cycles.sort(key=lambda item: item.statement_date)
        date_counts = Counter(item.statement_date for item in card_cycles)
        for previous, source in itertools.pairwise(card_cycles):
            if date_counts[previous.statement_date] == date_counts[source.statement_date] == 1:
                previous_by_object[id(source)] = previous
                payments_by_object[id(previous)] = payments_for_cycle(
                    previous, source, targets=targets
                )
            else:
                payments_by_object[id(previous)] = None
    transferred_sources = _link_transferred_payments(
        payment_cycles_by_card, card_statuses, payments_by_object, targets, previous_by_object
    )
    return previous_by_object, payments_by_object, transferred_sources


def review_payment_targets(statements, review_items, card_statuses):
    """Her taslağı ayrı ayrı önizle. Bekleyen iki kayıt birbirini doğrulayamaz."""
    targets = {}
    if not review_items:
        return targets
    verified = defaultdict(list)
    transfers = defaultdict(list)
    for key, status in card_statuses.items():
        if status.transfer:
            transfers[status.transfer.bank_key, status.transfer.target_last_4].append(key)
    for row in statements:
        if id(row) not in review_items:
            verified[bank_identity(row.bank_name)[1], row.card_last_4].append(row)
    for row in statements:
        if id(row) not in review_items or not row.statement_date or not row.card_last_4:
            continue
        key = bank_identity(row.bank_name)[1], row.card_last_4
        candidates = [row, *verified.get(key, ())]
        for source in transfers.get(key, ()):
            candidates.extend(verified.get(source, ()))
        if len(candidates) > 1:
            cycle_payments(candidates, set(), card_statuses, targets=targets)
    return targets
