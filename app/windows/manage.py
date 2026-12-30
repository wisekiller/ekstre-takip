"""Kurulum, yerel yedekler ve bakım. Yüklü uygulamadan bağımsız standart Python ile çalışır."""

import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import Future
from contextlib import closing, contextmanager
from datetime import datetime
from http.client import HTTPException
from pathlib import Path, PurePosixPath, PureWindowsPath
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

if __package__:
    from app.core.console_style import ERROR, OK, WARN, paint
else:  # Bakım penceresi, kurulu dizinden bağımsız geçici kopyayı çalıştırır.
    from console_style import ERROR, OK, WARN, paint

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EkstreTakip"
STORE = ROOT.with_name("EkstreTakip-Backups")
MAGIC = "wisekiller/ekstre-takip:windows:1"
ASSET = "Ekstre-Takip-Kurulum.exe"
API = "https://api.github.com/repositories/1502371158"
RELEASE_TIMEOUT = 10
CODE = ("app", "runtime", "EkstreTakip.exe")
FILES = (*CODE, ".env", "data", ".ekstre")
VERSION = r"\d+\.\d+\.\d+"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def version(root):
    match = re.fullmatch(
        r'VERSION = "(' + VERSION + ')"', (root / "app/version.py").read_text().strip()
    )
    require(match, "Paket sürümü doğrulanamadı.")
    return match[1]


