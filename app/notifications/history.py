import re

from sqlalchemy.orm import load_only
from sqlmodel import func, select

from app.persistence.card_owners import active_card_owners
from app.persistence.models import (
    DashboardNotification,
    ScanHistory,
    Statement,
)
from app.statements.validation import (
    bank_identity,
    bank_name_is_unknown,
    card_owner_name,
    format_datetime_display,
    format_period,
    is_valid_iso_date,
    safe_json_dict,
    safe_json_list,
    statement_needs_review,
)


def _mail_uid(value):
    identity = str(value or "").rsplit("|", 1)[-1]
    return identity if identity.isdigit() else ""


def _timeline_entry(entry, row, owners):
    label = entry.get("bank_name") or ""
    card, owner = entry.get("card"), entry.get("owner")
    if "card" not in entry:
        # Eski kayıtlar kart ve sahibini yalnızca banka etiketinde saklıyordu.
        legacy = re.search(r"\(\*(\d{4})(?:\s+(.+))?\)$", label)
        if legacy:
            card, owner = legacy.groups()
    review = bool(entry.get("needs_review"))
    date = entry.get("statement_date")
    if row is not None:
        review = statement_needs_review(row)
        label = row.bank_name or ""
        card = row.card_last_4
        owner = card_owner_name(label, card, owners)
        date = row.statement_date
    bank, _ = bank_identity(label)
    unknown = bank_name_is_unknown(label)
    return {
        "bank": bank if label else "",
        "unknown_bank": unknown,
        "card": card if re.fullmatch(r"\d{4}", str(card or "")) else "",
        "owner": owner or "",
        "uid": _mail_uid(entry.get("uid") or (row.mail_uid if row else "")) if unknown else "",
        "needs_review": review,
        "period": format_period(date) if not review and is_valid_iso_date(date) else "",
    }


def timeline_page(session, offset=0, limit=10, *, inbox=False):
    query = select(ScanHistory)
    if inbox:
        query = query.where(
            ScanHistory.status != "running",
            select(DashboardNotification.scan_id)
            .where(DashboardNotification.scan_id == ScanHistory.id).exists(),
        )
    total = session.exec(select(func.count()).select_from(query.with_only_columns(ScanHistory.id).subquery())).one()
    offset = min(offset, max(0, (total - 1) // limit * limit))
    records = session.exec(
        query.order_by(ScanHistory.scanned_at.desc(), ScanHistory.id.desc()).offset(offset).limit(limit)
    ).all()
    page = _timeline_rows(session, records, inbox)
    return {"items": page, "total": total, "offset": offset, "limit": limit}


def _timeline_details(session, records, inbox):
    items = {
        scan.id: [item for item in safe_json_list(scan.added_items) if isinstance(item, dict)]
        for scan in records
    }
    # Eski tarama özetlerini olduğu gibi oku. Yeni kayıtları tek toplu sorguyla getir.
    direct = {scan.id for scan in records if scan.added_items is None and scan.status != "running"}
    unread = {scan_id: [] for scan_id in items}
    keys = set()
    if items:
        query = select(DashboardNotification).where(
            DashboardNotification.scan_id.in_(list(items))
        ).order_by(DashboardNotification.created_at, DashboardNotification.notification_key)
        for notice in session.exec(query):
            scan_id = notice.scan_id
            keys.add(notice.notification_key)
            if inbox and notice.read_at is None:
                unread[scan_id].append(notice.notification_key)
            if scan_id in direct:
                entry = safe_json_dict(notice.payload)
                if entry:
                    entry["_key"] = notice.notification_key
                    items[scan_id].append(entry)
    return items, keys, unread


def _timeline_rows(session, records, inbox):
    items, keys, unread = _timeline_details(session, records, inbox)
    ids = list({entry["statement_id"] for group in items.values() for entry in group
                if isinstance(entry.get("statement_id"), int)})
    current = _timeline_statements(session, ids)
    owners = active_card_owners(session) if current else {}
    for scan_id, entries in items.items():
        for index, entry in enumerate(entries):
            row = current.get(entry.get("statement_id")) if isinstance(entry.get("statement_id"), int) else None
            # SQLite silinen bir ekstrenin sayısal kimliğini yeniden kullanabilir.
            if row:
                expected = f"scan:{scan_id}:{row.notification_id}"
                if expected not in keys or entry.get("_key", expected) != expected:
                    row = None
            entries[index] = _timeline_entry(entry, row, owners)
    page = []
    for scan in records:
        item = {
            "scan_type": scan.scan_type,
            "scanned_at": format_datetime_display(scan.scanned_at),
            "added_count": scan.added_count,
            "added_items": items[scan.id],
        }
        if inbox:
            item.update(notification_keys=unread[scan.id], is_read=not unread[scan.id])
        else:
            item.update(status=scan.status, error=scan.error)
        page.append(item)
    return page


def _timeline_statements(session, ids):
    current = {}
    for start in range(0, len(ids), 500):
        query = select(Statement).where(Statement.id.in_(ids[start:start + 500])).options(
            load_only(
                Statement.id, Statement.notification_id, Statement.bank_name, Statement.card_last_4, Statement.mail_uid,
                Statement.statement_date, Statement.next_statement_date, Statement.due_date,
                Statement.total_debt_kurus, Statement.extraction_warnings, Statement.manually_reviewed,
            )
        )
        for row in session.exec(query):
            current[row.id] = row
    return current


def unread_notification_total(session):
    return session.exec(
        select(func.count(func.distinct(DashboardNotification.scan_id)))
        .select_from(DashboardNotification)
        .join(ScanHistory, ScanHistory.id == DashboardNotification.scan_id)
        .where(DashboardNotification.read_at.is_(None), ScanHistory.status != "running")
    ).one()
