"""Yerel, salt okunur kurulum denetimi. Dış hizmetlere istek göndermez."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from app.core.console_style import ERROR, OK, WARN, paint
from app.core.defaults import DefaultsError

ROOT = Path(__file__).resolve().parents[1]


def check(label, ok, *, optional=False):
    tag, color = ("[OK]", OK) if ok else ("[UYARI]", WARN) if optional else ("[HATA]", ERROR)
    print(paint(tag, color), label)
    return bool(ok or optional)


def command(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=8, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def dependencies(*, strict=False, timezone=None):
    ok = True
    different = []
    missing = []
    path = ROOT / "app/requirements.txt"
    if not path.is_file():
        path = ROOT / "requirements.txt"
    for line in path.read_text(encoding="utf8").splitlines():
        name, sep, pin = line.strip().partition("==")
        if not sep:
            continue
        try:
            current = version(name)
        except PackageNotFoundError:
            if name.lower() == "tzdata" and timezone is not None and not strict:
                check(
                    "tzdata eksik. Sistemin saat dilimi verisi kullanılabiliyor.",
                    False,
                    optional=True,
                )
            else:
                missing.append(name)
            continue
        if current != pin:
            different.append(f"{name} {current} → {pin}")
    if different:
        ok &= check(
            "Sürüm farkı (" + str(len(different)) + ") — " + ", ".join(different),
            False,
            optional=not strict,
        )
    if missing:
        ok &= check("Eksik paketler — " + ", ".join(missing), False)
    return ok


def mail_pdf():
    """Yerel kitaplıkları ve Türkçe fontları gerçek bir dönüşümle sınar."""
    import io

    import pdfplumber
    from pdfminer.pdfexceptions import PDFException
    from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

    sample = "<table><tr><td>İşlem Çığ Ödeme</td><td>1.234,56 TL</td></tr></table>"
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "app/mail/render.py")],
            input=sample.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        with pdfplumber.open(io.BytesIO(result.stdout)) as pdf:
            ok = "İşlem Çığ Ödeme 1.234,56 TL" in pdf.pages[0].extract_text()
    except (
        OSError,
        subprocess.SubprocessError,
        PDFException,
        MalformedPDFException,
        PdfminerException,
        IndexError,
        ValueError,
        TypeError,
    ):
        ok = False
    if not ok and os.name != "nt":
        print(
            "Paketleri kontrol edin: apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core"
        )
    return check("WeasyPrint ve Türkçe PDF metni", ok)


def _check_account_schemas(path, username=None):
    from app.core.config import SETTINGS
    from app.persistence.database_layout import account_database_path, account_files

    accounts = account_files(
        path, SETTINGS.resolve_project_path(SETTINGS.uploads_dir), username or SETTINGS.app_user
    )
    for account in account_database_path(path, 0).parent.glob("account_*.db"):
        if account.is_symlink():
            raise RuntimeError("Hesap veritabanı bağlantılı bir dosya.")
        if account not in accounts:
            check(
                f"Kayıtlı hesaba ait olmayan dosya korunuyor: {account.name!r}",
                False,
                optional=True,
            )
            continue
        with closing(sqlite3.connect(account.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            if accounts[account]:
                if (
                    db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or db.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise RuntimeError(f"{account.name}: SQLite bütünlüğü doğrulanamadı.")
                check(f"Silme işlemi bekliyor: {account.name}", False, optional=True)
                continue
            _validate_file(db, account)


def _validate_file(db, path):
    from app.persistence.migrations import validate_schema

    try:
        validate_schema(db.execute)
        retained = {
            "bank_catalog": "banka kataloğu",
            "card_owner_backup_34": "kart sahibi yedeği",
            "card_owner_migration_34": "eşleşmemiş kart sahibi",
            "telegram_notifications_enabled": "Telegram gönderim tercihi",
            "telegram_chat_enabled": "sohbet tercihi",
            "telegram_reminder_days": "ödeme hatırlatma tercihleri",
            "global_pdf_max_pages": "PDF sayfa sınırı",
        }
        labels = [
            retained[key] for (key,) in db.execute("SELECT key FROM appsetting") if key in retained
        ]
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='paymentreminder'"
        ).fetchone():
            labels.append("eski ödeme kayıtları")
        pending = db.execute(
            "SELECT count(*) FROM appsetting WHERE key GLOB 'account_database:*' AND value='deferred'"
        ).fetchone()[0]
        if pending:
            check(
                f"{pending} hesabın entegrasyon ayarları açılamadı. Şifreleme anahtarını kontrol edin.",
                False,
                optional=True,
            )
        if labels:
            check(f"{path.name} · Korunan eski kayıtlar: {', '.join(labels)}", False, optional=True)
    except RuntimeError as exc:
        raise RuntimeError(f"{path.name}: {exc}") from exc
    except sqlite3.Error as exc:
        raise RuntimeError(
            f"{path.name}: SQLite kontrolü başarısız ({type(exc).__name__})."
        ) from exc


def database_checks(settings):
    from cryptography.fernet import InvalidToken

    from app.core.account_settings import account_cipher
    from app.persistence.database import engine, main_database_path

    path = main_database_path(engine)
    if not check("Veritabanı dosyası", path.is_file()):
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            _validate_file(db, path)
            row = db.execute(
                "SELECT u.id, i.encrypted_settings FROM appuser u LEFT JOIN accountintegration i "
                "ON u.id=i.user_id WHERE u.username=? AND u.role='admin' AND u.active=1",
                (settings.app_user,),
            ).fetchone()
        _check_account_schemas(path, settings.app_user)
    except RuntimeError as exc:
        return check(str(exc), False)
    except (OSError, sqlite3.Error):
        return check("Veritabanı bağlantısı ve tablolar", False)
    if not check("Yönetici hesabı", row is not None):
        return False
    if row[1]:
        try:
            integration = json.loads(account_cipher(row[0]).decrypt(row[1].encode()))
            if not isinstance(integration, dict) or not isinstance(
                integration.get("gemini_api_key", ""), str
            ):
                raise TypeError("Geçersiz entegrasyon ayarları.")
        except (InvalidToken, ValueError, TypeError, AttributeError):
            return check(
                "Entegrasyon ayarları açılamadı. İlk kurulumdaki anahtarı kontrol edin.", False
            )
        configured = bool(integration.get("gemini_api_key", "").strip())
        if not configured:
            check("Gemini API anahtarı henüz girilmedi.", False, optional=True)
    else:
        check("Gemini API anahtarı (ilk servis başlangıcını kontrol edin)", False, optional=True)
    dirs = [
        path.parent,
        settings.resolve_project_path(settings.uploads_dir),
        settings.resolve_project_path(settings.locks_dir),
    ]
    return check(
        "Veri dizinleri ve yazma izinleri",
        all(p.is_dir() and os.access(p, os.W_OK | os.X_OK) for p in dirs),
    )


def local_login(host="127.0.0.1", port=8000):
    try:
        with closing(HTTPConnection(host, port, timeout=3)) as conn:
            conn.request("GET", "/login")
            response = conn.getresponse()
            return response.status == 200 and b"csrfTokenInput" in response.read(256_000)
    except (OSError, HTTPException):
        return False


def asset_ok(host, port, path, types):
    relative = path.removeprefix("/static/").replace("/resources/", "images/")
    try:
        expected = (ROOT / "app/ui" / relative).read_bytes()
        with closing(HTTPConnection(host, port, timeout=3)) as conn:
            conn.request("GET", path)
            response = conn.getresponse()
            mime = response.getheader("Content-Type", "").split(";")[0].strip().lower()
            return (
                response.status == 200
                and mime in types
                and bool(expected)
                and response.read(len(expected) + 1) == expected
            )
    except (OSError, HTTPException):
        return False


def assets_ok(host="127.0.0.1", port=8000):
    js = ("text/javascript", "application/javascript")
    css = ("text/css",)
    assets = (
        ("/static/css/login.css", css),
        ("/static/css/dashboard.css", css),
        ("/static/vendor/bootstrap-5.3.9/bootstrap.min.css", css),
        ("/static/vendor/bootstrap-icons-1.13.2/bootstrap-icons.min.css", css),
        ("/static/vendor/bootstrap-5.3.9/bootstrap.bundle.min.js", js),
        ("/static/js/theme.js", js),
        ("/static/js/login.js", js),
        ("/static/js/toast.js", js),
        ("/static/js/money.js", js),
        ("/static/js/dashboard.js", js),
        ("/resources/login-card-art.webp", ("image/webp",)),
    )
    failed = [path for path, types in assets if not asset_ok(host, port, path, types)]
    for path in failed:
        print(f"[HATA] Arayüz dosyası alınamadı veya içeriği farklı: {path}")
    return check("Arayüz dosyaları (CSS, Bootstrap, JavaScript ve görsel)", not failed)


def main():
    ok = check(
        "Python 3.11+ ve SQLite 3.35+",
        sys.version_info >= (3, 11) and sqlite3.sqlite_version_info >= (3, 35),
    )
    if not (ROOT / ".env").is_file():
        check(".env dosyası bulunamadı.", False)
        return 1
    try:
        from dotenv import dotenv_values

        config = dotenv_values(ROOT / ".env", encoding="utf-8-sig")
        if not check("GEMINI_MODEL", bool((config.get("GEMINI_MODEL") or "").strip())):
            return 1
        from app.core.config import SETTINGS

        ok &= dependencies(strict="--strict" in sys.argv[1:], timezone=SETTINGS.timezone)
        if not os.getenv("INTEGRATION_ENCRYPTION_KEY"):
            check("Ayrı INTEGRATION_ENCRYPTION_KEY tanımlanmamış.", False, optional=True)
        if not SETTINGS.https:
            check(
                "HTTP trafiği şifrelenmez. Yalnızca güvenilir yerel ağda kullanın.",
                False,
                optional=True,
            )
        ok &= database_checks(SETTINGS)
        poppler = all(shutil.which(tool) for tool in ("pdftoppm", "pdfinfo"))
        if not poppler:
            ok &= check("Poppler araçları bulunamadı.", False)
        languages = command("tesseract", "--list-langs")
        ok &= check(
            "Tesseract OCR ve seçilen dil",
            bool(languages)
            and all(lang in languages.splitlines() for lang in SETTINGS.ocr_language.split("+")),
        )
        ok &= mail_pdf()
        unit = "kredi-ekstre.service" if Path(sys.prefix) == ROOT / "venv" else "ekstre.service"
        ok &= check(unit, command("systemctl", "is-active", "--quiet", unit) is not None)
        login = check("Sunucu içi giriş ekranı", local_login())
        ok &= login
        # Güncellemenin doğrulama aşamasında yalnızca /login açık.
        if login and not (ROOT / ".ekstre-maintenance/validating").exists():
            ok &= assets_ok()
    except DefaultsError as exc:
        print(str(exc))
        return 1
    except ModuleNotFoundError as exc:
        print(f"[HATA] Python modülü bulunamadı ({exc.name}).")
        return 1
    except Exception as exc:  # noqa: BLE001 - Tanılama çıkışında hassas hata metinlerini gösterme.
        # Hata metinleri bağlantı adresleri ve gizli değerler içerebilir.
        print(f"[HATA] Yapılandırma ve bağımlılıkları kontrol edin ({type(exc).__name__}).")
        return 1
    print(
        paint("Temel kontroller başarılı.", OK)
        if ok
        else paint("Hatalı adımları kontrol edin.", ERROR)
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
