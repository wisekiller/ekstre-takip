import json
import logging
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from sqlmodel import func, select

from app.core.account_scope import account_uploads_dir
from app.core.config import TURKEY_TIMEZONE
from app.core.locking import file_lock, release_file_lock, try_file_lock
from app.core.system_log import JOB, elapsed_ms, event
from app.integrations.telegram import (
    telegram_access_current,
    telegram_target,
)
from app.jobs.queue import JobCancelledError
from app.mail.imap_client import fetch_and_process_emails
from app.notifications.messages import scan_notification_entry
from app.notifications.statement_notifications import notify_mail_scan_error
from app.persistence.activity import log_application_activity as write_activity_log
from app.persistence.activity_events import summary
from app.persistence.database import Session, engine
from app.persistence.models import (
    BackgroundJob,
    DashboardNotification,
    MonthPanel,
    NotificationOutbox,
    ScanHistory,
)
from app.statements.management import process_single_pdf_file
from app.statements.validation import (
    bank_identity,
    bank_name_is_unknown,
    card_label_and_owner,
    safe_json_dict,
    safe_json_list,
)


def _start_scan(scan_type, scan_id, cancel_event):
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

    return scan_id


def _collect_scan_errors(result_items, item_errors):
    unreadable = sum(
        bool(item.get("needs_review") and item.get("message"))
        for item in result_items
        if item.get("status") == "added"
    )
    reported = {
        item.get("uid") for item in result_items if item.get("status") not in ("added", "duplicate")
    }
    for error in item_errors:
        message = str(error)
        uid_match = re.search(r"\bUID\s+(\d+)\b", message, re.IGNORECASE)
        if not uid_match or uid_match.group(1) not in reported:
            result_items.append(
                {
                    "status": "error",
                    "bank_name": "İşlenemeyen mail/ek",
                    "message": message,
                    "retryable": bool(getattr(error, "retryable", False)),
                }
            )
    if unreadable:
        item_errors.append(f"{unreadable} ekstre okunamadı. Kontrol gerekli.")
    return unreadable


def _finish_scan(scan_type, scan_id, failure, item_errors, batch_keys):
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


class _ScanNotifications:
    def __init__(self, scan_id):
        self.scan_id = scan_id
        self.batch_key = f"scan-statements:{uuid.uuid4().hex}"
        self.chunk = []
        self.size = 0
        self.batch_keys = []

    def record(self, session, statement, needs_review):
        _, owner = card_label_and_owner(statement.bank_name, statement.card_last_4)
        item = {
            "statement_id": statement.id,
            "bank_name": bank_identity(statement.bank_name)[0],
            "card": statement.card_last_4 or "",
            "owner": owner,
            "statement_date": statement.statement_date,
            "needs_review": needs_review,
            "uid": (statement.mail_uid or "").rsplit("|", 1)[-1],
        }
        session.add(
            DashboardNotification(
                notification_key=f"scan:{self.scan_id}:{statement.notification_id}",
                scan_id=self.scan_id,
                payload=json.dumps(item, ensure_ascii=False),
            )
        )
        target = telegram_target()
        if target and telegram_access_current():
            # Her seferinde yalnızca açık, boyutu sınırlı parçayı güncelle.
            entry = scan_notification_entry(statement, needs_review)
            current = session.get(NotificationOutbox, self.batch_keys[-1]) if self.chunk else None
            length = len(entry.encode("utf-16-le")) // 2 + 2
            if current is None or current.status != "collecting" or self.size + length > 3500:
                self.chunk.clear()
                self.size = 0
            if not self.chunk:
                self.batch_keys.append(f"{self.batch_key}:{len(self.batch_keys)}")
            self.chunk.append(entry)
            self.size += length
            message = f"💳 Yeni ekstreler eklendi ({len(self.chunk)})\n\n" + "\n\n".join(self.chunk)
            if len(self.chunk) == 1:
                session.add(
                    NotificationOutbox(
                        notification_key=self.batch_keys[-1],
                        target=target,
                        message=message,
                        status="collecting",
                        intended_at=time.time(),
                    )
                )
            else:
                current.message = message


def _scan_result(result, scan_type):
    item = dict(result)
    if diagnostic := item.pop("_diagnostic", None):
        event("mail_item", logging.WARNING, stage="processing", **diagnostic)
    if scan_type == "Manuel" and item.get("retryable"):
        item.update(
            status="error",
            bank_name="İşlenemeyen ekstre",
            message="Gemini geçici olarak kullanılamıyor. Gmail taramasını daha sonra yeniden başlatabilirsiniz.",
        )
    item["unknown_bank"] = bank_name_is_unknown(item.get("bank_name"))
    return item


