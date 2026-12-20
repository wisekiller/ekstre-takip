from app.core.account_scope import account_uploads_dir
import json
import os
import re
import time
import uuid
from datetime import datetime

from sqlmodel import select
from app.persistence.database import Session

from app.persistence.activity import log_application_activity as write_activity_log
from app.core.config import TURKEY_TIMEZONE
from app.persistence.database import engine
from app.jobs.queue import JobCancelledError
from app.core.locking import file_lock, release_file_lock, try_file_lock
from app.mail.imap_client import fetch_and_process_emails
from app.persistence.models import (
    BackgroundJob,
    DashboardNotification,
    MonthPanel,
    NotificationOutbox,
    ScanHistory,
)
from app.statements.validation import normalize_bank_name, safe_json_dict, safe_json_list
from app.statements.management import process_single_pdf_file
from app.notifications.messages import scan_notification_entry
from app.notifications.reminders import notify_mail_scan_error
from app.integrations.telegram import telegram_is_configured, telegram_notifications_enabled


def _run_mail_check_job(scan_type="Otomatik", cancel_event=None, scan_id=None):
    added_items = []
    result_items = []
    batch_key = f"scan-statements:{uuid.uuid4().hex}"
    chunk = []
    size = 0
    batch_keys = []
    with Session(engine) as session:
        scan = session.get(ScanHistory, scan_id) if scan_id else None
        if scan is None:
            scan = ScanHistory(scan_type=scan_type)
        scan.status = "running"
        session.add(scan)
        session.flush()
        scan_id = scan.id
        if cancel_event and getattr(cancel_event, "job_id", None):
            job = session.get(BackgroundJob, cancel_event.job_id)
            if job:
                job_payload = safe_json_dict(job.payload)
                job_payload["scan_id"] = scan_id
                job.payload = json.dumps(job_payload, ensure_ascii=False)
        session.commit()

    def record_statement(session, statement, needs_review, file_path):
        nonlocal size
        item = {
            "status": "added", "statement_id": statement.id, "bank_name": normalize_bank_name(statement.bank_name),
            "statement_date": statement.statement_date, "total_debt": float(statement.total_debt) if statement.total_debt is not None else None,
            "needs_review": needs_review, "file_name": os.path.basename(file_path),
            "source_type": statement.source_type,
            "uid": (statement.mail_uid or "").rsplit("|", 1)[-1],
        }
        session.add(DashboardNotification(
            notification_key=f"scan:{scan_id}:{statement.notification_id}",
            scan_id=scan_id, payload=json.dumps(item, ensure_ascii=False),
        ))
        if telegram_is_configured() and telegram_notifications_enabled(session):
            # Her seferinde yalnızca açık, boyutu sınırlı parçayı güncelle.
            entry = scan_notification_entry(statement, needs_review)
            current = session.get(NotificationOutbox, batch_keys[-1]) if chunk else None
            length = len(entry.encode("utf-16-le")) // 2 + 2
            if current is None or current.status != "collecting" or size + length > 3500:
                chunk.clear()
                size = 0
            if not chunk:
                batch_keys.append(f"{batch_key}:{len(batch_keys)}")
            chunk.append(entry)
            size += length
            message = f"💳 Yeni ekstreler eklendi ({len(chunk)})\n\n" + "\n\n".join(chunk)
            if len(chunk) == 1:
                session.add(NotificationOutbox(notification_key=batch_keys[-1], message=message,
                                               status="collecting", intended_at=time.time()))
            else:
                current.message = message

    def process_and_collect(file_path, mail_uid=None, source_hash=None, source_type="mail_pdf"):
        result = process_single_pdf_file(
            file_path, mail_uid=mail_uid, source_hash=source_hash, source_type=source_type, cancel_event=cancel_event,
            defer_statement_notifications=True,
            on_statement_saved=lambda db, statement, review: record_statement(db, statement, review, file_path),
        )
        if result:
            result = dict(result)
            result.setdefault("file_name", os.path.basename(file_path))
            result["source_type"] = source_type
            if mail_uid:
                result["uid"] = mail_uid.rsplit("|", 1)[-1]
            result_items.append(result)
        if result and result.get("status") == "added":
            added_items.append(result)

        return result

    failure = None
    item_errors = []
    try:
        progress_callback = getattr(cancel_event, 'report_progress', None)
        item_errors = fetch_and_process_emails(
            process_and_collect,
            account_uploads_dir(),
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            automatic=scan_type == "Otomatik",
        ) or []
    except Exception as exc:
        failure = exc
    unreadable = sum(bool(item.get("needs_review") and item.get("message")) for item in added_items)
    reported = {item.get("uid") for item in result_items if item.get("status") not in ("added", "duplicate")}
    for error in item_errors:
        message = str(error)
        uid_match = re.search(r"\bUID\s+(\d+)\b", message, re.IGNORECASE)
        if not uid_match or uid_match.group(1) not in reported:
            result_items.append({
                "status": "error", "bank_name": "İşlenemeyen mail/ek",
                "message": message, "retryable": bool(getattr(error, "retryable", False)),
            })
    if unreadable:
        item_errors.append(f"{unreadable} ekstre okunamadı. Kontrol gerekli.")
    with Session(engine) as session:
        current_month_key = datetime.now(TURKEY_TIMEZONE).strftime("%Y-%m")
        if not session.get(MonthPanel, current_month_key):
            session.add(MonthPanel(month_key=current_month_key, created_by_scan_type=scan_type))
        scan = session.get(ScanHistory, scan_id)
        _finalize_history(session, scan)
        if isinstance(failure, JobCancelledError):
            scan.status = "cancelled"
        elif failure:
            scan.status = "partial" if scan.added_count else "error"
        else:
            scan.status = "partial" if item_errors else "success"
        scan.error = type(failure).__name__ if failure else (" ".join(item_errors)[:1000] or None)
        for key in batch_keys:
            batch = session.get(NotificationOutbox, key)
            if batch and batch.status == "collecting":
                batch.status = "pending"
        session.commit()
    if failure:
        raise failure
    if item_errors:
        detail = (
            f"{scan_type} tarama kısmen tamamlandı: {len(added_items)} yeni ekstre; "
            f"{len(item_errors) + max(0, unreadable - 1)} mail/ek işlenemedi."
        )
        write_activity_log("Mail taraması kısmen tamamlandı", detail)
        if scan_type != "Otomatik":
            notify_mail_scan_error(scan_type, " ".join(item_errors)[:1000])
    else:
        write_activity_log(
            "Mail taraması tamamlandı",
            f"{scan_type} tarama: {len(added_items)} yeni ekstre.",
        )
    return {
        "added_items": added_items,
        "result_items": result_items,
        "retryable": any(item.get("retryable") for item in result_items) or any(getattr(e, "retryable", False) for e in item_errors),
    }


