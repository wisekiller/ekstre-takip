import os
import shutil
import sqlite3
import stat
import time
from contextlib import closing, suppress
from pathlib import Path
from threading import Lock

from sqlmodel import select

from app.core.account_scope import (
    AccountUnavailable,
    account_scope,
    account_uploads_dir,
    current_account,
)
from app.persistence.database import GlobalSession, main_database_path
from app.persistence.database_layout import account_database_path
from app.persistence.models import AppUser

_ARCHIVE_SUMMARY = {}
_ARCHIVE_SUMMARY_LOCK = Lock()


def clear_archive_summary():
    with _ARCHIVE_SUMMARY_LOCK:
        _ARCHIVE_SUMMARY.clear()


def _archive_summary(uploads_dir):
    cache_key = os.path.realpath(uploads_dir)
    with _ARCHIVE_SUMMARY_LOCK:
        cached = _ARCHIVE_SUMMARY.get(cache_key)
        if cached and time.monotonic() < cached[0]:
            return cached[1]
        size, pdf_count = 0, 0
        for root, _, files in os.walk(cache_key):
            for file_name in files:
                path = Path(root) / file_name
                if path.suffix.lower() != ".pdf" or path.is_symlink():
                    continue
                try:
                    size += path.stat().st_size
                    pdf_count += 1
                except OSError:
                    continue
        result = size, pdf_count
        _ARCHIVE_SUMMARY[cache_key] = time.monotonic() + 30, result
        return result


def _directory_size(directory: str) -> int | None:
    """İzlenen dizindeki dosyaların toplam boyutu. Bağlantı hedeflerine girme."""
    total = 0
    pending = [directory]
    try:
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue  # Tarama sırasında silinen geçici dosya.
                    if stat.S_ISREG(info.st_mode):
                        total += info.st_size
                    elif stat.S_ISDIR(info.st_mode) and not (
                        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        pending.append(entry.path)
    except OSError:
        return None
    return total


def _database_size(path):
    size = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            size += Path(str(path) + suffix).stat().st_size
        except OSError:
            continue
    return size


def _logo_size(directory):
    size = 0
    try:
        if directory.resolve() != directory.parent.resolve() / "images":
            return 0
        for path in directory.glob("*.png"):
            if not path.is_symlink() and path.is_file():
                size += path.stat().st_size
    except OSError:
        pass
    return size


def _history_size(path):
    """Tarama, bildirim ve bunların indeksleri için ayrılan SQLite sayfaları."""
    if not path or not Path(path).is_file():
        return None
    try:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            return db.execute("""
                SELECT sum(pgsize) FROM dbstat WHERE name IN (
                    SELECT name FROM sqlite_master
                    WHERE tbl_name IN ('scanhistory', 'dashboardnotification')
                )
            """).fetchone()[0]
    except (sqlite3.Error, OSError):
        # Bazı SQLite derlemelerinde dbstat yoktur.
        return None


def _account_disk_usage(engine):
    with GlobalSession(engine) as db:
        users = db.exec(select(AppUser).order_by(AppUser.username)).all()
    root_database = engine.url.database if engine.url.drivername.startswith("sqlite") else None
    accounts = []
    for user in users:
        with suppress(AccountUnavailable), account_scope(user):
            current_dir = Path(account_uploads_dir())
            size, count = _archive_summary(current_dir)
            path = root_database if current_account.get().is_owner else account_database_path(
                main_database_path(engine), user.id
            )
            accounts.append(
                {
                    "username": user.username,
                    "uploads_size": size,
                    "logo_size": _logo_size(current_dir.parent / "images"),
                    "uploads_pdf_count": count,
                    "database_size": _database_size(path) if path else 0,
                    "history_size": _history_size(path),
                }
            )
    return accounts


def disk_usage_summary(engine, project_root: str, uploads_dir: str):
    database = engine.url.database
    candidates = [
        project_root,
        uploads_dir,
        Path(database).parent if database else None,
        Path.cwd(),
    ]
    usage = None
    disk_path = None
    for candidate in candidates:
        if not candidate or not Path(candidate).exists():
            continue
        try:
            usage = shutil.disk_usage(candidate)
            disk_path = os.path.realpath(candidate)
            break
        except OSError:
            continue
    if usage is None:
        return None

    uploads_size, uploads_pdf_count = _archive_summary(uploads_dir)
    accounts = _account_disk_usage(engine)

    database_size = None
    if engine.url.drivername.startswith("sqlite") and engine.url.database not in (
        None,
        "",
        ":memory:",
    ):
        database_size = sum(account["database_size"] for account in accounts)
    return {
        "total": usage.total,
        "used": usage.used,
        "free": usage.free,
        "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0,
        "path": disk_path,
        "application_size": _directory_size(disk_path),
        "database_size": database_size,
        "uploads_size": uploads_size,
        "uploads_pdf_count": uploads_pdf_count,
        "accounts": accounts,
    }