def _run_mail_check_job(scan_type="Otomatik", cancel_event=None, scan_id=None):
    started = time.monotonic()
    result_items = []
    scan_id = _start_scan(scan_type, scan_id, cancel_event)
    notifications = _ScanNotifications(scan_id)
    event("mail", operation="IMAP", scan_type=scan_type)

    def process_and_collect(file_path, mail_uid=None, source_hash=None, source_type="mail_pdf"):
        result = process_single_pdf_file(
            file_path,
            mail_uid=mail_uid,
            source_hash=source_hash,
            source_type=source_type,
            cancel_event=cancel_event,
            defer_statement_notifications=True,
            on_statement_saved=notifications.record,
        )
        if result:
            result = _scan_result(result, scan_type)
            result.setdefault("file_name", Path(file_path).name)
            result["source_type"] = source_type
            if mail_uid:
                result["uid"] = mail_uid.rsplit("|", 1)[-1]
            result_items.append(result)

        return result

    try:
        progress_callback = getattr(cancel_event, "report_progress", None)
        item_errors = (
            fetch_and_process_emails(
                process_and_collect,
                account_uploads_dir(),
                cancel_event=cancel_event,
                progress_callback=progress_callback,
                automatic=scan_type == "Otomatik",
            )
            or []
        )
    except Exception as exc:
        item_errors = []
        _collect_scan_errors(result_items, item_errors)
        if not JOB.get() and not isinstance(exc, JobCancelledError):
            event(
                "mail_error",
                logging.ERROR,
                exc=exc,
                operation="IMAP",
                scan_type=scan_type,
                stage=getattr(exc, "stage", None),
                timeout_seconds=getattr(exc, "timeout_seconds", None),
                duration_ms=elapsed_ms(started),
            )
        _finish_scan(scan_type, scan_id, exc, item_errors, notifications.batch_keys)
        raise
    added_count = sum(item.get("status") == "added" for item in result_items)
    unreadable = _collect_scan_errors(result_items, item_errors)
    _finish_scan(scan_type, scan_id, None, item_errors, notifications.batch_keys)
    event(
        "partial" if item_errors else "scan",
        logging.WARNING if item_errors else logging.INFO,
        operation="IMAP",
        scan_type=scan_type,
        duration_ms=elapsed_ms(started),
        reason="partial" if item_errors else None,
        count=added_count,
    )
    if item_errors:
        detail = summary(
            scan_type,
            f"{added_count} yeni ekstre",
            f"{len(item_errors) + max(0, unreadable - 1)} mail/ek işlenemedi",
        )
        _scan_activity("mail.partial", scan_type, detail)
        if scan_type != "Otomatik":
            notify_mail_scan_error(scan_type, " ".join(item_errors)[:1000])
    else:
        _scan_activity(
            "mail.done",
            scan_type,
            summary(
                scan_type,
                f"{added_count} yeni ekstre" if added_count else "Yeni ekstre bulunamadı",
            ),
        )
    return {
        "result_items": result_items,
        "retryable": any(item.get("retryable") for item in result_items)
        or any(getattr(e, "retryable", False) for e in item_errors),
    }


def _mail_failure_reason(exc):
    from app.core.log_diagnostics import KNOWN

    if exc.args and isinstance(exc.args[0], str) and exc.args[0] in KNOWN:
        return KNOWN[exc.args[0]]
    cause = exc.__cause__ or exc
    if isinstance(cause, TimeoutError):
        return "Bağlantı zaman aşımına uğradı"
    if isinstance(cause, ConnectionError):
        return "Mail sunucusuna bağlanılamadı"
    return "Mail kontrolü tamamlanamadı"


def _scan_activity(code, scan_type, detail):
    write_activity_log(code, detail, username="Sistem" if scan_type == "Otomatik" else None)


def run_mail_check_job(scan_type="Otomatik", cancel_event=None, scan_id=None):
    cross_process_lock = try_file_lock("mail-scan")
    if cross_process_lock is None:
        return {
            "result_items": [
                {
                    "status": "error",
                    "bank_name": "Tarama başlatılamadı",
                    "message": "Başka bir mail taraması halen devam ediyor.",
                }
            ],
            "busy": True,
            "message": "Başka bir mail taraması halen devam ediyor.",
        }
    try:
        return _run_mail_check_job(scan_type, cancel_event=cancel_event, scan_id=scan_id)
    except JobCancelledError:
        raise
    except Exception as exc:
        error_text = type(exc).__name__
        reason = _mail_failure_reason(exc)
        _scan_activity("mail.failed", scan_type, summary(scan_type, reason))
        if scan_type != "Otomatik":
            notify_mail_scan_error(scan_type, error_text)
        raise
    finally:
        release_file_lock(cross_process_lock)


def _finalize_history(session, scan):
    # Yeni taramalarda tek kaynak bildirim satırlarıdır. Önceki kayıtları yeniden yazma.
    if scan.added_items is None:
        scan.added_count = session.exec(
            select(func.count()).select_from(DashboardNotification)
            .where(DashboardNotification.scan_id == scan.id)
        ).one()
        return
    items = {item.get("statement_id"): item for item in safe_json_list(scan.added_items) if isinstance(item, dict)}
    for payload in session.exec(
        select(DashboardNotification.payload)
        .where(DashboardNotification.scan_id == scan.id)
        .order_by(DashboardNotification.created_at)
    ):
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
            for scan in session.exec(
                select(ScanHistory).where(ScanHistory.status == "running")
            ).all():
                _finalize_history(session, scan)
                scan.status = "partial" if scan.added_count else "error"
                scan.error = "Mail taraması kesintiye uğradı."
            for batch in session.exec(
                select(NotificationOutbox).where(NotificationOutbox.status == "collecting")
            ).all():
                batch.status = "pending"
            session.commit()