def run_mail_check_job(scan_type="Otomatik", cancel_event=None, scan_id=None):
    cross_process_lock = try_file_lock("mail-scan")
    if cross_process_lock is None:
        return {"added_items": [], "result_items": [{"status": "error", "bank_name": "Tarama başlatılamadı", "message": "Başka bir mail taraması halen devam ediyor."}], "busy": True, "message": "Başka bir mail taraması halen devam ediyor."}
    try:
        return _run_mail_check_job(scan_type, cancel_event=cancel_event, scan_id=scan_id)
    except JobCancelledError:
        raise
    except Exception as exc:
        error_text = type(exc).__name__
        write_activity_log(
            "Mail taraması başarısız",
            f"{scan_type} mail taramasında hata oluştu: {error_text}",
        )
        if scan_type != "Otomatik":
            notify_mail_scan_error(scan_type, error_text)
        raise
    finally:
        release_file_lock(cross_process_lock)


def _finalize_history(session, scan):
    items = {item.get("statement_id"): item for item in safe_json_list(scan.added_items)}
    for payload in session.exec(select(DashboardNotification.payload).where(
        DashboardNotification.scan_id == scan.id
    ).order_by(DashboardNotification.created_at)):
        item = safe_json_dict(payload)
        if item.get("statement_id") is not None:
            items[item["statement_id"]] = item
    scan.added_count = len(items)
    scan.added_items = json.dumps(list(items.values()), ensure_ascii=False)


def recover_interrupted_mail_scans():
    with file_lock("mail-scan", blocking=False) as acquired:
        if not acquired:
            return
        with Session(engine) as session:
            for scan in session.exec(select(ScanHistory).where(ScanHistory.status == "running")).all():
                _finalize_history(session, scan)
                scan.status = "partial" if scan.added_count else "error"
                scan.error = "Mail taraması kesintiye uğradı."
            for batch in session.exec(select(NotificationOutbox).where(NotificationOutbox.status == "collecting")).all():
                batch.status = "pending"
            session.commit()
