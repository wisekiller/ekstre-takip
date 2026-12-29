"""SQLite ve kullanıcı arşivi yollarını doğrula."""

import shutil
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
            raise RuntimeError(f"Bağlantılı yol kullanılamaz: {part}")


def _sidecars(path):
    return [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]


def prepare_database(path):
    _check_path(path)
    for sidecar in _sidecars(path):
        _check_path(sidecar)
        if sidecar.exists() and (not path.is_file() or not sidecar.is_file()):
            raise RuntimeError(f"SQLite dosya grubu eksik: {path}")
    if path.exists() and (not path.is_file() or not path.stat().st_size):
        raise RuntimeError(f"Veritabanı boş veya geçersiz: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)


def prepare_layout(root, main, uploads):
    if (
        main == root / "data/database/kredi_ekstre.db"
        and not main.exists()
        and (
            (root / main.name).exists()
            or any(main.parent.glob("account_*.db*"))
            or any(p.is_dir() and any(p.iterdir()) for p in (root / "uploads", uploads))
        )
    ):
        raise RuntimeError("Arşiv mevcut ancak ana veritabanı eksik. Yeni kurulum durdu.")
    prepare_database(main)


def account_removal_paths(main, uploads, scope):
    """Silmeden önce hesap yollarının tamamını doğrula."""
    if scope.is_owner or scope.id <= 0:
        raise ValueError("Ana hesap silinemez.")
    root = Path(uploads)
    database = account_database_path(main, scope.id)
    # Hesap silinirken diskte kalan kimlik bazlı arşiv de silinir.
    directories = (root / scope.directory_name, root / "accounts" / str(scope.id))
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
            if (
                child.is_symlink()
                or (hasattr(child, "is_junction") and child.is_junction())
                or child.is_mount()
            ):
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
