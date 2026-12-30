import asyncio
import json
import logging
import threading
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from cryptography.fernet import InvalidToken
from fastapi import FastAPI
from sqlmodel import select

from app.core.account_scope import (
    AccountUnavailable,
    account_scope,
    account_uploads_dir,
    feature_allowed,
)
from app.core.account_settings import (
    _account_preferences,
    account_clock,
    gemini_service_key,
    integration_settings,
    mail_ready,
    save_integration_settings,
)
from app.core.auth import ensure_app_user as ensure_configured_user
from app.core.config import (
    APP_PASS,
    APP_USER,
    MIN_PASSWORD_LENGTH,
    PROJECT_ROOT,
    SETTINGS,
    TURKEY_TIMEZONE,
)
from app.core.locking import file_lock, release_file_lock, try_file_lock
from app.core.permissions import Feature
from app.core.system_log import event, logging_session
from app.integrations.gemini import GeminiPermanentError
from app.integrations.telegram import ensure_telegram_webhook, telegram_is_configured
from app.jobs.queue import (
    MAIL_RETRY_SECONDS,
    FeatureDeniedError,
    QueueFullError,
    RetryableJobError,
    create_job,
    start_worker,
    wake_workers,
)
from app.jobs.status import ACTIVE
from app.mail.scanner import recover_interrupted_mail_scans, run_mail_check_job
from app.notifications.messages import REMINDER_DAYS
from app.notifications.outbox import (
    cancel_pending_notifications,
    clear_obsolete_cycle_checks,
    flush_outbox,
)
from app.notifications.personal_reminders import run_personal_reminders
from app.notifications.statement_notifications import (
    notify_mail_scan_error,
    run_delayed_mail_notifications,
    run_due_date_notifications,
)
from app.persistence.account_deletion import resume_deletions
from app.persistence.database import (
    GlobalSession,
    account_database_path,
    account_session,
    engine,
    init_db,
    main_database_path,
)
from app.persistence.database_layout import account_marker, require_account_file
from app.persistence.legacy_cleanup import cleanup, linux_update_verified
from app.persistence.log_maintenance import scheduled_cleanup
from app.persistence.models import (
    AccountIntegration,
    AppSetting,
    AppUser,
    BackgroundJob,
    ScheduledRun,
)
from app.persistence.statement_files import (
    prepare_archives,
    process_statement_file_operations,
    queue_statement_file_deletion,
)
from app.statements.management import process_single_pdf_file
from app.statements.validation import card_label, safe_json_dict

WORKER_STOP = threading.Event()
WORKER_THREADS = []
scheduler = BackgroundScheduler(timezone=TURKEY_TIMEZONE)


@asynccontextmanager
async def lifespan(app: FastAPI):
    with logging_session():
        async with _running(app):
            yield


@asynccontextmanager
async def _running(app: FastAPI):
    marker = PROJECT_ROOT / ".ekstre-maintenance" / "validating"
    pending = marker.with_name("pending")
    app.state.validating = marker.exists() or pending.exists()
    app.state.staged = False
    app.state.scheduler_lock = None
    app.state.startup_users = on_startup(verified_update=linux_update_verified(PROJECT_ROOT))
    task = None

    async def resume():
        while marker.exists():  # noqa: ASYNC110 - İşareti ayrı bir bakım süreci kaldırır.
            await asyncio.sleep(0.25)
        if pending.exists():
            start_background(app, paused=True)
            app.state.staged = True
            while pending.exists():  # noqa: ASYNC110 - Kalıcı onay güncelleyiciden gelir.
                await asyncio.sleep(0.1)
            # Bakım onayı beklenirken vadesi gelen işleri bir kez şimdi çalıştır.
            now = datetime.now(TURKEY_TIMEZONE)
            for job in scheduler.get_jobs():
                if job.next_run_time is not None and job.next_run_time < now:
                    job.modify(next_run_time=now)
            scheduler.resume()
            app.state.staged = False
            app.state.validating = False
            wake_workers()
            start_webhook(app)
        else:
            start_background(app)
            app.state.validating = False

    try:
        if app.state.validating:
            task = asyncio.create_task(resume())
        else:
            start_background(app)
        yield
    finally:
        try:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        finally:
            on_shutdown(app)