def plain(path):
    return not (
        path.is_symlink()
        or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def identify(root):
    marker = root / ".ekstre"
    require(
        root.is_dir()
        and plain(root)
        and marker.is_file()
        and plain(marker)
        and marker.read_text() == MAGIC,
        "Bu klasör Ekstre Takip kurulumuna ait değil.",
    )
    launcher = root / "EkstreTakip.exe"
    require(launcher.is_file() and plain(launcher), "Başlatıcı doğrulanamadı.")


def owned(root, *, allow_repair=False):
    identify(root)
    for name in FILES:
        path = root / name
        if allow_repair and name == "runtime" and not os.path.lexists(path):
            continue
        require(path.exists() and plain(path), "Kurulum eksik veya bağlantı içeriyor: " + name)
    if not allow_repair:
        require((root / "runtime/python.exe").is_file(), "Python çalışma ortamı bulunamadı.")
    require(plain(root / "app/version.py"), "Sürüm dosyası doğrulanamadı.")
    version(root)


def walk(path):
    require(plain(path), "Simgesel bağlantı veya bağlı klasör algılandı.")
    if path.is_dir():
        for file in path.iterdir():
            yield from walk(file)
    else:
        require(path.is_file(), "Desteklenmeyen dosya türü.")
        yield path


def inventory(root):
    for name in FILES:
        if os.path.lexists(root / name):
            yield from walk(root / name)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def backups():
    if not STORE.exists():
        return []
    require(plain(STORE), "Yedek dizini doğrulanamadı.")
    return sorted(
        (
            path
            for path in STORE.glob("*.zip")
            if re.fullmatch(r"(auto|safety|failed)_\d{8}_\d{12}_v" + VERSION + r"\.zip", path.name)
            and path.is_file()
            and plain(path)
            and path.with_suffix(".sha256").is_file()
            and plain(path.with_suffix(".sha256"))
        ),
        key=lambda path: path.name.split("_", 1)[1],
        reverse=True,
    )


def backup(kind="auto"):
    owned(ROOT, allow_repair=True)
    STORE.mkdir(exist_ok=True)
    require(plain(STORE), "Yedek dizini doğrulanamadı.")
    prefix = kind if (ROOT / "runtime/python.exe").is_file() else "partial"
    name = f"{prefix}_{datetime.now().astimezone():%Y%m%d_%H%M%S%f}_v{version(ROOT)}.zip"
    path = STORE / name
    with tempfile.TemporaryDirectory(dir=STORE) as folder:
        tmp = Path(folder) / "backup.zip"
        databases = set((ROOT / "data/database").glob("*.db"))
        sidecars = {Path(str(db) + suffix) for db in databases for suffix in ("-wal", "-shm", "-journal")}
        with ZipFile(tmp, "x", ZIP_DEFLATED, compresslevel=2) as z:
            for file in inventory(ROOT):
                if file in sidecars:
                    continue
                key = file.relative_to(ROOT).as_posix()
                if file not in databases:
                    z.write(file, key)
                    continue
                snapshot = Path(folder) / "snapshot.db"
                with (
                    closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as source,
                    closing(sqlite3.connect(snapshot)) as dest,
                ):
                    source.backup(dest)
                    require(dest.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                            f"{file.name}: SQLite bütünlüğü doğrulanamadı.")
                z.write(snapshot, key)
                snapshot.unlink()
        with ZipFile(tmp) as z:
            require(z.testzip() is None, "Yedek arşivi doğrulanamadı.")
        checksum = digest(tmp)
        tmp.rename(path)
        path.with_suffix(".sha256").write_text(checksum, encoding="ascii")
    print(paint("[OK]", OK), "Yedek:", path)
    return path


def rotate(kind):
    keep = 2 if kind == "auto" else 1
    for path in backups():
        if not path.name.startswith(kind + "_"):
            continue
        if not keep:
            path.unlink()
            path.with_suffix(".sha256").unlink()
        elif digest(path).encode() == path.with_suffix(".sha256").read_bytes().strip():
            keep -= 1


def maintenance_log(stage):
    try:
        STORE.mkdir(exist_ok=True)
        require(plain(STORE), "Yedek dizini doğrulanamadı.")
        log = STORE / "maintenance.log"
        if not os.path.lexists(log) or plain(log):
            with log.open("a", encoding="utf8") as stream:
                print(datetime.now().astimezone().isoformat(timespec="seconds"), stage, file=stream)
    except (OSError, RuntimeError):
        print("[UYARI] Bakım günlüğü yazılamadı.")


def recover_swap():
    previous = ROOT.with_name("EkstreTakip.previous")
    if previous.exists():
        owned(previous, allow_repair=True)
        require((previous / ".maintenance").is_file(), "Önceki kurulum korunuyor. Bakım kaydı eksik.")
        if ROOT.exists():
            owned(ROOT)
            require((ROOT / ".maintenance").is_file(), "Etkin kurulum korunuyor.")
            # Kesilen aday, doğrulanmış kurulum yerine kullanılmamalı.
            with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp:
                interrupted = Path(tmp) / "interrupted"
                ROOT.rename(interrupted)
                try:
                    previous.rename(ROOT)
                except BaseException:
                    interrupted.rename(ROOT)
                    raise
        else:
            previous.rename(ROOT)
    marker = ROOT / ".maintenance"
    if marker.is_file():
        owned(ROOT, allow_repair=True)
        marker.unlink()
        maintenance_log("Yarım kalan bakım kurtarıldı. v" + version(ROOT))
        print("Yarım kalan bakım kurtarıldı. Sürüm: v" + version(ROOT))
        start()
        return True
    return False


def extract(archive, target):
    require(
        archive.parent == STORE
        and plain(archive)
        and plain(archive.with_suffix(".sha256"))
        and digest(archive) == archive.with_suffix(".sha256").read_text().strip(),
        "Yedek bütünlüğü doğrulanamadı.",
    )
    target.mkdir()
    with ZipFile(archive) as z:
        require(
            sum(i.file_size for i in z.infolist()) < shutil.disk_usage(target).free,
            "Yeterli disk alanı yok.",
        )
        for item in z.infolist():
            parts = PurePosixPath(item.filename).parts
            require(
                parts
                and parts[0] in FILES
                and all(
                    p not in ("..", ".")
                    and not p.endswith((".", " "))
                    and not any(ch in p for ch in ":\\")
                    and not (
                        os.path.isreserved(p)
                        if hasattr(os.path, "isreserved")
                        else PureWindowsPath(p).is_reserved()
                    )
                    for p in parts
                ),
                "Yedek yolu güvenli değil.",
            )
            dest = target.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as source, dest.open("xb") as output:
                shutil.copyfileobj(source, output)
    owned(target)


def run(root, *args, credentials=None):
    subprocess.run(
        [root / "runtime/python.exe", "-B", "-m", *args],
        cwd=root,
        input=credentials,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if not sys.stdin or not sys.stdin.isatty()
        else 0,
        check=True,
    )


def tray(root, *args):
    subprocess.run([root / "EkstreTakip.exe", *args], cwd=root, check=True, timeout=45)


def start():
    subprocess.Popen([ROOT / "EkstreTakip.exe"], cwd=ROOT)


def validate(root):
    run(root, "app.windows.server", "validate")


def swap(candidate, check):
    """Aday ayrı klasörde açılır. Doğrulama hatasında eski dizin geri taşınır."""
    owned(ROOT, allow_repair=True)
    owned(candidate)
    previous = ROOT.with_name("EkstreTakip.previous")
    require(not previous.exists(), "Önceki bakım tamamlanmamış. Eski klasör korunuyor.")
    if (ROOT / ".maintenance").exists():
        (candidate / ".maintenance").touch(exist_ok=False)
    ROOT.rename(previous)
    try:
        candidate.rename(ROOT)
        try:
            check(ROOT)
            # Atomik taşıma, doğrulanmış kurulumu kalıcı kılar.
            previous.rename(candidate.parent / "retired")
        except BaseException:
            ROOT.rename(candidate)
            raise
    except BaseException:
        previous.rename(ROOT)
        raise


def apply_backup_swap(stage, kind):
    # Güncellemede yeni kurucuyu, geri yüklemede çalışan sürümü kullan.
    checker = stage if kind == "auto" else ROOT
    run(checker, "app.persistence.database_layout", str(stage))
    run(checker, "app.persistence.database_layout", str(ROOT))
    archive = backup(kind)
    maintenance_log(f"{kind} v{version(ROOT)} -> v{version(stage)} doğrulanıyor")
    try:
        if kind == "auto" and archive.name.startswith("auto_") and version(ROOT) != version(stage):
            swap(stage, lambda root: run(root, "app.windows.server", "validate-update", archive.name))
        else:
            swap(stage, validate)
    except BaseException as exc:
        maintenance_log(f"{kind} hata: {type(exc).__name__}")
        if archive.name.startswith(kind + "_"):
            failed = archive.with_name("failed_" + archive.name.split("_", 1)[1])
            try:
                archive.rename(failed)
                archive.with_suffix(".sha256").rename(failed.with_suffix(".sha256"))
                rotate("failed")
            except OSError:
                print("[UYARI] Başarısız işlem yedeği düzenlenemedi.")
        raise
    maintenance_log(f"{kind} v{version(ROOT)} doğrulandı")
    if archive.name.startswith(kind + "_"):
        try:
            rotate(kind)
        except OSError:
            print("[UYARI] Eski yedekler düzenlenemedi.")


@contextmanager
def exclusive():
    # Süreç beklenmedik şekilde sonlanırsa Windows kilidi geri alır.
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateMutexW.restype = ctypes.c_void_p
    api.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    name = "Local\\EkstreBakim-" + hashlib.sha256(str(ROOT).casefold().encode()).hexdigest()
    handle = api.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    require(handle, "Bakım kilidi oluşturulamadı.")
    try:
        require(error != 183, "Başka bir bakım işlemi devam ediyor.")
        yield
    finally:
        api.CloseHandle(ctypes.c_void_p(handle))


@contextmanager
def stopped(*, removing=False):
    if removing:
        identify(ROOT)
    else:
        owned(ROOT, allow_repair=True)
    marker = ROOT / ".maintenance"
    require(
        not os.path.lexists(marker) or (plain(marker) and marker.is_file()), "Bakım yolu geçersiz."
    )
    if not marker.exists():
        marker.touch(exist_ok=False)
    try:
        tray(ROOT, "--stop")
        for name in (".port", ".port.tmp"):
            (ROOT / name).unlink(missing_ok=True)
        if not removing:
            names = set(FILES) | {marker.name}
            require(
                all(p.name in names for p in ROOT.iterdir()),
                "Kurulum dizininde ek dosyalar var. Önce onları taşıyın.",
            )
            for _ in inventory(ROOT):
                pass
        yield
    finally:
        if ROOT.is_dir() and plain(ROOT):
            marker.unlink(missing_ok=True)
            if not removing and (ROOT / "EkstreTakip.exe").is_file():
                start()


def code_hashes(root):
    return {
        path.relative_to(root).as_posix(): digest(path)
        for name in CODE
        if os.path.lexists(root / name)
        for path in walk(root / name)
        if "__pycache__" not in path.relative_to(root).parts
    }


def original_hashes(current):
    # Önceki kurucuyu çalıştırmadan, gömülü ZIP içeriğini doğrula.
    tag = "v" + current
    print("Kurulu sürümün orijinal dosyaları kontrol ediliyor…")
    with installer(release_info(tag)) as path, ZipFile(path) as archive:
        require(
            archive.read("app/version.py").decode().strip() == f'VERSION = "{current}"',
            "Orijinal paketin sürümü uyuşmuyor.",
        )
        original = {}
        for item in archive.infolist():
            if not item.is_dir() and item.filename.split("/")[0] in CODE:
                with archive.open(item) as stream:
                    original[item.filename] = hashlib.file_digest(stream, "sha256").hexdigest()
        require(
            "EkstreTakip.exe" in original and "runtime/python.exe" in original,
            "Orijinal Windows paketi eksik.",
        )
        return original


def confirm_files(repair, missing, changed, extra):
    if repair and not (missing or changed):
        print(paint("Onarım gerekmiyor.", OK))
        return None
    print(paint("İşlem öncesinde otomatik yedek alınacak. Yerel ek dosyalar korunacak."))
    if repair:
        if missing:
            print(paint("1  Eksik dosyaları geri getir • Değişiklikleri koru", OK))
        if changed:
            print(paint("2  Tüm uygulama dosyalarını orijinal haline getir", WARN))
        print("0  İptal")
        choice = input(paint("Seçiminiz > ", WARN)).strip()
        if choice == "1" and missing:
            return extra | changed
        if choice != "2" or not changed:
            return None
    if changed:
        print(paint("DİKKAT • Değiştirilmiş dosyalardaki kişisel düzenlemeler kaybolacak.", ERROR))
        if input(paint("Devam etmek için ONAYLA yazın > ", WARN)).strip() != "ONAYLA":
            return None
    elif input(paint("Güncelleme başlatılsın mı? [e/H] ", WARN)).strip().casefold() != "e":
        return None
    return extra


def plan_files(source, local=None):
    current = version(ROOT)
    repair = current == version(source)
    original = code_hashes(source) if repair else original_hashes(current)
    if local is None:
        local = code_hashes(ROOT)
    missing = original.keys() - local.keys()
    changed = {name for name in original.keys() & local.keys() if local[name] != original[name]}
    extra = local.keys() - original.keys()
    print(paint("Dosya bütünlüğü • SHA-256"))
    print("Kontrol edilen :", len(original))
    print(paint(f"Sağlam         : {len(original) - len(changed) - len(missing)}", OK))
    for label, files, color in (
        ("Eksik", missing, ERROR),
        ("Değiştirilmiş", changed, WARN),
        ("Yerel ek dosyalar", extra, 36),
    ):
        print(paint(f"{label}: {len(files)}", color if files else OK))
        for name in sorted(files)[:10]:
            print("  ", repr(name))
    for name in extra:
        dest = source / name
        require(
            not dest.exists() and not any(parent.is_file() for parent in dest.parents),
            f"Yerel dosya yeni sürümle çakışıyor: {name!r}. Dosyayı taşıyıp tekrar deneyin.",
        )
    return confirm_files(repair, missing, changed, extra)


def install(source, *, wizard=False, options=()):
    require(sys.platform == "win32" and sys.maxsize > 2**32, "64 bit Windows gerekiyor.")
    old = ROOT.with_name("EkstreTakip.previous")
    require(not old.exists(), "Önceki kurulum klasörü mevcut. Veriler korunuyor: " + str(old))
    upgrading = ROOT.exists()
    require(not (upgrading and wizard), "Mevcut kurulum bulundu. Kurucuyu yeniden açın.")
    require(set(options) <= {"--no-desktop", "--no-startup"}, "Geçersiz kurulum seçeneği.")
    if upgrading:
        owned(ROOT, allow_repair=True)
        require(
            tuple(map(int, version(source).split(".")))
            >= tuple(map(int, version(ROOT).split("."))),
            "Eski sürümün kurulması engellendi. Yedekten geri yüklemeyi kullanın.",
        )
        print("Mevcut sürüm:", paint("v" + version(ROOT)))
        local = code_hashes(ROOT)
        repair = version(source) == version(ROOT)
        keep = plan_files(source, local)
        if keep is None:
            return
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp:
        stage = Path(tmp) / "new"
        stage.mkdir()
        for name in CODE:
            if (source / name).is_dir():
                shutil.copytree(source / name, stage / name)
            else:
                shutil.copy2(source / name, stage / name)
        (stage / ".ekstre").write_text(MAGIC)
        if upgrading:
            run(stage, "app.core.defaults")
            with stopped():
                require(
                    code_hashes(ROOT) == local,
                    "Dosyalar kontrol sonrasında değişti. Lütfen yeniden deneyin.",
                )
                for name in sorted(keep):
                    destination = stage / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / name, destination)
                shutil.copytree(ROOT / "data", stage / "data")
                shutil.copy2(ROOT / ".env", stage / ".env")
                apply_backup_swap(stage, "auto")
                tray(ROOT, "--refresh")
        else:
            print(paint("\n[1/3] PDF ve OCR bileşenleri kontrol ediliyor"))
            run(stage, "app.windows.server", "dependencies")
            shutil.copy2(source / ".env.example", stage / ".env")
            print(paint("\n[2/3] Yönetici hesabı"))
            if wizard:
                # Aktarım yalnızca anonim boru üzerinden yapılır.
                run(stage, "app.setup", "--wizard", credentials=sys.stdin.buffer.read(8192))
            else:
                run(stage, "app.setup")
            print(paint("\n[3/3] Son kontroller ve kısayollar"))
            validate(stage)
            stage.rename(ROOT)
            try:
                tray(ROOT, "--register", *options)
            except Exception:
                tray(ROOT, "--unregister")
                ROOT.rename(stage)
                raise
            if wizard:
                return
            start()
    action = "Kurulum" if not upgrading else "Onarım" if repair else "Güncelleme"
    print(paint(f"\n{action} tamamlandı. Tarayıcınız açılıyor.", OK))


