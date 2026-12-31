import contextlib
import json
import logging
import threading
import time
import uuid

from sqlalchemy import delete
from sqlmodel import func, select

from app.core.account_scope import account_uploads_dir, current_account, feature_allowed
from app.core.account_settings import integration_settings, mail_ready
from app.core.config import SETTINGS
from app.core.locking import file_lock
from app.core.log_diagnostics import REASONS, UNKNOWN_JOB_ERROR, safe_error
from app.core.permissions import FEATURE_LABELS, Feature, disabled_features
from app.core.retry import retry_delay
from app.core.system_log import JOB, elapsed_ms, event
from app.jobs.status import ACTIVE
from app.persistence.database import GlobalSession, account_session, engine
from app.persistence.models import AppUser, BackgroundJob
from app.persistence.statement_files import get_valid_file_path, queue_statement_file_deletion

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 8
MAIL_RETRY_SECONDS = 3600
MAX_PENDING = SETTINGS.job_max_pending
FAILED_UPLOAD_RETENTION_DAYS = SETTINGS.failed_upload_retention_days
JOB_FEATURES = {"upload": Feature.MANUAL_PDF, "mail-scan": Feature.MAIL_PDF}
MAX_IDLE_SECONDS = 15
_WAKE = {kind: threading.Event() for kind in JOB_FEATURES}


def wake_workers():
    for signal in _WAKE.values():
        signal.set()


class JobCancelledError(Exception):
    pass


class RetryableJobError(Exception):
    def __init__(self, message, *, diagnostic=None):
        super().__init__(message)
        self.diagnostic = diagnostic


class JobQueueError(Exception):
    pass


class FeatureDeniedError(JobQueueError):
    pass


def ensure_job_permission(kind: str) -> None:
    feature = JOB_FEATURES.get(kind)
    if feature is not None and not feature_allowed(feature):
        raise FeatureDeniedError(f"{FEATURE_LABELS[feature]} izniniz kapalı.")


def _worker_can_start(kind: str) -> bool:
    feature = JOB_FEATURES.get(kind)
    account = current_account.get()
    if kind == "mail-scan" and not mail_ready(integration_settings()):
        return False
    if feature is None or account is None:
        return True
    with GlobalSession(engine) as db:
        user = db.get(AppUser, account.id)
        return bool(
            user and user.active and feature.value not in disabled_features(user.disabled_features)
        )


class QueueFullError(JobQueueError):
    pass


class JobNotFoundError(JobQueueError):
    pass


class JobNotRetryableError(JobQueueError):
    pass


class CancelToken:
    def __init__(self, job_id):
        self.job_id = job_id
        self.checked = self.reported = float("-inf")
        self.cancelled = False

    def check_now(self):
        self.checked = float("-inf")
        return self.is_set()

    def is_set(self):
        if time.monotonic() - self.checked < 0.15:
            return self.cancelled
        self.checked = time.monotonic()
        with account_session() as db:
            job = db.get(BackgroundJob, self.job_id)
            self.cancelled = job is None or job.cancel_requested
            return self.cancelled

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.is_set():
                return True
            time.sleep(min(0.2, max(0, deadline - time.monotonic())))
        return self.is_set()

    def report_progress(self, stage, message, current=None, total=None):
        if stage == "scanning" and current != total and time.monotonic() - self.reported < 0.4:
            return
        self.reported = time.monotonic()
        with account_session() as db:
            job = db.get(BackgroundJob, self.job_id)
            if not job or job.status not in ACTIVE:
                return
            previous = {}
            with contextlib.suppress(json.JSONDecodeError, TypeError, AttributeError):
                previous = json.loads(job.result or "{}").get("progress") or {}
            progress = {
                "stage": str(stage),
                "message": str(message),
            }
            if current is None:
                current = previous.get("current")
            if total is None:
                total = previous.get("total")
            if current is not None:
                progress["current"] = max(0, int(current))
            if total is not None:
                progress["total"] = max(0, int(total))
            job.result = json.dumps({"progress": progress}, ensure_ascii=False)
            db.add(job)
            db.commit()


