"""Sistem tepsisinin başlattığı, sadece geri döngüde dinleyen Windows sunucusu."""

import asyncio
import os
import socket
import sqlite3
import sys
import threading
from http.client import HTTPConnection
from pathlib import Path
from zipfile import ZipFile

from app.core.defaults import DefaultsError, load_defaults

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / ".port"
HOST = "127.0.0.1"


def listener():
    for port in (*range(8000, 8021), 0):
        sock = socket.socket()
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, port))
            return sock
        except OSError as error:
            sock.close()
            if not port or error.winerror not in (10013, 10048):
                raise
    raise OSError("Yerel sunucu için boş port bulunamadı.")


def dependencies():
    load_defaults()
    import pypdfium2

    from app.windows.ocr import library

    tesserocr = library()
    import fastapi
    import uvicorn

    from app import doctor

    if not doctor.dependencies(strict=True) or not doctor.mail_pdf():
        return False
    with tesserocr.PyTessBaseAPI(path="./runtime/tessdata", lang="tur"):
        pass
    doctor.check("Python, PDFium ve Türkçe OCR", True)
    return True


def _verify_update_archive(name):
    from app.windows.manage import STORE, backups, digest, version

    archive = STORE / name
    previous = ROOT.with_name("EkstreTakip.previous")
    if (
        not name.startswith("auto_")
        or not previous.is_dir()
        or not name.endswith(f"_v{version(previous)}.zip")
        or archive not in backups()
        or digest(archive) != archive.with_suffix(".sha256").read_text(encoding="ascii").strip()
    ):
        raise RuntimeError("Güncelleme yedeği doğrulanamadı.")
    with ZipFile(archive) as bundle:
        for path in (ROOT / "data/database").glob("*.db"):
            if path.relative_to(ROOT).as_posix() not in bundle.NameToInfo:
                raise RuntimeError("Güncelleme yedeğinde veritabanı eksik.")


def validate(online=False, *, verified_update=False):
    from app import doctor
    from app.core.config import SETTINGS
    from app.core.lifecycle import on_startup

    if not dependencies():
        return False
    if SETTINGS.https:
        raise RuntimeError("Yerel Windows kurulumu için HTTPS=false kullanın.")
    if not online:
        if not (ROOT / "data/database/kredi_ekstre.db").is_file():
            raise RuntimeError("Ana veritabanı eksik.")
        on_startup(verified_update=verified_update)
    if not doctor.database_checks(SETTINGS):
        return False
    for path in (ROOT / "data/database").glob("*.db"):
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                return False
        finally:
            db.close()
    if online:
        if not PORT.is_file():
            print("[UYARI] Uygulama kapalı. Başlat menüsünden Ekstre Takip'i açın.")
            return False
        port = int(PORT.read_text())
        return doctor.check("Giriş ekranı", doctor.local_login(HOST, port)) and doctor.assets_ok(
            HOST, port
        )
    with listener() as sock:
        asyncio.run(serve(sock, probe=True))
    return True


async def _check_server_ready(app, port, probe):
    from app import doctor

    if getattr(app.state, "missing_defaults", False):
        if probe or not await asyncio.to_thread(_error_page_ready, port):
            raise RuntimeError("Yapılandırma hatası sayfasına ulaşılamadı.")
    elif not await asyncio.to_thread(doctor.local_login, HOST, port) or not await asyncio.to_thread(
        doctor.assets_ok, HOST, port
    ):
        raise RuntimeError("Tarayıcı erişimi doğrulanamadı.")


async def serve(sock, *, probe=False):
    import uvicorn
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from app.main import app

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    config = uvicorn.Config(
        app,
        log_level="warning",
        access_log=False,
        proxy_headers=False,
        use_colors=False,
        lifespan="off" if probe else "on",
        host=HOST,
        port=sock.getsockname()[1],
        timeout_graceful_shutdown=15,
    )
    server = uvicorn.Server(config)

    def watch_parent():
        try:
            os.read(0, 1)
        finally:
            server.should_exit = True

    if not probe:
        threading.Thread(target=watch_parent, daemon=True).start()
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started and not task.done() and not server.should_exit:  # noqa: ASYNC110 - Uvicorn hazır olma durumunu bir bayrakla bildirir.
            await asyncio.sleep(0.1)
        if not server.started:
            await task
            raise RuntimeError("Sunucu başlatılamadı.")
        port = sock.getsockname()[1]
        await _check_server_ready(app, port, probe)
        if probe:
            return
        temp = PORT.with_suffix(".tmp")
        temp.write_text(str(port), encoding="ascii")
        temp.replace(PORT)
        await task
    finally:
        server.should_exit = True
        if not task.done():
            await task
        if not probe:
            PORT.unlink(missing_ok=True)


def _error_page_ready(port):
    connection = HTTPConnection(HOST, port, timeout=3)
    try:
        connection.request("GET", "/login")
        response = connection.getresponse()
        return response.status == 503 and b"app/defaults/settings.json" in response.read(8192)
    finally:
        connection.close()


def main():
    os.chdir(ROOT)
    if len(sys.argv) > 1:
        command = sys.argv[1]
        if command == "dependencies":
            return dependencies()
        if command == "validate-update":
            _verify_update_archive(sys.argv[2])
            return validate(verified_update=True)
        return validate(online=command == "health")
    # Dosya kilidinin dizini de yapılandırmaya bağlıdır.
    from app.main import app

    if getattr(app.state, "missing_defaults", False):
        with listener() as sock:
            asyncio.run(serve(sock))
        return True
    from app.core.locking import file_lock

    with file_lock("windows-server", blocking=False) as acquired:
        if not acquired:
            raise RuntimeError("Uygulama zaten çalışıyor.")
        with listener() as sock:
            asyncio.run(serve(sock))
    return True


if __name__ == "__main__":
    try:
        sys.exit(0 if main() else 1)
    except DefaultsError as exc:
        sys.exit(str(exc))
    except Exception as exc:  # noqa: BLE001 - Başlatıcıya yalnızca güvenli tanı bilgisini ilet.
        detail = str(exc) if type(exc) is RuntimeError else type(exc).__name__
        print("[HATA] Windows sistem kontrolü: " + detail, file=sys.stderr)
        sys.exit(1)
