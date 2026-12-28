"""Birden çok süreçte ortak, tarihli JSON satırları. Arşivler diske açılmaz."""

import json
import os
import re
import shutil
from contextlib import suppress
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from app.core.config import DEFAULTS, PROJECT_ROOT, TURKEY_TIMEZONE
from app.core.locking import file_lock

ROOT = PROJECT_ROOT / "data/logs"
MB = 1024**2
LIMITS = {
    "application": DEFAULTS["LOG_APPLICATION_MAX_MB"] * MB,
    "errors": DEFAULTS["LOG_ERROR_MAX_MB"] * MB,
}
CAP = DEFAULTS["LOG_MAX_TOTAL_MB"] * MB
YEARS = DEFAULTS["LOG_RETENTION_YEARS"]
PART = re.compile(r"(application|errors)\.(\d{4}-\d\d-\d\d)\.(\d+)\.log")
MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[012])\.zip")
ACTIVE = {"application.log", "errors.log"}


def cutoff(day):
    try:
        return day.replace(year=day.year - YEARS)
    except ValueError:
        return day.replace(year=day.year - YEARS, day=28)


def _safe(path):
    if path.is_symlink() or path.resolve() != path.absolute():
        raise OSError("Log yolu geçersiz.")
    return path


def _inventory():
    _safe(ROOT)
    if not ROOT.exists():
        return []
    files = [_safe(p) for p in ROOT.glob("*.log") if p.name in ACTIVE or PART.fullmatch(p.name)]
    folder = _safe(ROOT / "archive")
    for year in folder.glob("[0-9][0-9][0-9][0-9]"):
        files.extend(_safe(p) for p in _safe(year).glob("*.zip") if MONTH.fullmatch(p.name))
    return files


def _day(path):
    # Bir yedek geri açıldığında dosya zamanları değişebilir.
    with path.open("rb") as stream, suppress(ValueError, KeyError, TypeError, RecursionError):
        first = json.loads(stream.readline(4096))
        return datetime.fromisoformat(first["time"]).date()
    return datetime.fromtimestamp(path.stat().st_mtime, TURKEY_TIMEZONE).date()


def _rotate(path, day, size):
    if not path.exists():
        return False
    stat = path.stat()
    previous = _day(path)
    if stat.st_size and (day > previous or stat.st_size + size > LIMITS[path.stem]):
        dest = path.with_name(f"{path.stem}.{previous}.{stat.st_mtime_ns}.log")
        suffix = stat.st_mtime_ns
        while dest.exists():
            suffix += 1
            dest = path.with_name(f"{path.stem}.{previous}.{suffix}.log")
        path.rename(dest)
        return True
    return False


def _age(path):
    part = PART.fullmatch(path.name)
    if part:
        return part[2], int(part[3])
    return path.stem + "-00", 0


def _trim(files, extra=0):
    used = sum(p.stat().st_size for p in files) + extra
    if used <= CAP:
        return
    for path in sorted((p for p in files if p.name not in ACTIVE), key=_age):
        used -= path.stat().st_size
        path.unlink()
        if used <= CAP:
            return
    if used > CAP:
        raise OSError("Log kotası dolu.")


def append(record):
    raw = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    day = datetime.now(TURKEY_TIMEZONE).date()
    names = ["application"]
    if record["level"] in ("ERROR", "CRITICAL"):
        names.append("errors")
    with file_lock("log-files"):
        _safe(ROOT).mkdir(parents=True, exist_ok=True, mode=0o700)
        paths = [_safe(ROOT / (name + ".log")) for name in names]
        rotated = 0
        for path in paths:
            if _rotate(path, day, len(raw)):
                rotated += 1
        _trim(_inventory(), len(raw) * len(paths))
        for path in paths:
            with os.fdopen(
                os.open(
                    path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600
                ),
                "ab",
            ) as stream:
                stream.write(raw)
    return rotated


def _members(archive):
    for info in archive.infolist():
        part = PART.fullmatch(info.filename)
        if not part or info.file_size > 64 * MB or info.flag_bits & 1:
            raise BadZipFile("Geçersiz log arşivi.")
        yield info, part


def _copy_archive(path, out, expired):
    if not path.exists():
        return set()
    copied = set()
    with ZipFile(path) as archive:
        for info, part in _members(archive):
            if part[2] < expired:
                continue
            with archive.open(info) as src, out.open(info.filename, "w") as dest:
                shutil.copyfileobj(src, dest)
            copied.add(info.filename)
    return copied


def _check_source(archive, item):
    # Kesinti sonrası ZIP ve özgün parça birlikte kalabilir.
    with archive.open(item.name) as stored, item.open("rb") as original:
        while True:
            block = original.read(65536)
            if stored.read(65536) != block:
                raise OSError("Aynı adlı log parçaları uyuşmuyor.")
            if not block:
                return