def restore(path):
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp:
        stage = Path(tmp) / "restore"
        extract(path, stage)
        with stopped():
            # Güncelleme öncesi teknik kayıtlar eski yedeğin günlüklerinden daha günceldir.
            logs = ROOT / "data/logs"
            if logs.exists():
                archived = stage / "data/logs"
                if archived.exists():
                    archived.rename(Path(tmp) / "backup-logs")
                shutil.copytree(logs, archived)
            apply_backup_swap(stage, "safety")
            tray(ROOT, "--refresh")
    print(paint("Geri yükleme tamamlandı.", OK))


def removal_targets():
    identify(ROOT)
    data = ROOT / "data"
    db = data / "database"
    folders = (ROOT / "app", ROOT / "runtime", data / "uploads", data / "locks")
    for path in (data, db, *folders):
        if os.path.lexists(path):
            require(plain(path) and path.is_dir(), "Kaldırma dizini doğrulanamadı: " + str(path))
    targets = []
    for path in folders:
        if path.exists():
            for file in walk(path):
                if path == ROOT / "app":
                    require(
                        file.suffix.lower() not in (".pdf", ".db", ".sqlite", ".sqlite3")
                        and not {".env", ".git", "uploads"}.intersection(
                            file.relative_to(path).parts
                        ),
                        "app içinde kullanıcı verisi bulundu. Önce dosyaları koruyun.",
                    )
            targets.append(path)
    files = [ROOT / ".env"]
    if db.exists():
        files.extend(
            p
            for p in db.iterdir()
            if re.fullmatch(r"(kredi_ekstre|account_\d+)\.db(-wal|-shm|-journal)?", p.name)
        )
    for path in files:
        if os.path.lexists(path):
            require(plain(path) and path.is_file(), "Kaldırma dosyası doğrulanamadı: " + str(path))
            targets.append(path)
    return targets