def _require_queue_capacity(db):
    count = db.exec(
        select(func.count()).select_from(BackgroundJob).where(BackgroundJob.status.in_(ACTIVE))
    ).one()
    if count >= MAX_PENDING:
        raise QueueFullError("İş kuyruğu dolu. İşlemlerin tamamlanmasını bekleyin.")


def create_job(kind, payload=None, *, reuse_existing=True):
    ensure_job_permission(kind)
    with file_lock("job-queue"), account_session() as db:
        if kind == "mail-scan":
            existing = db.exec(
                select(BackgroundJob).where(
                    BackgroundJob.kind == kind, BackgroundJob.status.in_(ACTIVE)
                ).limit(1)
            ).first()
            if existing:
                if reuse_existing:
                    return existing.id
                raise QueueFullError("Başka bir mail taraması zaten devam ediyor.")
        _require_queue_capacity(db)
        job = BackgroundJob(
            id=uuid.uuid4().hex,
            kind=kind,
            payload=json.dumps(payload or {}),
            created=time.time(),
            next_attempt=0,
        )
        db.add(job)
        db.commit()
        _WAKE[job.kind].set()
        return job.id


INVALID_JOB_ERROR = "İş verisi bozuk veya geçersiz JSON içeriyor."
CLEANUP_ERROR = "İptal temizliği tamamlanamadı. Kayıtları kontrol edin."
RETRY_SUFFIX = {
    "mail-scan": f" Mail taraması {MAX_ATTEMPTS} denemede tamamlanamadı.",
    "upload": f" Manuel dosya {MAX_ATTEMPTS} denemede işlenemedi; dosya yeniden deneme için korundu.",
}


def _public_job_error(job):
    # Older workers could save arbitrary exception text in this field.
    if not job.error or job.error in (INVALID_JOB_ERROR, CLEANUP_ERROR):
        return job.error
    reason = job.error.removesuffix(RETRY_SUFFIX.get(job.kind, ""))
    return (
        job.error
        if reason in REASONS.values() or reason == UNKNOWN_JOB_ERROR
        else UNKNOWN_JOB_ERROR
    )


def _upload_payload(raw):
    payload = _job_payload(raw)
    path = payload.get("file_path")
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ValueError("Invalid upload path")
    return payload


def _can_retry(job):
    if job.kind != "upload" or job.status != "error":
        return False
    try:
        path = _upload_payload(job.payload)["file_path"]
        return bool(get_valid_file_path(account_uploads_dir(), path))
    except (ValueError, TypeError, OSError):
        return False


def read_job(job_id):
    with account_session() as db:
        job = db.get(BackgroundJob, job_id)
        if not job:
            raise JobNotFoundError("İş bulunamadı veya süresi doldu.")
        try:
            result = json.loads(job.result) if job.result else None
        except (json.JSONDecodeError, TypeError):
            result = None
        return {
            "kind": job.kind,
            "status": job.status,
            "result": result,
            "error": _public_job_error(job),
            "attempts": job.attempts,
            "max_attempts": MAX_ATTEMPTS if job.status == "deferred" else job.attempts or None,
            "next_attempt": job.next_attempt or None,
            "can_retry": _can_retry(job),
        }


def request_cancel(job_id):
    with file_lock("job-queue"), account_session() as db:
        job = db.get(BackgroundJob, job_id)
        if not job:
            raise JobNotFoundError("İş bulunamadı.")
        if job.status in ACTIVE:
            job.cancel_requested = True
            job.status = "cancelling"
            job.next_attempt = 0
            db.add(job)
            db.commit()
            _WAKE[job.kind].set()
        return job.status


def retry_job(job_id):
    with file_lock("job-queue"), account_session() as db:
        job = db.get(BackgroundJob, job_id)
        if not job:
            raise JobNotFoundError("İş bulunamadı veya süresi doldu.")
        ensure_job_permission(job.kind)
        if not _can_retry(job):
            raise JobNotRetryableError("İş verisi geçersiz veya yükleme dosyası bulunamadı.")
        _require_queue_capacity(db)
        job.status = "queued"
        job.error = None
        job.result = None
        job.cancel_requested = False
        job.attempts = 0
        job.next_attempt = 0
        job.finished = None
        db.add(job)
        db.commit()
        _WAKE[job.kind].set()
        return job.id


