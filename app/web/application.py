from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import SETTINGS, UI_DIR
from app.core.lifecycle import lifespan
from app.jobs.queue import (
    FeatureDeniedError,
    JobNotFoundError,
    JobNotRetryableError,
    JobQueueError,
    QueueFullError,
)
from app.web.dependencies import AuthenticationRequired
from app.web.routes import (
    account,
    banks,
    dashboard,
    jobs,
    logs,
    reminders,
    settings,
    statements,
    updates,
    users,
)
from app.web.routes.telegram import router as telegram_router
from app.web.routes.telegram import settings_router as telegram_settings_router
from app.web.security import AccountScopeMiddleware, RequestLimitsMiddleware, apply_security_headers

IMAGES_DIR = UI_DIR / "images"

app = FastAPI(
    title=SETTINGS.app_name,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
app.add_middleware(RequestLimitsMiddleware)
app.add_middleware(AccountScopeMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=SETTINGS.secret_key,
    session_cookie="kredi_ekstre_session",
    max_age=60 * 60 * 24 * SETTINGS.session_max_days,
    same_site="lax",
    https_only=SETTINGS.https,
)
app.include_router(telegram_router)
app.include_router(telegram_settings_router)
# Jinja sayfaları ve partials sunucuda kalır. Yalnızca bu dizinleri yayımla.
app.mount("/resources", StaticFiles(directory=IMAGES_DIR), name="resources")
for asset in ("css", "js", "vendor"):
    app.mount(f"/static/{asset}", StaticFiles(directory=UI_DIR / asset), name=f"static_{asset}")

for router in (
    account.router,
    banks.router,
    dashboard.router,
    settings.router,
    jobs.router,
    logs.router,
    reminders.router,
    statements.router,
    updates.router,
    users.router,
):
    app.include_router(router)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(
        IMAGES_DIR / "credit.png",
        media_type="image/png",
    )


@app.exception_handler(AuthenticationRequired)
async def not_authenticated_handler(request: Request, exc: AuthenticationRequired):
    if request.method == "GET" and request.url.path in ("/", "/login"):
        return RedirectResponse(url="/login", status_code=303)
    return JSONResponse({"detail": "Oturum sona erdi. Yeniden giriş yapın."}, status_code=401)


@app.exception_handler(JobQueueError)
async def job_queue_error_handler(_: Request, exc: JobQueueError):
    status_codes = {
        QueueFullError: 429,
        JobNotFoundError: 404,
        JobNotRetryableError: 409,
        FeatureDeniedError: 403,
    }
    return JSONResponse(
        {"detail": str(exc), "error_code": exc.__class__.__name__},
        status_code=next(
            (code for error_type, code in status_codes.items() if isinstance(exc, error_type)), 500
        ),
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    # Yalnız kurucunun yerel HTTP sitesi bu başlığı ekler. Tünel doğrudan Uvicorn'a gelir.
    if SETTINGS.https and request.headers.get("x-ekstre-local-http") == "1":
        return JSONResponse({"detail": "HTTPS adresinizi kullanın."}, status_code=403)
    probe = (
        getattr(request.app.state, "staged", False)
        and request.method == "GET"
        and request.url.path == "/"
        and not request.headers.get("cookie")
        and request.client is not None
        and request.client.host == "127.0.0.1"
    )
    if getattr(request.app.state, "validating", False) and not probe and (request.method, request.url.path) != (
        "GET",
        "/login",
    ):
        return JSONResponse(
            {"detail": "Bakım sürüyor."}, status_code=503, headers={"Retry-After": "15"}
        )
    response = await call_next(request)
    return apply_security_headers(request, response)