def uninstall():
    removal_targets()
    print(paint("Uygulama, hesaplar, ayarlar ve PDF dosyaları kalıcı olarak silinecek.", ERROR))
    print("Yalnızca standart kurulum ve veri yolları temizlenecek:", ROOT)
    print("Özel veri yolları kullanıyorsanız bu konumları ayrıca kontrol edin.")
    print("Mevcut yedekler korunacak:", STORE)
    if input(paint("Kaldırmak için KALDIR yazın > ", WARN)).strip() != "KALDIR":
        print(paint("Kaldırma iptal edildi.", WARN))
        return False
    with stopped(removing=True):
        targets = removal_targets()
        for path in targets:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        tray(ROOT, "--unregister")
        (ROOT / "EkstreTakip.exe").unlink()
        (ROOT / ".ekstre").unlink()
    for path in (ROOT / "data/database", ROOT / "data", ROOT):
        if path.is_dir() and plain(path) and not any(path.iterdir()):
            path.rmdir()
    print(paint("Uygulama kaldırıldı.", OK))
    if ROOT.exists():
        print("Uygulamaya ait olduğu doğrulanamayan dosyalar korundu:", ROOT)
    return True


def github(endpoint, binary=False):
    req = Request(
        API + endpoint,
        headers={
            "User-Agent": "EkstreTakip-Windows",
            "Accept": "application/octet-stream" if binary else "application/vnd.github+json",
        },
    )
    token = os.getenv("EKSTRE_GITHUB_TOKEN")
    if token:
        req.add_unredirected_header("Authorization", "Bearer " + token)
    return urlopen(req, timeout=60 if binary else RELEASE_TIMEOUT)


