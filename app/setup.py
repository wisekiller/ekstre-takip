"""Yeni kurulum için etkileşimli yönetici oluşturma. Mevcut verileri değiştirmez."""

import getpass
import os
import secrets
import sys
import tempfile
import warnings
from pathlib import Path

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from app.core.console_style import ERROR, OK, WARN, paint
from app.core.defaults import DefaultsError, checked_integer, load_defaults

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def read_template():
    if not ENV.is_file() or ENV.is_symlink():
        raise ValueError(
            ".env.example dosyasını .env olarak kopyalayın ve GEMINI_MODEL değerini girin."
        )
    with ENV.open(encoding="utf-8-sig") as stream:
        entries = list(parse_stream(stream))
    keys = [entry.key for entry in entries if entry.key]
    if any(entry.error for entry in entries) or len(keys) != len(set(keys)):
        raise ValueError(".env içinde geçersiz veya tekrarlanan ayarlar var.")
    values = dotenv_values(ENV, encoding="utf-8-sig")
    if not (values.get("GEMINI_MODEL") or "").strip():
        raise ValueError(
            ".env dosyasında GEMINI_MODEL değerini doldurup kurulumu yeniden başlatın."
        )
    if any((ROOT / name).exists() for name in ("kredi_ekstre.db", "data", "uploads", "locks")):
        raise ValueError(
            "Mevcut kurulum bulundu. Veriler korunuyor. Güncelleme adımlarını izleyin."
        )
    if any(
        key in values or key in os.environ
        for key in (
            "DATABASE_URL",
            "UPLOADS_DIR",
            "LOCKS_DIR",
            "APP_BOOTSTRAP",
            "APP_PASS",
        )
    ):
        raise ValueError(
            "Özel veri yolları veya APP_BOOTSTRAP/APP_PASS için manuel kurulum adımlarını izleyin."
        )
    if any(
        key in os.environ
        for key in (*keys, "APP_USER", "HTTPS", "SECRET_KEY", "INTEGRATION_ENCRYPTION_KEY")
    ):
        raise ValueError(
            "Kabukta .env ayarlarını geçersiz kılan değişkenler var. Temiz bir oturum kullanın."
        )
    return entries, values


def prompt(values):
    from app.core.auth import validate_new_password, validate_new_username

    default = (values.get("APP_USER") or "").strip()
    name_prompt = f"Yönetici kullanıcı adı [{default}]: " if default else "Yönetici kullanıcı adı: "
    try:
        minimum = int(values.get("MIN_PASSWORD_LENGTH", load_defaults()["MIN_PASSWORD_LENGTH"]))
    except (TypeError, ValueError):
        raise ValueError("MIN_PASSWORD_LENGTH tam sayı olmalı.") from None
    checked_integer("MIN_PASSWORD_LENGTH", minimum)
    if sys.argv[1:] == ["--wizard"]:
        name, password = sys.stdin.buffer.read(8192).decode("utf-8").split("\n", 1)
        validate_new_username(name)
        validate_new_password(password, minimum)
        return {"APP_USER": name, "HTTPS": "false"}, password
    while True:
        name = input(paint(name_prompt)).strip() or default
        try:
            validate_new_username(name)
            break
        except ValueError as error:
            print(paint(error, WARN))
    print(paint(f"En az {minimum} karakter kullanın. Yazdığınız parola ekranda görünmez.", WARN))
    while True:
        password = getpass.getpass("Yönetici parolası: ")
        try:
            validate_new_password(password, minimum)
        except ValueError as error:
            print(paint(error, WARN))
            continue
        if password == getpass.getpass("Parola tekrar: "):
            break
        print(paint("Parolalar eşleşmedi.", WARN))
    https = (values.get("HTTPS") or "false").strip().lower()
    if https not in ("true", "false"):
        raise ValueError("HTTPS true/false olmalı.")
    return {"APP_USER": name, "HTTPS": https}, password


def write_env(entries, updates):
    # Kullanıcının diğer ayarlarını ve açıklamalarını aynen koru.
    pending = updates.copy()
    path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf8", dir=ROOT, delete=False
        ) as output:
            path = Path(output.name)
            for entry in entries:
                if entry.key in pending:
                    raw = entry.original.string
                    output.write(raw[: len(raw) - len(raw.lstrip())])
                    output.write(f"{entry.key}={pending.pop(entry.key)}\n")
                else:
                    output.write(entry.original.string)
            if pending:
                output.write("\n" + "".join(f"{key}={value}\n" for key, value in pending.items()))
            output.flush()
            os.fsync(output.fileno())
        path.replace(ENV)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def main():
    try:
        load_defaults()
        entries, values = read_template()
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            updates, password = prompt(values)
        for key in ("SECRET_KEY", "INTEGRATION_ENCRYPTION_KEY"):
            if not (values.get(key) or "").strip():
                updates[key] = secrets.token_hex(32)
        os.environ.update(updates)
        # Ayarları ve kitaplıkları dosya yazmadan önce doğrula.
        from app.core.auth import ensure_app_user
        from app.core.config import SETTINGS
        from app.persistence.database import engine, init_db

        # İkinci sihirbaz eşzamanlı çalışsa bile anahtarları değiştirmesin.
        (ROOT / "data").mkdir(mode=0o700)
        write_env(entries, updates)
        init_db()
        created = ensure_app_user(
            engine,
            SETTINGS.app_user,
            password,
            bootstrap=True,
            min_password_length=SETTINGS.min_password_length,
        )
        if not created:
            raise RuntimeError("Mevcut yönetici korundu.")
        print(paint("Yapılandırma, veritabanı ve yönetici hesabı hazır.", OK))
        return 0
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print(
            paint(
                "\nKurulum iptal edildi. Gizli parola girişi için etkileşimli terminal kullanın.",
                WARN,
                stream=sys.stderr,
            ),
            file=sys.stderr,
        )
    except DefaultsError as error:
        print(str(error), file=sys.stderr)
    except (ValueError, RuntimeError) as error:
        print(paint(f"Kurulum durdu: {error}", ERROR, stream=sys.stderr), file=sys.stderr)
    except Exception as error:  # noqa: BLE001 - Kurulum sınırında yalnızca hata türünü göster.
        print(
            paint(
                f"Kurulum tamamlanamadı ({type(error).__name__}). Dosya izinlerini ve bağımlılıkları kontrol edin.",
                ERROR,
                stream=sys.stderr,
            ),
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