def ensure_app_user():
    created = ensure_configured_user(
        engine,
        APP_USER,
        APP_PASS,
        bootstrap=SETTINGS.app_bootstrap,
        min_password_length=MIN_PASSWORD_LENGTH,
    )
    if created:
        from app.core.config import clear_bootstrap_parameters

        clear_bootstrap_parameters()
    with file_lock("auth-users"), GlobalSession(engine) as db:
        owner = db.exec(select(AppUser).where(AppUser.username == APP_USER)).one()
        with account_scope(owner):
            settings = integration_settings()
            if db.get(AccountIntegration, owner.id) is None:
                save_integration_settings(settings)


def cleanup_job(kind, payload):
    if kind != "upload":
        return  # İptal edilen taramada daha önce kaydedilen ekstreler kalır.
    file_path = payload.get("file_path")
    if not file_path:
        raise ValueError("Temizlenecek yükleme dosyası belirtilmemiş.")
    with account_session() as db:
        directory = account_uploads_dir()
        queue_statement_file_deletion(db, directory, file_path)
        db.commit()


def _process_upload(payload, token):
    def save_upload_result(session, statement, needs_review):
        job = session.get(BackgroundJob, token.job_id)
        if job:
            job.payload = json.dumps(
                {
                    **safe_json_dict(job.payload),
                    "saved_result": {
                        "status": "added",
                        "statement_id": statement.id,
                        "bank_name": card_label(statement.bank_name, statement.card_last_4),
                        "statement_date": statement.statement_date,
                        "total_debt": float(statement.total_debt)
                        if statement.total_debt is not None
                        else None,
                        "needs_review": needs_review,
                    },
                },
                ensure_ascii=False,
            )

    result = process_single_pdf_file(
        payload["file_path"], cancel_event=token, on_statement_saved=save_upload_result
    )
    if result and result.get("retryable"):
        raise RetryableJobError(
            result.get("message") or "Gemini geçici olarak kullanılamıyor.",
            diagnostic=result.get("_diagnostic"),
        )
    return {"result_items": [result] if result else []}


def execute_job(kind, payload, token):
    if kind == "upload" and payload.get("saved_result"):
        return {"result_items": [payload["saved_result"]]}
    if kind in ("upload", "mail-scan") and not gemini_service_key():
        raise GeminiPermanentError(
            "Gemini API anahtarı kayıtlı değil. Yönetici ayarlarını kontrol edin."
        )
    if kind == "upload":
        return _process_upload(payload, token)
    if kind == "mail-scan":
        result = run_mail_check_job(
            payload.get("scan_type", "Manuel"),
            cancel_event=token,
            scan_id=payload.get("scan_id"),
        )
        if result.get("busy"):
            raise RuntimeError(result["message"])
        if result.get("retryable") and payload.get("scan_type") == "Otomatik":
            raise RetryableJobError("Geçici mail/ek hataları daha sonra yeniden denenecek.")
        if payload.get("schedule_key") and not token.is_set():
            _complete_schedule(payload["schedule_key"])
        return result
    raise ValueError("Bilinmeyen iş türü.")


def _notify_terminal_automatic_scan_failure(payload, detail):
    scan_type = payload.get("scan_type", "Otomatik")
    if key := payload.get("schedule_key"):
        _complete_schedule(key)
    notify_mail_scan_error(scan_type, detail)


def _complete_schedule(key):
    with account_session() as session:
        if not session.get(ScheduledRun, key):
            session.add(ScheduledRun(key=key))
            session.commit()


def _automatic_mail_schedule_key(now, configured_scan_time):
    if (now.hour, now.minute) < (configured_scan_time.hour, configured_scan_time.minute):
        return None
    return f"mail:{now.date().isoformat()}:{configured_scan_time.strftime('%H%M')}"


def _run_reminders(now):
    try:
        run_personal_reminders(now)
    except Exception:
        logging.getLogger(__name__).exception("Kişisel hatırlatmalar işlenemedi.")
    try:
        run_due_date_notifications()
    except Exception:
        logging.getLogger(__name__).exception("Ödeme bildirimi bakımı başarısız oldu.")
    try:
        run_delayed_mail_notifications(now)
    except Exception:
        logging.getLogger(__name__).exception("Geciken ekstre bildirimi bakımı başarısız oldu.")