def release_http_error(error):
    if error.code == 429 or (
        error.code == 403 and (error.headers or {}).get("X-RateLimit-Remaining") == "0"
    ):
        return "GitHub API istek sınırına ulaşıldı. Daha sonra tekrar deneyin.", False
    if error.code in (401, 403):
        return f"GitHub sürüm bilgisine erişim reddedildi (HTTP {error.code}).", False
    if error.code == 404:
        return "GitHub sürüm kaydı bulunamadı (HTTP 404).", False
    if error.code in (408, 500, 502, 503, 504):
        return f"GitHub geçici olarak yanıt veremiyor (HTTP {error.code}).", True
    return f"GitHub sürüm sorgusu başarısız oldu (HTTP {error.code}).", False


def release_error(error):
    if isinstance(error, HTTPError):
        return release_http_error(error)
    cause = error.reason if isinstance(error, URLError) else error
    if isinstance(cause, TimeoutError):
        return f"GitHub sorgusu zaman aşımına uğradı ({RELEASE_TIMEOUT} saniye).", True
    if isinstance(cause, socket.gaierror):
        return "GitHub adresi çözülemedi. DNS ayarlarını kontrol edin.", True
    if isinstance(cause, ssl.SSLCertVerificationError):
        return (
            "GitHub TLS sertifikası doğrulanamadı. Sistem saatini ve sertifikaları kontrol edin.",
            False,
        )
    if isinstance(cause, ssl.SSLError):
        return "GitHub ile güvenli TLS bağlantısı kurulamadı.", False
    if isinstance(cause, (ConnectionError, HTTPException)):
        return "GitHub bağlantısı kurulamadı veya kesildi.", True
    return "GitHub'a ulaşılamadı. Ağ bağlantısını kontrol edin.", True


