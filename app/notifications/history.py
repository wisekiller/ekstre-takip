import logging
from datetime import UTC, datetime

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import func, select

from app.persistence.database import Session, engine
from app.persistence.models import (
    DashboardNotification,
    ScanHistory,
    Statement,
    TelegramMessage,
)
from app.statements.validation import format_datetime_display, safe_json_list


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


def _items_by_scan(session, scans):
    by_scan = {
        scan.id: [item for item in safe_json_list(scan.added_items) if isinstance(item, dict)]
        for scan in scans
    }
    enriched = [item for items in by_scan.values() for item in items]
    ids = list(
        {
            item["statement_id"]
            for item in enriched
            if item.get("needs_review")
            and (not item.get("uid") or not item.get("source_type"))
            and isinstance(item.get("statement_id"), int)
        }
    )
    metadata = {}
    for start in range(0, len(ids), 500):
        for sid, uid, kind in session.exec(
            select(Statement.id, Statement.mail_uid, Statement.source_type).where(
                Statement.id.in_(ids[start : start + 500])
            )
        ):
            metadata[sid] = (uid, kind)
    for item in enriched:
        uid, kind = metadata.get(item.get("statement_id"), (None, None))
        identity = (uid or "").rsplit("|", 1)[-1]
        if not item.get("uid") and identity.isdigit():
            item["uid"] = identity
        if kind:
            item["source_type"] = kind
    return by_scan


def scan_history_items(session, scans):
    items = _items_by_scan(session, scans)
    return [
        {
            "id": scan.id,
            "scan_type": scan.scan_type,
            "scanned_at": format_datetime_display(scan.scanned_at),
            "added_count": scan.added_count,
            "added_items": items[scan.id],
            "status": scan.status,
            "error": scan.error,
        }
        for scan in scans
    ]


def notification_page(session, offset=0, limit=10):
    scan_page = session.exec(
        select(
            DashboardNotification.scan_id,
            func.max(DashboardNotification.created_at).label("latest_notification"),
        )
        .group_by(DashboardNotification.scan_id)
        .order_by(func.max(DashboardNotification.created_at).desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    has_more = len(scan_page) > limit
    scan_ids = [scan_id for scan_id, _ in scan_page[:limit]]
    if not scan_ids:
        return [], has_more
    rows = session.exec(
        select(DashboardNotification, ScanHistory)
        .join(ScanHistory, ScanHistory.id == DashboardNotification.scan_id)
        .where(DashboardNotification.scan_id.in_(scan_ids))
        .order_by(DashboardNotification.created_at.desc())
    ).all()
    grouped = {}
    for notification, scan in rows:
        entry = grouped.setdefault(
            scan.id,
            {
                "scan": scan,
                "keys": [],
                "all_read": True,
                "latest_notification": notification.created_at,
            },
        )
        entry["keys"].append(notification.notification_key)
        entry["all_read"] = entry["all_read"] and notification.read_at is not None
        entry["latest_notification"] = max(entry["latest_notification"], notification.created_at)

    items = _items_by_scan(session, (entry["scan"] for entry in grouped.values()))
    page = []
    for scan_id in scan_ids:
        entry = grouped[scan_id]
        scan = entry["scan"]
        added_items = items[scan_id]
        page.append(
            {
                "scan_id": scan.id,
                "notification_keys": entry["keys"],
                "is_read": entry["all_read"],
                "scan_type": scan.scan_type,
                "scanned_at": format_datetime_display(entry["latest_notification"]),
                "added_count": scan.added_count,
                "added_items": added_items,
                "needs_review": any(bool(item.get("needs_review")) for item in added_items),
            }
        )
    return page, has_more


def unread_notification_total(session):
    return session.exec(
        select(func.count(func.distinct(DashboardNotification.scan_id)))
        .select_from(DashboardNotification)
        .where(DashboardNotification.read_at.is_(None))
    ).one()
