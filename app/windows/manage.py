"""Kurulum, yerel yedekler ve bakım. Yüklü uygulamadan bağımsız standart Python ile çalışır."""

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from app.core.console_style import ERROR, OK, WARN, paint
else:  # Bakım penceresi, kurulu dizinden bağımsız geçici kopyayı çalıştırır.
    from console_style import ERROR, OK, WARN, paint

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EkstreTakip"
STORE = ROOT.with_name("EkstreTakip-Backups")
MAGIC = "wisekiller/ekstre-takip:windows:1"
ASSET = "Ekstre-Takip-Kurulum.exe"
API = "https://api.github.com/repos/wisekiller/esktre-takip"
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


def owned(root):
    identify(root)
    for name in FILES:
        path = root / name
        require(path.exists() and plain(path), "Kurulum eksik veya bağlantı içeriyor: " + name)
    require((root / "runtime/python.exe").is_file(), "Python çalışma ortamı bulunamadı.")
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
            for path in STORE.glob("auto_*.zip")
            if re.fullmatch(r"auto_\d{8}_\d{12}_v" + VERSION + r"\.zip", path.name)
            and path.is_file()
            and plain(path)
            and path.with_suffix(".sha256").is_file()
            and plain(path.with_suffix(".sha256"))
        ),
        reverse=True,
    )


def backup():
    owned(ROOT)
    STORE.mkdir(exist_ok=True)
    require(plain(STORE), "Yedek dizini doğrulanamadı.")
    name = f"auto_{datetime.now().astimezone():%Y%m%d_%H%M%S%f}_v{version(ROOT)}.zip"
    path = STORE / name
    with tempfile.TemporaryDirectory(dir=STORE) as folder:
        tmp = Path(folder) / "backup.zip"
        with ZipFile(tmp, "x", ZIP_DEFLATED, compresslevel=2) as z:
            for file in inventory(ROOT):
                z.write(file, file.relative_to(ROOT).as_posix())
        with ZipFile(tmp) as z:
            require(z.testzip() is None, "Yedek arşivi doğrulanamadı.")
        checksum = digest(tmp)
        tmp.rename(path)
        path.with_suffix(".sha256").write_text(checksum, encoding="ascii")
    for old in backups()[2:]:
        old.unlink()
        old.with_suffix(".sha256").unlink()
    print(paint("[OK]", OK), "Yedek:", path)
    return path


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


def run(root, *args):
    subprocess.run([root / "runtime/python.exe", "-B", "-m", *args], cwd=root, check=True)


def tray(root, arg):
    subprocess.run([root / "EkstreTakip.exe", arg], cwd=root, check=True, timeout=45)


def start():
    subprocess.Popen([ROOT / "EkstreTakip.exe"], cwd=ROOT)


def validate(root):
    run(root, "app.windows.server", "validate")


def swap(candidate, check):
    """Aday ayrı klasörde açılır. Doğrulama hatasında eski dizin geri taşınır."""
    owned(ROOT)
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
        except BaseException:
            ROOT.rename(candidate)
            raise
    except BaseException:
        previous.rename(ROOT)
        raise
    shutil.rmtree(previous)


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
        owned(ROOT)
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


def install(source):
    require(sys.platform == "win32" and sys.maxsize > 2**32, "64 bit Windows gerekiyor.")
    old = ROOT.with_name("EkstreTakip.previous")
    require(not old.exists(), "Önceki kurulum klasörü mevcut. Veriler korunuyor: " + str(old))
    upgrading = ROOT.exists()
    if upgrading:
        owned(ROOT)
        require(
            tuple(map(int, version(source).split(".")))
            >= tuple(map(int, version(ROOT).split("."))),
            "Eski sürümün kurulması engellendi. Yedekten geri yüklemeyi kullanın.",
        )
        print("Mevcut sürüm:", paint("v" + version(ROOT)))
        if input(paint("Yedek alıp kurmak için ONAYLA yazın > ", WARN)).strip() != "ONAYLA":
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
                backup()
                shutil.copytree(ROOT / "data", stage / "data")
                shutil.copy2(ROOT / ".env", stage / ".env")
                swap(stage, validate)
                tray(ROOT, "--refresh")
        else:
            print(paint("\n[1/3] PDF ve OCR bileşenleri kontrol ediliyor"))
            run(stage, "app.windows.server", "dependencies")
            shutil.copy2(source / ".env.example", stage / ".env")
            print(paint("\n[2/3] Yönetici hesabı"))
            run(stage, "app.setup")
            print(paint("\n[3/3] Son kontroller ve kısayollar"))
            validate(stage)
            stage.rename(ROOT)
            try:
                tray(ROOT, "--register")
            except Exception:
                tray(ROOT, "--unregister")
                ROOT.rename(stage)
                raise
            start()
    action = "Güncelleme" if upgrading else "Kurulum"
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
            swap(stage, validate)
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
    return urlopen(req, timeout=60)


def update(download):
    with github("/releases/latest") as result:
        release = json.loads(result.read(1024**2))
    tag = release["tag_name"]
    require(
        re.fullmatch("v" + VERSION, tag) and not release["draft"] and not release["prerelease"],
        "Kararlı sürüm bilgisi alınamadı.",
    )
    current = version(ROOT)
    print("Mevcut sürüm  :", paint("v" + current))
    print("Güncel sürüm  :", paint(tag, OK))
    if not download or tuple(map(int, tag[1:].split("."))) <= tuple(map(int, current.split("."))):
        return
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
        subprocess.run([target], cwd=tmp, check=True)


def _restore_menu():
    items = backups()
    if not items:
        print(paint("Yedek yok.", WARN))
        return
    for i, path in enumerate(items, 1):
        print(i, path.name)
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


def menu():
    while True:
        label = _version_label()
        print(paint("\nEkstre Takip • Bakım   " + label))
        print("-" * 44)
        for number, title in enumerate(
            (
                "Güncellemeleri kontrol et",
                "GitHub'dan güncelle",
                "Yedekten geri yükle",
                "Sistem kontrolü",
            ),
            1,
        ):
            print(paint(number), title, sep="  ")
        print("-" * 44)
        print(paint("5  Uygulamayı kaldır", ERROR))
        print(paint(0), "Çıkış", sep="  ")
        print("-" * 44)
        choice = input(paint("Seçiminiz > ", WARN)).strip()
        if choice == "0":
            return
        print("-" * 44)
        if choice in ("1", "2", "3", "4"):
            owned(ROOT)
        if choice in ("1", "2"):
            update(choice == "2")
        elif choice == "3":
            _restore_menu()
        elif choice == "4":
            run(ROOT, "app.windows.server", "health")
        elif choice == "5":
            with exclusive():
                if uninstall():
                    return
        else:
            print(paint("Geçersiz seçim. 0 ile 5 arasında bir numara girin.", WARN))


def _run_mode(mode):
    if mode == "verify":
        run(Path.cwd(), "app.windows.server", "dependencies")
    elif mode == "install":
        with exclusive():
            install(Path.cwd())
    elif mode == "menu":
        identify(ROOT)
        menu()
    elif mode == "check":
        owned(ROOT)
        update(False)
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