def fetch_release(endpoint):
    # Windows'ta soket zaman aşımı DNS beklemesini sınırlamaz.
    response = Future()

    def read():
        try:
            with github(endpoint) as result:
                data = result.read(1024**2)
        except (OSError, HTTPException, ValueError, RuntimeError) as exc:
            response.set_exception(exc)
        else:
            response.set_result(data)

    Thread(target=read, daemon=True).start()
    return response.result(timeout=RELEASE_TIMEOUT)


def release_info(expected=None):
    endpoint = "/releases/tags/" + expected if expected else "/releases/latest"
    for attempt in range(2):
        try:
            release = json.loads(fetch_release(endpoint))
            break
        except (OSError, HTTPException) as error:
            message, retry = release_error(error)
            if attempt or not retry:
                raise RuntimeError(message) from None
            print(paint(message + " Yeniden deneniyor (2/2)…", WARN), flush=True)
    tag = release["tag_name"]
    require(
        re.fullmatch("v" + VERSION, tag) and not release["draft"] and not release["prerelease"],
        "Kararlı sürüm bilgisi alınamadı.",
    )
    require(not expected or tag == expected, "Kurulu sürüme ait paket bulunamadı.")
    return release


@contextmanager
def installer(release):
    asset = next((item for item in release["assets"] if item["name"] == ASSET), None)
    require(
        asset
        and re.fullmatch("sha256:[a-f0-9]{64}", asset.get("digest") or "")
        and 0 < asset["size"] < 512 * 1024**2,
        "Doğrulanabilir Windows paketi bulunamadı.",
    )
    print("Windows paketi indiriliyor…")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / ASSET
        with (
            github("/releases/assets/" + str(int(asset["id"])), True) as response,
            target.open("xb") as out,
        ):
            while data := response.read(1024**2):
                require(out.tell() + len(data) <= asset["size"], "Paket boyutu uyuşmuyor.")
                out.write(data)
        require(
            target.stat().st_size == asset["size"]
            and "sha256:" + digest(target) == asset["digest"],
            "Kurulum dosyası doğrulanamadı.",
        )
        yield target