def maintenance_tick(app: FastAPI):
    with file_lock("maintenance", blocking=False) as acquired:
        if not acquired:
            return
        now = datetime.now(TURKEY_TIMEZONE)
        try:
            recover_interrupted_mail_scans()
        except Exception:
            logging.getLogger(__name__).exception("Kesilen mail taraması kurtarılamadı.")
        _run_reminders(now)
        configured_scan_time = account_clock("MAIL_SCAN_TIME")
        key = _automatic_mail_schedule_key(now, configured_scan_time)
        try:
            with account_session() as db:
                completed = db.get(ScheduledRun, key) if key else True
                recent_jobs = db.exec(
                    select(BackgroundJob)
                    .where(BackgroundJob.kind == "mail-scan")
                    .order_by(BackgroundJob.created.desc())
                    .limit(20)
                ).all()
                waiting = any(job.status in ACTIVE for job in recent_jobs)
                scheduled_recent = next(
                    (
                        job
                        for job in recent_jobs
                        if key and safe_json_dict(job.payload).get("schedule_key") == key
                    ),
                    None,
                )
                backoff = (
                    scheduled_recent
                    and scheduled_recent.finished
                    and time.time() - scheduled_recent.finished < MAIL_RETRY_SECONDS
                    and scheduled_recent.status in ("error", "cancelled")
                )
            mail_settings = integration_settings()
            if (
                feature_allowed(Feature.MAIL_PDF)
                and key
                and not completed
                and not waiting
                and not backoff
                and mail_ready(mail_settings)
                and gemini_service_key()
            ):
                job_id = create_job("mail-scan", {"scan_type": "Otomatik", "schedule_key": key})
                event(
                    "schedule",
                    task="maintenance",
                    operation="mail-scan",
                    scan_type="Otomatik",
                    job=job_id,
                )
        except (FeatureDeniedError, QueueFullError):
            pass
        except Exception:
            logging.getLogger(__name__).exception("Planlı mail taraması kontrolü başarısız oldu.")
        if app.state.scheduler_lock is not None and telegram_is_configured():
            try:
                ensure_telegram_webhook()
            except Exception:
                logging.getLogger(__name__).exception("Telegram webhook bakımı başarısız oldu.")


def run_for_accounts(operation, *, include_inactive=False):
    query = select(AppUser).where(AppUser.deletion_pending.is_(False)).order_by(AppUser.id)
    if not include_inactive:
        query = query.where(AppUser.active.is_(True))
    with GlobalSession(engine) as db:
        users = db.exec(query).all()
    worked = False
    for user in users:
        try:
            with account_scope(user):
                worked = bool(operation()) or worked
        except AccountUnavailable:
            continue
        except Exception:
            logging.getLogger(__name__).exception("Hesap işi başarısız: %s", user.id)
    return worked


def _upgrade_preferences(account_db):
    """Ana kaydı önce tamamla. Kesinti halinde aynı tercihleri tekrar taşımak güvenli."""
    keys = ("telegram_notifications_enabled", "telegram_chat_enabled", "telegram_reminder_days")
    old = {
        row.key: row for row in account_db.exec(select(AppSetting).where(AppSetting.key.in_(keys)))
    }
    values = integration_settings()
    updated = _account_preferences(values.copy())
    days = old.get("telegram_reminder_days")
    if days:
        try:
            selected = json.loads(days.value)
        except ValueError:
            selected = None
        if isinstance(selected, list) and all(
            type(n) is int and n in REMINDER_DAYS for n in selected
        ):
            updated["telegram_reminder_days"] = [n for n in REMINDER_DAYS if n in selected]
        else:
            del old["telegram_reminder_days"]  # Doğrulanamayan kaydı koru.
    sending = old.get("telegram_notifications_enabled")
    disabled = sending is not None and sending.value != "true"
    if disabled:
        updated["telegram_enabled"] = False
    if updated != values:
        save_integration_settings(updated)
    if disabled:
        cancel_pending_notifications(account_db)
    for setting in old.values():
        account_db.delete(setting)
    account_db.commit()