def _job_payload(raw):
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise TypeError("payload object required")
    return payload


def purge_finished_jobs(now):
    with file_lock("job-queue"), account_session() as db:
        db.exec(
            delete(BackgroundJob).where(
                BackgroundJob.finished < now - 7 * 86400,
                BackgroundJob.status.notin_(ACTIVE),
                ~((BackgroundJob.kind == "upload") & (BackgroundJob.status == "error")),
            )
        )
        db.commit()


def _cleanup_expired_uploads(db, kind, now):
    if kind != "upload":
        return
    expired_uploads = db.exec(
        select(BackgroundJob).where(
            BackgroundJob.kind == "upload",
            BackgroundJob.status == "error",
            BackgroundJob.finished.is_not(None),
            BackgroundJob.finished < now - FAILED_UPLOAD_RETENTION_DAYS * 86400,
        )
    ).all()
    for expired in expired_uploads:
        try:
            expired_payload = _upload_payload(expired.payload)
        except (ValueError, TypeError):
            # Geçersiz yoldan dosya silme. Yalnız süresi dolmuş iş kaydını kaldır.
            db.delete(expired)
            continue
        try:
            if not expired_payload.get("saved_result"):
                queue_statement_file_deletion(db, account_uploads_dir(), expired_payload["file_path"])
        except Exception:
            log.exception("Expired failed-upload cleanup failed: %s", expired.id)
            continue
        db.delete(expired)


def _execute_claimed_job(worker, kind, payload, job_id):
    token = CancelToken(job_id)
    result, error, status = None, None, "done"
    failure = None
    try:
        if not payload.get("saved_result") and (token.is_set() or not _worker_can_start(kind)):
            raise JobCancelledError()
        result = worker(kind, payload, token)
    except JobCancelledError:
        status = "cancelled"
    except RetryableJobError as exc:
        failure = exc
        status, error = "deferred", safe_error(exc)
    except Exception as exc:  # noqa: BLE001 - The queue owns the final job status and diagnostic.
        failure = exc
        error = safe_error(exc)
        if (
            kind == "mail-scan"
            and payload.get("scan_type") == "Otomatik"
            and getattr(exc, "retryable", True)
        ):
            status = "deferred"
        else:
            status = "error"
    return result, error, status, failure


def _schedule_retry(job, kind, error):
    status = "deferred"
    job.attempts += 1
    if job.attempts >= MAX_ATTEMPTS:
        status = "error"
        error += RETRY_SUFFIX.get(kind, "")
        job.finished = time.time()
    else:
        job.next_attempt = time.time() + (
            MAIL_RETRY_SECONDS if kind == "mail-scan" else retry_delay(job.attempts)
        )
        job.finished = None
    return status, error


def _report_result(status, failure, **fields):
    level = {"error": logging.ERROR, "deferred": logging.WARNING}.get(status, logging.INFO)
    code = status
    if fields["operation"] == "mail-scan" and status in ("deferred", "error"):
        code = f"mail_{status}"
    if status in ("deferred", "error"):
        fields["maximum"] = MAX_ATTEMPTS if status == "deferred" else fields["attempt"]
    if isinstance(failure, RetryableJobError) and failure.diagnostic:
        fields.update(failure.diagnostic)
    if failure and getattr(failure, "stage", None):
        fields.update(
            stage=failure.stage,
            timeout_seconds=getattr(failure, "timeout_seconds", None),
            operation="IMAP",
        )
    event(code, level, state=status, exc=failure, **fields)


def _final_job_status(job_id, status, failure):
    if status not in ("error", "deferred"):
        return status, failure
    with account_session() as db:
        job = db.get(BackgroundJob, job_id)
        if job.cancel_requested and not _job_payload(job.payload).get("saved_result"):
            return "cancelled", None
    return status, failure