def _restore_menu():
    items = backups()
    if not items:
        print(paint("Yedek yok.", WARN))
        return
    for i, path in enumerate(items, 1):
        label = {"safety": "Son geri yüklemeyi geri al", "failed": "Başarısız işlem öncesi"}
        print(i, path.name, label.get(path.name.split("_", 1)[0], ""))
    selection = input("Yedek numarası (0 ile geri dön) > ").strip()
    if (selection in [str(i) for i in range(1, len(items) + 1)]) and (
        input("Sonraki değişiklikler kaybolacak. ONAYLA yazın > ").strip() == "ONAYLA"
    ):
        with exclusive():
            restore(items[int(selection) - 1])


def _version_label():
    try:
        label = (
            "v" + version(ROOT)
            if plain(ROOT / "app") and plain(ROOT / "app/version.py")
            else "Bilinmiyor"
        )
    except (OSError, UnicodeError, RuntimeError):
        label = "Bilinmiyor"
    return label


def version_status():
    current = _version_label()
    print("Mevcut sürüm  :", paint(current))
    try:
        release = release_info()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        message = str(exc) if isinstance(exc, RuntimeError) else "GitHub sürüm bilgisi geçersiz."
        print("Güncel sürüm  :", paint("Bilinmiyor", ERROR))
        print(paint(message, ERROR))
        return None, "Yeniden dene"
    tag = release["tag_name"]
    print("Güncel sürüm  :", paint(tag, OK))
    if current == "Bilinmiyor":
        print(paint("Kurulu sürüm doğrulanamadı.", WARN))
        return None, "Sürümü yeniden kontrol et"
    if current == tag:
        print(paint("Uygulama güncel", OK))
        return release, "Uygulamayı onar"
    if tuple(map(int, current[1:].split("."))) > tuple(map(int, tag[1:].split("."))):
        print(paint("Kurulu sürüm daha yeni", WARN))
        return None, "Sürümü yeniden kontrol et"
    print(paint("Yeni güncelleme mevcut", WARN))
    return release, "GitHub'dan güncelle"


