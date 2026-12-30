import logging
import re
from datetime import UTC, datetime

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import load_only
from sqlmodel import func, select

from app.persistence.database import Session, engine
from app.persistence.models import (
    DashboardNotification,
    ScanHistory,
    Statement,
    TelegramMessage,
)
from app.statements.validation import (
    bank_identity,
    bank_name_is_unknown,
    format_datetime_display,
    format_period,
    is_valid_iso_date,
    safe_json_list,
    statement_needs_review,
)


def telegram_result_datetime(value) -> datetime:
    return (
        datetime.fromtimestamp(value, UTC) if isinstance(value, (int, float)) else datetime.now(UTC)
    )


def build_outgoing_telegram_message(result: dict | None, text: str) -> TelegramMessage:
    result = result if isinstance(result, dict) else {}
    chat = result.get("chat") or {}
    return TelegramMessage(
        chat_id=str(chat.get("id", "")),
        telegram_message_id=result.get("message_id"),
        direction="outgoing",
        text=text,
        sent_at=telegram_result_datetime(result.get("date")),
    )


def record_outgoing_message(session, result, text):
    message = build_outgoing_telegram_message(result, text)
    session.exec(
        sqlite_insert(TelegramMessage)
        .values(**message.model_dump(exclude={"id"}))
        .on_conflict_do_nothing(index_elements=["chat_id", "direction", "telegram_message_id"])
    )


def store_outgoing_message(result: dict | None, text: str):
    try:
        with Session(engine) as session:
            record_outgoing_message(session, result, text)
            session.commit()
    except SQLAlchemyError:
        logging.getLogger(__name__).exception(
            "Gönderilen Telegram mesajı yerel geçmişe yazılamadı."
        )
        return


def _mail_uid(value):
    identity = str(value or "").rsplit("|", 1)[-1]
    return identity if identity.isdigit() else ""


def _timeline_entry(entry, row):
    label = entry.get("bank_name") or ""
    bank, _ = bank_identity(label)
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
        card = card or row.card_last_4
        date = row.statement_date or date
    unknown = bank_name_is_unknown(label)
    return {
        "bank": bank if label else "",
        "card": card if re.fullmatch(r"\d{4}", str(card or "")) else "",
        "owner": owner or "",
        "uid": _mail_uid(entry.get("uid") or (row.mail_uid if row else "")) if unknown else "",
        "needs_review": review,
        "period": format_period(date) if not review and is_valid_iso_date(date) else "",
    }


def timeline_page(session, offset=0, limit=10, *, inbox=False):
    if inbox:
        latest = (
            select(DashboardNotification.scan_id, func.max(DashboardNotification.created_at).label("stamp"))
            .group_by(DashboardNotification.scan_id)
            .subquery()
        )
        stamp = latest.c.stamp
        query = select(ScanHistory, stamp).join(latest, latest.c.scan_id == ScanHistory.id)
    else:
        stamp = ScanHistory.scanned_at
        query = select(ScanHistory, stamp)
    total = session.exec(select(func.count()).select_from(query.subquery())).one()
    offset = min(offset, max(0, (total - 1) // limit * limit))
    records = session.exec(
        query.order_by(stamp.desc(), ScanHistory.id.desc()).offset(offset).limit(limit)
    ).all()
    page = _timeline_rows(session, records, inbox)
    return {"items": page, "total": total, "offset": offset, "limit": limit}


def _timeline_rows(session, records, inbox):
    items = {
        scan.id: [item for item in safe_json_list(scan.added_items) if isinstance(item, dict)]
        for scan, _ in records
    }
    ids = list({entry["statement_id"] for group in items.values() for entry in group
                if entry.get("needs_review") and isinstance(entry.get("statement_id"), int)})
    keys = set()
    unread = {scan_id: [] for scan_id in items}
    if items and (inbox or ids):
        for scan_id, key, read_at in session.exec(
            select(DashboardNotification.scan_id, DashboardNotification.notification_key, DashboardNotification.read_at)
            .where(DashboardNotification.scan_id.in_(list(items)))
        ):
            keys.add(key)
            if inbox and read_at is None:
                unread[scan_id].append(key)
    current = _review_statements(session, ids)
    for scan_id, entries in items.items():
        for index, entry in enumerate(entries):
            row = current.get(entry.get("statement_id")) if entry.get("needs_review") else None
            # SQLite silinen bir ekstrenin sayısal kimliğini yeniden kullanabilir.
            if row and f"scan:{scan_id}:{row.notification_id}" not in keys:
                row = None
            entries[index] = _timeline_entry(entry, row)
    page = []
    for scan, timestamp in records:
        item = {
            "scan_type": scan.scan_type,
            "scanned_at": format_datetime_display(timestamp),
            "added_count": scan.added_count,
            "added_items": items[scan.id],
        }
        if inbox:
            item.update(notification_keys=unread[scan.id], is_read=not unread[scan.id])
        else:
            item.update(status=scan.status, error=scan.error)
        page.append(item)
    return page


def _review_statements(session, ids):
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
        .where(DashboardNotification.read_at.is_(None))
    ).one()
