"""Yapılandırma eksikken yalnızca hata sayfası ve yerel görselleri sunulur."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

_UI = Path(__file__).resolve().parents[1] / "ui"
_PAGE = (_UI / "missing_defaults.html").read_text(encoding="utf-8")
_ASSETS = {
    "/favicon.ico": _UI / "images/credit.png",
    "/resources/credit-dark.png": _UI / "images/credit-dark.png",
    "/resources/login-card-art.webp": _UI / "images/login-card-art.webp",
    **{
        f"/static/{path}": _UI / path
        for path in (
            "css/typography.css",
            "css/login.css",
            "css/theme.css",
            "js/theme.js",
            "vendor/bootstrap-5.3.9/bootstrap.min.css",
            "vendor/bootstrap-icons-1.13.2/bootstrap-icons.min.css",
            "vendor/bootstrap-icons-1.13.2/fonts/bootstrap-icons.woff2",
            "vendor/bootstrap-icons-1.13.2/fonts/bootstrap-icons.woff",
            "vendor/schibsted-grotesk-v7/latin.woff2",
            "vendor/schibsted-grotesk-v7/latin-ext.woff2",
        )
    },
}
_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.state.missing_defaults = True


@app.middleware("http")
async def unavailable(request: Request, call_next):
    if request.method in {"GET", "HEAD"}:
        asset = _ASSETS.get(request.url.path)
        if asset and asset.is_file():
            return FileResponse(asset, headers=_HEADERS)
        if "application/json" not in request.headers.get("accept", ""):
            return HTMLResponse(_PAGE, status_code=503, headers=_HEADERS)
    return JSONResponse({"detail": "Yapılandırma hatası"}, status_code=503, headers=_HEADERS)