def menu_action(choice, release):
    if choice == "1":
        if release:
            owned(ROOT, allow_repair=True)
            with installer(release) as target:
                subprocess.run([target], cwd=target.parent, check=True)
    elif choice == "2":
        _restore_menu()
    elif choice == "3":
        owned(ROOT)
        run(ROOT, "app.windows.server", "health")
    elif choice == "4":
        with exclusive():
            return uninstall()
    else:
        print(paint("Geçersiz seçim. 0 ile 4 arasında bir numara girin.", WARN))
    return False


def menu():
    while True:
        print(paint("\nEkstre Takip • Bakım"))
        print("-" * 44)
        release, action = version_status()
        items = backups()
        print("Son yedek     :", items[0].name if items else "Yok")
        print("-" * 44)
        print(paint("1  " + action, 36 if release else WARN))
        print(paint(2), " Yedekten geri yükle")
        print(paint(3), " Sistem kontrolü")
        print("-" * 44)
        print(paint("4  Uygulamayı kaldır", ERROR))
        print("0  Çıkış")
        choice = input(paint("Seçiminiz > ", WARN)).strip()
        if choice == "0":
            return
        try:
            if menu_action(choice, release):
                return
        except RuntimeError as exc:
            print(paint(str(exc), ERROR))
        except (OSError, subprocess.CalledProcessError, BadZipFile, KeyError, ValueError) as exc:
            print(
                paint(
                    f"İşlem tamamlanamadı ({type(exc).__name__}). Paket, bağlantı ve dosya izinlerini kontrol edin.",
                    ERROR,
                )
            )


def _run_mode(mode):
    if mode == "verify":
        with ZipFile("EkstreTakip.exe") as embedded:
            for name, path in (
                ("manage.py", "app/windows/manage.py"),
                ("console_style.py", "app/core/console_style.py"),
            ):
                require(
                    embedded.read(name) == Path(path).read_bytes(), "Gömülü bakım paketi uyuşmuyor."
                )
            require(embedded.testzip() is None, "Gömülü bakım paketi bozuk.")
        print(paint("Gömülü bakım paketi doğrulandı.", OK))
        run(Path.cwd(), "app.windows.server", "dependencies")
    elif mode in ("install", "install-wizard"):
        with exclusive():
            if recover_swap():
                return
            install(Path.cwd(), wizard=mode == "install-wizard", options=sys.argv[2:])
    elif mode == "menu":
        with exclusive():
            recover_swap()
        identify(ROOT)
        menu()
    elif mode == "check":
        owned(ROOT, allow_repair=True)
        version_status()
    elif mode == "uninstall":
        with exclusive():
            uninstall()


def main():
    mode = sys.argv[1]
    try:
        _run_mode(mode)
        return 0
    except HTTPError as error:
        print(
            paint(
                f"GitHub HTTP {error.code}. Erişiminizi kontrol edin veya yeni Windows kurucusunu elle çalıştırın.",
                ERROR,
            )
        )
    except (KeyboardInterrupt, EOFError):
        print(paint("İşlem iptal edildi.", WARN))
    except Exception as error:  # noqa: BLE001 - Yönetim komutu dış hatalarda ayrıntıları gizler.
        print(
            paint("İşlem durdu:", ERROR),
            str(error) if type(error) is RuntimeError else type(error).__name__,
        )
        if mode == "menu" and sys.stdin.isatty():
            input("Kapatmak için Enter tuşuna basın.")
    finally:
        if mode in ("uninstall", "check") and sys.stdin.isatty():
            input("Kapatmak için Enter tuşuna basın.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
