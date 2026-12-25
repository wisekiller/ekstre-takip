"""Soğuk başlatmada, şema kilidi altında eski SQLite ve arşiv yollarını taşı."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path


def account_database_path(main: Path, account_id: int) -> Path:
    directory = main.parent
    if main.name == "kredi_ekstre.db" and directory.name != "database":
        directory = directory / "data" / "database"
    elif directory.name != "database":
        directory = directory / "database"
    destination = directory / f"account_{int(account_id)}.db"
    if destination == main:
        raise RuntimeError("Ana veritabanı ile hesap veritabanı aynı konumda.")
    return destination


def _check_path(path):
    # Windows'un kısa (8.3) dosya adları resolve() ile değişebilir.
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise RuntimeError(f"Bağlantılı yol otomatik taşınamaz: {part}")


def _sidecars(path):
    return [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]


def _database_exists(path):
    _check_path(path)
    for sidecar in _sidecars(path):
        _check_path(sidecar)
        if sidecar.exists() and (not path.is_file() or not sidecar.is_file()):
            raise RuntimeError(f"SQLite dosya grubu eksik: {path}")
    if path.exists() and (not path.is_file() or not path.stat().st_size):
        raise RuntimeError(f"Veritabanı boş veya geçersiz: {path}")
    return path.is_file()


def _migration_source(sources, target):
    existing = [p for p in (*sources, target) if _database_exists(p)]
    if len(existing) > 1:
        raise RuntimeError(f"Birden fazla veritabanı bulundu. Otomatik geçiş durdu: {existing}")
    return existing[0] if existing and existing[0] != target else None


def move_database(source, target):
    if not _migration_source([source], target):
        raise RuntimeError(f"Taşınacak veritabanı bulunamadı: {source}")
    # SQLite kendi günlüklerini kapatsın. Açık bağlantının WAL dosyası geride kalmamalı.
    with closing(sqlite3.connect(source.as_uri() + "?mode=rw", uri=True, timeout=3)) as db:
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise RuntimeError(f"Veritabanı kullanımda: {source}")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise RuntimeError(f"SQLite bütünlük denetimi başarısız: {source}")
    if any(p.exists() for p in _sidecars(source)):
        raise RuntimeError(f"SQLite günlüğü hâlâ açık: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if _database_exists(target):
        raise RuntimeError(f"Hedef veritabanı mevcut: {target}")
    source.rename(target)


def prepare_account_database(target, current, legacy):
    source = _migration_source([current / "account.db", legacy / "account.db"], target)
    if source:
        move_database(source, target)
    target.parent.mkdir(parents=True, exist_ok=True)


def _legacy_directory_moves(root, data, main, uploads, locks):
    moves = []
    for configured, name, destination in (
        (uploads, "uploads", data / "uploads"),
        (locks, "locks", data / "backups" / "legacy-locks"),
    ):
        if configured != data / name:
            continue
        old = root / name
        _check_path(old)
        _check_path(destination)
        if not old.exists():
            continue
        if not old.is_dir() or destination.exists():
            raise RuntimeError(f"Dizin otomatik taşınamadı: {old} → {destination}")
        if any(path.resolve().is_relative_to(old.resolve()) for path in (main, uploads, locks)):
            raise RuntimeError(f"Özel veri yolu taşınacak dizinin içinde: {old}")
        moves.append((old, destination))
    return moves


def prepare_layout(root, main, uploads, locks):
    """Her taşıma ayrı ayrı yeniden başlatılabilir. Özel yolları olduğu gibi bırak."""
    data = root / "data"
    moves = _legacy_directory_moves(root, data, main, uploads, locks)

    default_main = data / "database/kredi_ekstre.db"
    if main == root / default_main.name and default_main.exists():
        raise RuntimeError(
            "Veritabanı yeni konumda mevcut. Eski DATABASE_URL ayarını kontrol edin."
        )
    if main == default_main:
        source = _migration_source([root / main.name], main)
        if source:
            move_database(source, main)
        elif not main.exists() and (
            any(main.parent.glob("account_*.db*"))
            or any(p.is_dir() and any(p.iterdir()) for p in (root / "uploads", uploads))
        ):
            raise RuntimeError("Arşiv mevcut ancak ana veritabanı eksik. Yeni kurulum durdu.")
        main.parent.mkdir(parents=True, exist_ok=True)
    for old, destination in moves:
        destination.parent.mkdir(parents=True, exist_ok=True)
        old.rename(destination)


def account_removal_paths(main, uploads, scope):
    """Silmeden önce güncel ve eski hesap yollarının tamamını doğrula."""
    if scope.legacy or scope.id <= 0:
        raise ValueError("Ana hesap silinemez.")
    root = Path(uploads)
    database = account_database_path(main, scope.id)
    directories = (
        root / scope.directory_name,
        root / "users" / scope.previous_directory_name,
        root / "accounts" / str(scope.id),
    )
    files = (database, *_sidecars(database))
    for directory in directories:
        _check_path(directory)
        if (
            directory.name in ("", ".", "..")
            or directory.name.casefold() in {".incoming", ".moving"}
            or not directory.resolve().is_relative_to(root.resolve())
            or main.resolve().is_relative_to(directory.resolve())
            or database.resolve().is_relative_to(directory.resolve())
        ):
            raise ValueError("Hesap dizini doğrulanamadı.")
        if not directory.exists():
            continue
        if not directory.is_dir() or directory.is_mount():
            raise ValueError("Hesap dizini geçersiz.")
        for child in directory.rglob("*"):
            if child.is_symlink() or (hasattr(child, "is_junction") and child.is_junction()) or child.is_mount():
                raise ValueError("Bağlantılı hesap dizini silinemez.")
    for path in files:
        _check_path(path)
        if path.resolve() == main.resolve() or (path.exists() and not path.is_file()):
            raise ValueError("Hesap veritabanı geçersiz.")
    return directories, files


def remove_account_files(directories, files):
    for directory in directories:
        if directory.exists():
            shutil.rmtree(directory)
    for path in files:
        path.unlink(missing_ok=True)