def _pack(path, parts, expired):
    _safe(path.parent).mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        with ZipFile(tmp, "w", ZIP_DEFLATED) as out:
            copied = _copy_archive(path, out, expired)
            for item in parts:
                if item.name not in copied:
                    out.write(item, item.name)
        with ZipFile(tmp) as check:
            if check.testzip() is not None:
                raise OSError("ZIP doğrulanamadı.")
            for item in parts:
                if item.name in copied:
                    _check_source(check, item)
            empty = not check.namelist()
        if empty:
            path.unlink(missing_ok=True)
        else:
            tmp.replace(path)
        for item in parts:
            item.unlink()
    finally:
        tmp.unlink(missing_ok=True)


def _due(day, month):
    start = date.fromisoformat(month + "-01")
    age = (day.year - start.year) * 12 + day.month - start.month
    return age >= DEFAULTS["LOG_ARCHIVE_INTERVAL_MONTHS"]


def _groups(files, day, expired):
    groups = {}
    for path in files:
        if path.name in ACTIVE:
            continue
        stamp = _age(path)[0]
        month = stamp[:7]
        if month < expired[:7] or (path.suffix == ".log" and stamp < expired):
            path.unlink()
        elif path.suffix == ".zip":
            if month == expired[:7]:
                groups.setdefault(month, [])
        elif _due(day, month):
            groups.setdefault(month, []).append(path)
    return groups


def maintain(now):
    day = now.date()
    expired = cutoff(day).isoformat()
    with file_lock("log-files"):
        _safe(ROOT).mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in ACTIVE:
            _rotate(_safe(ROOT / name), day, 0)
        groups = _groups(_inventory(), day, expired)
        for month, parts in groups.items():
            _pack(_safe(ROOT / "archive" / month[:4] / (month + ".zip")), parts, expired)
        _trim(_inventory())
        return sum(bool(parts) for parts in groups.values())


def revision():
    import hashlib

    with file_lock("log-files"):
        stats = [(p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in _inventory()]
    return hashlib.sha256(
        str((datetime.now(TURKEY_TIMEZONE).date(), sorted(stats))).encode()
    ).hexdigest()


def summary():
    with file_lock("log-files"):
        files = _inventory()
        zipped = [p for p in files if p.suffix == ".zip"]
        return {
            "active": sum(p.stat().st_size for p in files if p.suffix == ".log"),
            "compressed": sum(p.stat().st_size for p in zipped),
            "archives": len(zipped),
            "limit": CAP,
            "years": YEARS,
        }


def _within(stamp, start, end):
    return (not start or stamp >= start) and (not end or stamp <= end)


def _chunks(path, start, end):
    # İndirme sırasında ağ istemcisini beklerken Windows dosya kilidi tutma.
    if path.suffix == ".log":
        if path.name in ACTIVE or _within(_age(path)[0], start, end):
            with file_lock("log-files"), _safe(path).open("rb") as src:
                data = src.read(64 * MB)
            yield data
        return
    if not _within(path.stem, start and start[:7], end and end[:7]):
        return
    with file_lock("log-files"), ZipFile(_safe(path)) as archive:
        names = [
            info.filename
            for info, part in _members(archive)
            if part[1] == "application" and _within(part[2], start, end)
        ]
    for name in sorted(names, reverse=True):
        with file_lock("log-files"), ZipFile(_safe(path)) as archive:
            if archive.getinfo(name).file_size > 64 * MB:
                raise BadZipFile("Log girdisi çok büyük.")
            data = archive.read(name)
        yield data


def _rows(chunk):
    end = len(chunk)
    while end > 0:
        index = chunk.rfind(b"\n", 0, end)
        if 1 < end - index <= 4097:
            with suppress(ValueError, RecursionError):
                row = json.loads(chunk[index + 1 : end])
                if isinstance(row, dict) and isinstance(row.get("time"), str):
                    yield row
        end = index


def _archived_copies(files, start, end):
    # A crash between ZIP replacement and source cleanup may leave both copies.
    parts = {
        p.name: p
        for p in files
        if PART.fullmatch(p.name)
        and p.name.startswith("application.")
        and _within(_age(p)[0], start, end)
    }
    months = {_age(p)[0][:7] for p in parts.values()}
    duplicates = set()
    for path in files:
        if path.suffix != ".zip" or path.stem not in months:
            continue
        with ZipFile(_safe(path)) as archive:
            for info, _ in _members(archive):
                item = parts.get(info.filename)
                if item and item.stat().st_size == info.file_size:
                    with suppress(OSError):
                        _check_source(archive, item)
                        duplicates.add(item)
    return duplicates


def records(start, end):
    # errors.log, application.log içindeki hataların ikinci kopyasıdır.
    with file_lock("log-files"):
        files = _inventory()
        duplicates = _archived_copies(files, start, end)
    candidates = [
        p
        for p in files
        if p not in duplicates and (p.name.startswith("application.") or p.suffix == ".zip")
    ]
    for path in sorted(
        candidates, key=lambda p: ("9999", 0) if p.name in ACTIVE else _age(p), reverse=True
    ):
        with suppress(FileNotFoundError):
            for chunk in _chunks(path, start, end):
                for row in _rows(chunk):
                    if _within(row["time"][:10], start, end):
                        yield row