def run_one(worker, cleanup, on_terminal_error=None, *, kind):
    with file_lock(f"job-executor-{kind}", blocking=False) as acquired:
        if not acquired:
            return False
        with file_lock("job-queue"), account_session() as db:
            now = time.time()
            _cleanup_expired_uploads(db, kind, now)
            job = db.exec(
                select(BackgroundJob)
                .where(
                    BackgroundJob.kind == kind,
                    BackgroundJob.status.in_(ACTIVE),
                    BackgroundJob.next_attempt <= now,
                )
                .order_by(BackgroundJob.created)
                .limit(1)
            ).first()
            if not job:
                db.commit()
                return False
            job.status = "cancelling" if job.cancel_requested else "running"
            try:
                payload = _job_payload(job.payload)
            except (json.JSONDecodeError, TypeError, ValueError):
                job.status = "error"
                job.error = INVALID_JOB_ERROR
                job.next_attempt = 0
                job.finished = time.time()
                db.add(job)
                db.commit()
                event("invalid_job", logging.ERROR, job=job.id, operation=kind, state="error")
                return True
            db.add(job)
            db.commit()
            job_id, kind = job.id, job.kind
            attempt = job.attempts + 1
            wait_ms = max(0, round((now - (job.next_attempt or job.created)) * 1000))
        context = JOB.set(job_id)
        started = time.monotonic()
        scan_type = payload.get("scan_type", "Manuel") if kind == "mail-scan" else None
        try:
            event(
                "job_start",
                attempt=attempt,
                operation=kind,
                scan_type=scan_type,
                state="running",
                wait_ms=wait_ms,
            )
            result, error, status, failure = _execute_claimed_job(worker, kind, payload, job_id)
        finally:
            JOB.reset(context)
        with file_lock("job-queue"):
            status, failure = _final_job_status(job_id, status, failure)
            if status == "cancelled":
                try:
                    cleanup(kind, payload)
                    status, error = "cancelled", None
                except Exception as exc:  # noqa: BLE001 - Record cleanup failure once below.
                    failure = exc
                    status, error = (
                        "error",
                        CLEANUP_ERROR,
                    )
            with account_session() as db:
                job = db.get(BackgroundJob, job_id)
                if status == "deferred":
                    status, error = _schedule_retry(job, kind, error)
                else:
                    job.finished = time.time()
                    job.attempts = attempt
                delay = (
                    max(0, round(job.next_attempt - time.time())) if status == "deferred" else None
                )
                if status != "deferred":
                    job.next_attempt = 0
                job.status, job.error = status, error
                job.result = json.dumps(result, ensure_ascii=False) if result is not None else None
                db.add(job)
                db.commit()
        _report_result(
            status,
            failure,
            job=job_id,
            operation=kind,
            scan_type=scan_type,
            attempt=attempt,
            wait_ms=wait_ms,
            duration_ms=elapsed_ms(started),
            retry_after_seconds=delay,
        )
        if (
            status == "error"
            and kind == "mail-scan"
            and payload.get("scan_type") == "Otomatik"
            and on_terminal_error
        ):
            try:
                on_terminal_error(payload, error or "Mail taraması başarısız oldu.")
            except Exception:
                log.exception("Terminal mail-scan notification failed: %s", job_id)
        return True


def start_worker(worker, cleanup, stop, on_terminal_error=None, *, kind, run_in_accounts):
    wake = _WAKE[kind]

    def run():
        return run_one(worker, cleanup, on_terminal_error=on_terminal_error, kind=kind)

    def loop():
        delay = 1
        while True:
            wake.clear()
            if stop.is_set():
                break
            try:
                worked = run_in_accounts(run)
            except Exception:
                log.exception("Job dispatcher failed")
                worked = False
            if stop.is_set():
                break
            delay = 1 if worked or wake.wait(delay) else min(delay * 2, MAX_IDLE_SECONDS)

    thread = threading.Thread(target=loop, daemon=True, name=f"durable-job-{kind}")
    thread.start()
    return thread
