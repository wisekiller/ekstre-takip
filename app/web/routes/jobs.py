from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app.core.account_settings import integration_settings
from app.persistence.activity import log_application_activity as write_activity_log
from app.jobs.queue import QueueFullError, create_job, ensure_job_permission, read_job, request_cancel, retry_job
from app.web.dependencies import require_csrf, require_gemini, require_page_login as require_login


router = APIRouter()


@router.get("/jobs/{job_id}")
def job_status(job_id: str, _: None = Depends(require_login)):
    return read_job(job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, _: None = Depends(require_login), csrf: None = Depends(require_csrf)):
    status = request_cancel(job_id)
    return {"ok": True, "status": status}


@router.post("/jobs/{job_id}/retry")
def retry_failed_job(
    job_id: str,
    request: Request,
    _: None = Depends(require_login),
    csrf: None = Depends(require_csrf),
):
    require_gemini()
    retry_job(job_id)
    write_activity_log("Yükleme yeniden başlatıldı", f"Arka plan işi yeniden kuyruğa alındı: {job_id}", request)
    return {"ok": True, "job_id": job_id}


@router.post("/fetch-mails-now")
def fetch_mails_now(request: Request, _: None = Depends(require_login), csrf: None = Depends(require_csrf)):
    ensure_job_permission("mail-scan")
    require_gemini()
    settings = integration_settings()
    if not settings["email_user"].strip() or not settings["email_password"].strip():
        raise HTTPException(400, "Mail taraması için Ayarlar → Entegrasyonlar bölümüne Gmail adresini ve uygulama parolasını girin.")
    try:
        job_id = create_job("mail-scan", {"scan_type": "Manuel"}, reuse_existing=False)
    except QueueFullError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    write_activity_log("Mail taraması başlatıldı", "Manuel mail taraması başlatıldı.", request)
    return JSONResponse({"ok": True, "job_id": job_id}, status_code=202)