def _prepare_accounts(*, verified_update=False):
    main = main_database_path(engine)
    uploads = PROJECT_ROOT / SETTINGS.uploads_dir
    with file_lock("auth-users"), GlobalSession(engine, expire_on_commit=False) as db:
        users = db.exec(select(AppUser).where(AppUser.deletion_pending.is_(False))).all()
        markers = {
            row.key: row.value
            for row in db.exec(
                select(AppSetting).where(AppSetting.key.startswith("account_database:"))
            )
        }
        completed = {}
        for user in users:
            key = account_marker(user.id)
            if user.username != APP_USER:
                path = account_database_path(main, user.id)
                require_account_file(path, uploads, user.id, user.username, key in markers)
                if not path.is_file():
                    continue
            with account_scope(user), account_session() as account_db:
                if verified_update:
                    cleanup(account_db)
                    account_db.commit()
                clear_obsolete_cycle_checks(account_db)
                if markers.get(key) != "ready":
                    try:
                        _upgrade_preferences(account_db)
                    except InvalidToken as exc:
                        # Anahtar geri getirildiğinde aynı hesaba yeniden dene.
                        event(
                            "integration_deferred",
                            logging.WARNING,
                            exc=exc,
                            reason="integration_key",
                        )
                        completed[key] = "deferred"
                    else:
                        completed[key] = "ready"
        for key, status in completed.items():
            db.merge(AppSetting(key=key, value=status))
        db.commit()
        return users


def on_startup(*, verified_update=False):
    init_db()
    event("database")
    ensure_app_user()
    users = _prepare_accounts(verified_update=verified_update)
    Path(account_uploads_dir()).mkdir(parents=True, exist_ok=True)
    return users


def start_background(app: FastAPI, *, paused=False):
    def dispatch(operation):
        if paused and app.state.validating:
            return False
        return run_for_accounts(operation)

    resume_deletions()
    prepare_archives(engine, strict=False, users=getattr(app.state, "startup_users", None))
    app.state.startup_users = None
    WORKER_STOP.clear()
    WORKER_THREADS.clear()
    for kind in ("upload", "mail-scan"):
        worker = start_worker(
            execute_job,
            cleanup_job,
            WORKER_STOP,
            on_terminal_error=_notify_terminal_automatic_scan_failure,
            kind=kind,
            run_in_accounts=dispatch,
        )
        WORKER_THREADS.append(worker)
    scheduler.add_job(
        run_for_accounts,
        "interval",
        seconds=60,
        id="maintenance",
        args=(lambda: maintenance_tick(app),),
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(TURKEY_TIMEZONE),
    )
    scheduler.add_job(
        run_for_accounts,
        "interval",
        seconds=15,
        id="telegram-outbox",
        args=(flush_outbox,),
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_for_accounts,
        "interval",
        seconds=10,
        id="statement-files",
        args=(lambda: process_statement_file_operations(engine, account_uploads_dir()),),
        kwargs={"include_inactive": True},
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        prepare_archives,
        "interval",
        hours=24,
        args=(engine,),
        kwargs={"strict": False},
        id="archive-audit",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        scheduled_cleanup,
        "cron",
        minute="*/15",
        second=0,
        id="log-cleanup",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        next_run_time=datetime.now(TURKEY_TIMEZONE),
    )
    scheduler.start(paused=paused)
    if not paused:
        start_webhook(app)


def start_webhook(app):
    event("ready")
    # Aynı anda yalnızca bir işçi webhook kurulumunu üstlenir.
    app.state.scheduler_lock = try_file_lock("scheduler")
    if app.state.scheduler_lock is not None:
        threading.Thread(
            target=run_for_accounts,
            args=(lambda: ensure_telegram_webhook(True),),
            daemon=True,
            name="telegram-webhook-setup",
        ).start()


def on_shutdown(app: FastAPI):
    try:
        WORKER_STOP.set()
        wake_workers()
        if scheduler.running:
            scheduler.shutdown(wait=False)
        for worker in WORKER_THREADS:
            worker.join(timeout=1)
    finally:
        release_file_lock(app.state.scheduler_lock)
        app.state.scheduler_lock = None
