#!/bin/bash
# Tek dosya olarak kurulabilir. Kurtarma sırasında app/ ve .venv eksik olabilir.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd -P -- "$(dirname -- "$0")"
if (( EUID != 0 )); then echo 'Bakım için root hesabı gerekiyor.' >&2; exit 1; fi
# stdin menüye ayrılmıştır. Bakım kodu değişen uygulama dizininden yüklenmez.
exec /usr/bin/python3 -I -B /dev/fd/3 "$@" 3<<'PYTHON'
import ast
from contextlib import closing
from datetime import datetime
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import socket
import ssl
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, HTTPRedirectHandler, build_opener
from uuid import uuid4

ROOT = Path.cwd()
STORE = ROOT.parent / (ROOT.name + "-backups")
STATE = ROOT / ".ekstre-maintenance"
UNIT = Path("/etc/systemd/system/ekstre.service")
PY = ROOT / ".venv/bin/python"
ENVIRONMENTS = {"ekstre.service": ".venv", "kredi-ekstre.service": "venv"}
API = "https://api.github.com/repositories/1502371158"
RELEASE_TIMEOUT = 10
NGINX_SITE = Path("/etc/nginx/conf.d/ekstre-takip.conf")
MOUNTINFO = Path("/proc/self/mountinfo") if sys.platform=="linux" else None
CODE = ("app", "update.sh")
RELEASE_FILES = (*CODE, "install.sh", "README.md", ".env.example", ".gitignore", ".gitattributes")
RESERVE = 64 * 1024**2
VERSION_RE = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
BACKUP_RE = rf"(auto|manual|safety|failed)_v({VERSION_RE}|unknown)_\d{{8}}_\d{{6}}_[a-f0-9]{{8}}\.tar\.gz"
SQLITE_SUFFIXES = ("-wal", "-shm", "-journal")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def trusted(path, private=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise RuntimeError(f"Gerekli dosya veya dizin bulunamadı: {path.name}") from None
    require(not path.is_symlink() and info.st_uid == 0 and not info.st_mode & (0o077 if private else 0o022),
            f"Sahiplik veya izin uygun değil: {path.name}")


def space(path, needed):
    require(shutil.disk_usage(path).free >= needed + RESERVE,
            f"Yeterli disk alanı yok. En az {(needed+RESERVE)//1024**2+1} MiB boş alan gerekli.")


def sync():
    os.sync()


def write_file(path, data, mode=0o600):
    # Aynı dosya sisteminde atomik değişim, işlem günlüğü için kalıcı yazma.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data.encode("utf8"))
        tmp.flush()
        os.fsync(tmp.fileno())
    name = Path(tmp.name)
    name.chmod(mode)
    name.replace(path)
    if os.name == "posix":
        with_parent = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(with_parent)
        finally:
            os.close(with_parent)


def command(*args, capture=False, timeout=120):
    result = subprocess.run(args, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None, text=True)
    return result.stdout.strip() if capture else None


def select_installation(name):
    global UNIT, PY
    require(name in ENVIRONMENTS, "Bilinmeyen bakım servisi.")
    UNIT = UNIT.with_name(name)
    PY = ROOT / ENVIRONMENTS[name] / "bin/python"


def detect_installation():
    matches = []
    for name in ENVIRONMENTS:
        unit = UNIT.with_name(name)
        if not unit.is_file():
            continue
        raw = command("systemctl", "show", "-p", "WorkingDirectory,User,FragmentPath,ExecStart",
                      name, capture=True)
        props = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        if props.get("WorkingDirectory") == str(ROOT):
            matches.append((name, props))
    require(len(matches) == 1,
            "Bu dizin için tek bir ekstre.service veya kredi-ekstre.service bulunmalı.")
    name, props = matches[0]
    select_installation(name)
    require(props.get("FragmentPath") == str(UNIT) and props.get("User") in ("", "root"),
            f"{name} servis dosyası veya kullanıcısı doğrulanamadı.")
    exe = re.match(r"\{\s*path=([^ ;]+)", props.get("ExecStart", ""))
    require(exe and Path(exe[1]) in (PY, PY.with_name("uvicorn")),
            f"{name} için beklenen Python ortamı: {PY.parents[1]}")


def require_runtime(*, repair=False):
    require(PY.is_file(), f"Python bulunamadı: {PY}")
    for path in (ROOT/"app",ROOT/".env",PY.parents[1]):
        trusted(path)
    if not repair or requirements(ROOT).exists():
        trusted(requirements(ROOT))


def service(action):
    if action in ("active","state"):
        state = command("systemctl", "show", "-p", "ActiveState", "--value", UNIT.name, capture=True)
        if action=="state":
            return state
        require(state in ("active", "inactive", "failed"), "Servis durum değiştiriyor. Tekrar deneyin.")
        return state == "active"
    command("systemctl", action, UNIT.name)


def guard():
    # Yeniden açılışta yarım taşınmış dosyalarla servis başlamasın.
    folder = UNIT.with_name(UNIT.name + ".d")
    folder.mkdir(exist_ok=True, mode=0o755)
    trusted(folder)
    path = folder / "90-ekstre-maintenance.conf"
    contents = f"[Unit]\nConditionPathExists=!{STATE}/blocked\n"
    if path.exists():
        require(path.read_text() == contents, "Servis bakım kuralını kontrol edin.")
    else:
        write_file(path, contents, 0o644)
    command("systemctl", "daemon-reload")


def version(directory):
    path = directory / "app/version.py"
    if not path.exists():
        return "unknown"
    match = re.fullmatch(r'VERSION\s*=\s*["\'](' + VERSION_RE + r')["\']', path.read_text().strip())
    require(match, "Geçersiz uygulama sürümü.")
    return match[1]


def layout(reference=None):
    # .env bir kabuk betiği değildir. Uygulamanın gerçek yol çözümlemesini kullan.
    if reference is not None:
        # Yerel modüller eksikse aynı sürümün doğrulanmış kodunu ve gerçek kurulum kökünü kullan.
        raw = command(PY, "-I", "-B", "-c", """
import json, sys
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy.engine import make_url
root = Path(sys.argv[1])
load_dotenv(root/".env", override=False)
sys.path.insert(0,sys.argv[2])
from app.core.config import SETTINGS
from app.persistence.database_layout import account_database_path
url=make_url(SETTINGS.database_url)
if url.get_backend_name()!="sqlite" or url.database in (None, "", ":memory:"):
    raise ValueError()
main=root/url.database
print(json.dumps([str(p) for p in (main,account_database_path(main,0).parent,
     root/SETTINGS.uploads_dir,root/SETTINGS.locks_dir)]))
""", ROOT, reference, capture=True)
    else:
        raw = command(PY, "-B", "-c", """
import json
from app.core.config import SETTINGS, PROJECT_ROOT
from app.persistence.database import account_database_path, engine, main_database_path
if engine.url.get_backend_name() != "sqlite" or engine.url.database in (None, "", ":memory:"):
    raise ValueError()
main=main_database_path(engine)
print(json.dumps([str(p) for p in (main,account_database_path(main,0).parent,
     PROJECT_ROOT/SETTINGS.uploads_dir,PROJECT_ROOT/SETTINGS.locks_dir)]))
""", capture=True)
    return tuple(Path(p) for p in json.loads(raw))


def databases(paths):
    main, accounts, _, _ = paths
    require(main.is_file() and not main.is_symlink(), "Ana veritabanı bulunamadı.")
    return [main] + sorted(p for p in accounts.glob("account_*.db")
                           if re.fullmatch(r"account_\d+\.db", p.name) and p != main)


def database_check(path, busy_only=False):
    require(not path.is_symlink() and path.stat().st_size > 0, "Veritabanı eksik veya boş.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        if busy_only:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='backgroundjob'").fetchone():
                return False
            return bool(db.execute("SELECT 1 FROM backgroundjob WHERE status IN ('running','cancelling') LIMIT 1").fetchone())
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                and not db.execute("PRAGMA foreign_key_check").fetchone(), "SQLite bütünlüğü doğrulanamadı.")


def mapping(paths):
    main, accounts, uploads, locks = paths
    data = ROOT / "data"
    result = {name: ROOT/name for name in (*CODE, ".env", "data")}
    result["unit"] = UNIT
    # Arşiv isimleri sabittir. Geri yükleme hedefleri yalnız yerel ayarlardan gelir.
    for path in paths:
        require(path.is_absolute() and path == path.resolve() and ".." not in path.parts,
                "Veri yolu simgesel bağlantı veya göreli bileşen içeriyor.")
        require(not any(path.is_relative_to(root) for root in
                    (ROOT/".venv", ROOT/"venv", ROOT/".git", ROOT/"app", STATE, STORE, UNIT.parent)),
                "Veri ve bakım yolları çakışıyor.")
    require(not locks.is_relative_to(uploads) and not uploads.is_relative_to(locks)
            and data not in (uploads, locks), "Belge ve kilit dizinleri ayrı olmalı.")
    for name, path in (("uploads", uploads), ("locks", locks)):
        if not path.is_relative_to(data):
            require(len(path.parts) >= 4 and path.parts[1] not in ("etc","usr","sys","dev","proc","boot","run")
                    and path.name not in ("bin","etc","lib","system","sbin")
                    and not ROOT.is_relative_to(path) and not STORE.is_relative_to(path)
                    and not path.is_relative_to(STORE) and not path.is_relative_to(STATE),
                    "Özel veri klasörü uygulamaya ayrılmış bir alt dizin olmalı.")
            result[name] = path
    for db in databases(paths):
        if not any(db.is_relative_to(p) for p in (data, uploads, locks)):
            key = "main.db" if db == main else db.name
            result[key] = db
            for suffix in SQLITE_SUFFIXES:
                result[key+suffix] = Path(str(db)+suffix)
    for path in result.values():
        if os.name == "posix":
            trusted(path.parent)
        require(not path.is_symlink() and path.resolve() == path and not path.is_mount()
                and not any(path != p and path.is_relative_to(p) for p in result.values()),
                "İç içe, bağlı veya simgesel veri dizini otomatik değiştirilemez.")
    require(len(result) == len(set(result.values())), "Veri yolları çakışıyor.")
    return result


def inventory(targets, locks):
    def walk(path, name):
        require(not path.is_symlink(), "Yedek kaynağında simgesel bağlantı var.")
        if path.is_dir():
            require(not path.is_mount(), "Bağlı alt dizin için ayrı bir yedek gerekiyor.")
            yield name, path
            for entry in sorted(path.iterdir()):
                if entry.is_relative_to(ROOT/"app") and (entry.name == "__pycache__" or entry.suffix == ".pyc"):
                    continue
                if entry.is_relative_to(locks) and entry.suffix == ".lock":
                    continue
                yield from walk(entry, name+"/"+entry.name)
        else:
            require(path.is_file(), "Desteklenmeyen dosya türü.")
            yield name, path
    for name, path in targets.items():
        if path.exists():
            yield from walk(path, name)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(path, dest, *, release=False):
    """Bağlantı, aygıt, dizin dışına çıkış ve çakışan adları reddet."""
    seen, prefix, total = set(), None, 0
    available = shutil.disk_usage(dest).free - RESERVE
    if release:
        available = min(available, 256*1024**2)
    with tarfile.open(path, "r:gz") as archive:
        for entry in archive:
            name = entry.name
            parts = PurePosixPath(name).parts
            require(parts and not name.startswith("/") and ".." not in parts and "\\" not in name
                    and ":" not in name and (entry.isdir() or entry.isreg()) and not entry.sparse,
                    "Güvensiz arşiv girdisi.")
            if release:
                prefix = prefix or parts[0]
                require(prefix == parts[0], "Birden fazla paket kökü.")
                parts = parts[1:]
                if not parts and entry.isdir():
                    continue
                if parts == ("LICENSE",) and entry.isreg():
                    parts = ("app", "LICENSE")
                require(parts and parts[0] in RELEASE_FILES, "Pakette beklenmeyen dosya.")
            target = dest.joinpath(*parts)
            require(target not in seen and len(seen)<500000, "Tekrarlanan veya fazla arşiv girdisi.")
            seen.add(target)
            total += entry.size
            require(0 <= entry.size and total <= available, "Arşivi açmak için alan yetersiz.")
            if entry.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out, 1024**2)
                if not release:
                    os.utime(target,(entry.mtime,entry.mtime))
                if parts in (("install.sh",),("update.sh",)):
                    target.chmod(0o700)
                elif parts == ("unit",):
                    target.chmod(0o644)


def requirements(folder):
    return folder/"app/requirements.txt"


def check_code(folder, release=False):
    require(requirements(folder).is_file(), "Paket eksik: requirements.txt")
    for name in ("app/main.py","app/doctor.py","update.sh"):
        require((folder/name).is_file(), f"Paket eksik: {name}")
    if release:
        for name in ("app/defaults/settings.json", "app/core/defaults.py"):
            require((folder/name).is_file(), f"Paket eksik: {name}")
        require(version(folder) != "unknown", "Sürümsüz paket kullanılamaz.")
        require((folder/"install.sh").is_file(), "Kurulum dosyası eksik.")
        for source in (folder/"app").rglob("*.py"):
            ast.parse(source.read_bytes())
        for name in ("update.sh","install.sh"):
            command("bash", "-n", folder/name, capture=True)


def metadata(paths, targets):
    db_names = []
    for db in databases(paths):
        for key, base in targets.items():
            if db.is_relative_to(base):
                db_names.append((Path(key)/db.relative_to(base)).as_posix())
                break
    require(len(db_names) == len(databases(paths)), "Veritabanı yedek kapsamı dışında.")
    return dict(format=1, version=version(ROOT), root=str(ROOT), service=UNIT.name,
                layout=list(map(str,paths)), databases=db_names)


def verify(folder, paths, *, partial=False):
    info = json.loads((folder/"manifest.json").read_text(encoding="utf8"))
    require(info.get("service", "ekstre.service") == UNIT.name, "Yedek başka bir servise ait.")
    require(info["format"]==1 and info["root"]==str(ROOT) and info["layout"]==list(map(str,paths)),
            "Yedeğin kurulum veya veri yolları bu sistemle uyuşmuyor.")
    if not partial:
        check_code(folder)
    require((folder/".env").is_file() and (folder/"unit").is_file()
            and info["version"]==version(folder) and info["databases"], "Yedek eksik.")
    for name in info["databases"]:
        db = folder / name
        require(db.resolve().is_relative_to(folder.resolve()) and db.is_file(), "Yedek veritabanı eksik.")
        database_check(db)
    if not partial:
        uploads = paths[2]
        archive = folder / (uploads.relative_to(ROOT) if uploads.is_relative_to(ROOT/"data") else "uploads")
        command(PY, "-I", "-B", ROOT/"app/persistence/database_layout.py", folder, archive,
                *(folder/name for name in info["databases"]))
    return info


def backups():
    return sorted((p for p in STORE.glob("*.tar.gz")
                   if re.fullmatch(BACKUP_RE,p.name) and p.is_file() and not p.is_symlink()),
                  key=lambda p:p.stat().st_mtime_ns, reverse=True)


def checksum(path):
    return path.with_name(path.name+".sha256")


def remove_backup(path):
    require(path in backups(), "Geçersiz yedek.")
    path.unlink()
    checksum(path).unlink(missing_ok=True)


def intact(path):
    mark = checksum(path)
    return (mark.is_file() and not mark.is_symlink()
            and mark.read_bytes().split()[:1] == [digest(path).encode()])


def rotate(kind):
    keep = 2 if kind == "auto" else 1
    for path in backups():
        if not path.name.startswith(kind+"_"):
            continue
        if keep == 0:
            remove_backup(path)
        elif intact(path):
            keep -= 1


def finish_backup(state, committed):
    key = "safety" if state.get("safety") else "auto_backup"
    if not state.get(key):
        return
    path = STORE / state[key]
    if path not in backups() or not intact(path):
        return
    if not committed:
        failed = path.with_name("failed_"+path.name.split("_",1)[1])
        write_file(checksum(failed), digest(path)+"  "+failed.name+"\n")
        path.rename(failed)
        checksum(path).unlink(missing_ok=True)
        path = failed
    rotate(path.name.split("_",1)[0])


def snapshot(kind, paths, targets, folder):
    print(paint("Yedek oluşturuluyor. Arşiv ve SQLite dosyaları denetlenecek…"))
    if kind=="auto":
        try:
            check_code(ROOT)
        except RuntimeError:
            # Eksik kurulumu arşivle, fakat geri yüklenebilir iki yedeği koru.
            kind="partial"
            print(paint("Eksik kurulum arşivi ayrı saklanacak. Geri yükleme listesine eklenmeyecek.",33))
    items = list(inventory(targets, paths[3]))
    size = sum(p.stat().st_size+1024 for _,p in items)
    space(STORE, 2*size)
    info = metadata(paths, targets)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{kind}_v{info['version']}_{stamp}_{uuid4().hex[:8]}.tar.gz"
    final = STORE/name
    with tempfile.TemporaryDirectory(dir=STORE) as temp:
        temp = Path(temp)
        archive = temp/name
        manifest = temp/"manifest.json"
        manifest.write_text(json.dumps(info), encoding="utf8")
        with tarfile.open(archive, "w:gz", compresslevel=3, dereference=True) as tar:
            tar.add(manifest, "manifest.json")
            sidecars = {name+suffix for name in info["databases"] for suffix in SQLITE_SUFFIXES}
            for key, path in items:
                if key in sidecars:
                    continue
                if key in info["databases"]:
                    # SQLite, WAL içindeki onaylanmış sayfaları da tek dosyaya aktarır.
                    copy = temp/"snapshot.db"
                    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db, \
                            closing(sqlite3.connect(copy)) as dest:
                        db.backup(dest)
                    shutil.copymode(path,copy)
                    tar.add(copy, key, recursive=False)
                    copy.unlink()
                else:
                    tar.add(path, key, recursive=False)
        fingerprint = digest(archive)
        unpack(archive, folder)
        require(verify(folder, paths, partial=kind=="partial") == info, "Yedek doğrulanamadı.")
        write_file(checksum(final), fingerprint+"  "+name+"\n")
        archive.replace(final)
        sync()
    print(paint("Eksik kurulum arşivi:" if kind=="partial" else "Doğrulanmış yedek:",
                33 if kind=="partial" else 32), final)
    return final


def health(*, strict=False):
    require(service("active"), "Servis etkin değil.")
    try:
        command(PY,"-B","-m","app.doctor",*(["--strict"] if strict else []),timeout=180)
    except subprocess.CalledProcessError:
        raise RuntimeError("Sistem kontrolü başarısız. Yukarıdaki hataları inceleyin.") from None
    for db in databases(layout()):
        database_check(db)
    space(STORE,0)
    print("[OK] Tüm SQLite veritabanları ve boş alan")


def start():
    service("start")
    deadline = time.monotonic()+60
    while time.monotonic() < deadline:
        try:
            command(PY, "-B", "-c", "from app.doctor import local_login; raise SystemExit(not local_login())",
                    timeout=6, capture=True)
            return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            time.sleep(1)
    raise RuntimeError("Giriş ekranı zamanında açılmadı.")


def wait_ready():
    # Kimliksiz istek tekrar giriş sayfasına yönlenmeli, bakım yanıtı dönmemeli.
    deadline = time.monotonic()+60
    while time.monotonic()<deadline:
        try:
            with closing(HTTPConnection("127.0.0.1",8000,timeout=3)) as conn:
                conn.request("GET","/")
                response=conn.getresponse()
                if response.status==303 and response.getheader("Location")=="/login":
                    return
        except (HTTPException, OSError):
            pass
        time.sleep(1)
    raise RuntimeError("Normal erişim doğrulanamadı. Servis günlüğünü kontrol edin.")


def wait_idle(is_busy):
    deadline = time.monotonic()+300
    while is_busy():
        require(time.monotonic()<deadline, "Aktif işlem bitmedi. Servis durdurulmadı.")
        print("PDF veya mail işleminin tamamlanması bekleniyor…")
        time.sleep(5)


def pause(paths, reference=None):
    guard()
    active = service("active")
    if active:
        wait_idle(lambda: any(database_check(p, busy_only=True) for p in databases(paths)))
    state = dict(active=active, phase="paused", id=uuid4().hex, changes=[], service=UNIT.name)
    journal(state)
    try:
        write_file(STATE/"blocked","1")
        if active:
            print("Servis durduruluyor…")
            service("stop")
        require(not service("active"), "Servis durdurulamadı.")
        require(layout(reference) == paths, "Veri yolları değişti. İşlemi yeniden başlatın.")
        require(not any(database_check(p, busy_only=True) for p in databases(paths)),
                "Durdurma sırasında yeni bir iş başladı. İşlemi tekrar deneyin.")
        return state
    except BaseException:
        recover()
        raise


def journal(state):
    write_file(STATE/"transaction.json",json.dumps(state))


def maintenance_log(state, stage):
    try:
        log = STATE/"maintenance.log"
        if log.is_symlink():
            raise OSError
        with log.open("a", encoding="utf8") as stream:
            print(datetime.now().astimezone().isoformat(timespec="seconds"), state["id"],
                  state.get("source","?"), "->", state.get("target","?"), stage, file=stream)
    except OSError:
        print("[UYARI] Bakım günlüğü yazılamadı.", file=sys.stderr)


def slot(path, state):
    return path.with_name(".ekstre-"+state["id"]+"-"+path.name)


def remove(path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def replace(state, path, candidate):
    # Özgün kopya aynı dosya sisteminde kalır. Günlük her değişiklikten önce yazılır.
    old = slot(path, state)
    require(not old.exists() and not old.is_symlink(), "Kurtarma alanı kullanılıyor.")
    state["changes"].append([str(path), path.exists()])
    journal(state)
    if path.exists():
        if path.name=="update.sh":
            write_file(old,path.read_text(encoding="utf8"),0o700)
        else:
            path.rename(old)
    if candidate is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if candidate.is_dir():
            shutil.copytree(candidate,path)
        elif path.name=="update.sh":
            write_file(path,candidate.read_text(encoding="utf8"),0o700)
        else:
            shutil.copy2(candidate,path)


def recover():
    log = STATE/"transaction.json"
    if not log.exists():
        return
    state=json.loads(log.read_text())
    # Yarım kalan geri yüklemede servis dosyası veya ortam geçici olarak taşınmış olabilir.
    select_installation(state.get("service", "ekstre.service"))
    committed=state["phase"]=="committed"
    blocked=STATE/"blocked"
    if committed:
        (STATE/"validating").unlink(missing_ok=True)
        (STATE/"pending").unlink(missing_ok=True)
        if state["active"] and not service("active"):
            start()
    if not committed and state["changes"]:
        write_file(blocked,"1")
        service("stop")
        require(not service("active"),"Geri dönüş için servis durdurulamadı.")
    for name, existed in reversed(state["changes"]):
        path=Path(name)
        old=slot(path,state)
        if committed:
            remove(old)
        elif old.exists():
            if path.name!="update.sh":
                remove(path)
            old.replace(path)
        elif not existed:
            remove(path)
    sync()
    if not committed and state["changes"]:
        command("systemctl","daemon-reload")
    (STATE/"validating").unlink(missing_ok=True)
    (STATE/"pending").unlink(missing_ok=True)
    blocked.unlink(missing_ok=True)
    if not committed and state["active"]:
        try:
            if not service("active"):
                start()
            if state["changes"]:
                # Eski doctor sürümleri paket farkını hata sayar. Geri dönüşte
                # çalışan servis, giriş ekranı ve veri bütünlüğü belirleyicidir.
                require(service("active"), "Önceki servis başlatılamadı.")
                wait_ready()
                for db in databases(layout()):
                    database_check(db)
        except BaseException:
            write_file(blocked,"1")
            service("stop")
            raise
    maintenance_log(state, "tamamlandı" if committed else "geri dönüldü")
    log.unlink()
    sync()
    try:
        finish_backup(state, committed)
    except OSError:
        print("[UYARI] Eski yedekler düzenlenemedi.", file=sys.stderr)


def installed_versions(names):
    # Sanal ortamın paket bilgilerini oku. Uygulamayı veya eklentileri yükleme.
    raw = command(PY, "-I", "-B", "-c", """
from importlib.metadata import version, PackageNotFoundError
import json, sys
found = {}
for name in sys.argv[1:]:
    try:
        found[name] = version(name)
    except PackageNotFoundError:
        pass
print(json.dumps(found))
""", *names, capture=True)
    return json.loads(raw)


def needs_environment(folder):
    pins = {}
    for line in requirements(folder).read_text(encoding="utf8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
        require(match and match[1] not in pins, "requirements.txt içinde geçersiz veya tekrarlanan paket.")
        pins[match[1]] = match[2]
    require(pins, "requirements.txt boş.")
    installed = installed_versions(list(pins))
    missing = sum(name not in installed for name in pins)
    current = sum(installed.get(name)==pin for name,pin in pins.items())
    different = len(pins)-current-missing
    print("Python paketleri     :",paint(f"Güncel {current}",32),
          paint(f"Farklı {different}",33 if different else 32),paint(f"Eksik {missing}",31 if missing else 32))
    return bool(different or missing)


def prepare_dependencies(folder, wheels):
    wheels.mkdir()
    try:
        command("python3","-I","-B","-c","import venv, ensurepip",capture=True)
    except subprocess.CalledProcessError:
        raise RuntimeError("Python ortamı oluşturulamıyor. python3-venv paketini kontrol edin.") from None
    try:
        command(PY,"-m","pip","download","--only-binary=:all:","-d",wheels,"-r",requirements(folder),
                timeout=900, capture=True)
    except subprocess.CalledProcessError:
        raise RuntimeError("Python paketleri indirilemedi. Bağlantıyı ve paketlerin Python sürümüyle uyumunu kontrol edin.") from None


def apply_changes(state, targets, package, data, wheels, restoring):
    state["phase"]="applying"
    print("Önceki dosyalar korunarak kurulum hazırlanıyor…")
    # Dosya sistemi başına yeterli alan olmadan değişime başlama.
    amounts={}
    for key,path in targets.items():
        if key=="unit" and not restoring:
            continue
        source=(package if key in CODE else data)/key
        if not source.exists() and key in CODE and key!="app":
            continue
        parent=path.parent
        dev=parent.stat().st_dev
        size=sum(p.stat().st_size for p in source.rglob("*") if p.is_file()) if source.is_dir() else (
            source.stat().st_size if source.exists() else 0)
        amounts[dev]=amounts.get(dev,0)+size
        space(parent,amounts[dev])
    for key,path in targets.items():
        if key=="update.sh" or (key=="unit" and not restoring):
            continue
        source=(package if key in CODE else data)/key
        replace(state,path,source if source.exists() else None)
    if wheels.exists():
        print(paint("Yeni Python ortamı kuruluyor…"))
        replace(state,PY.parents[1],None)
        command("python3","-m","venv",PY.parents[1])
        command(PY,"-m","pip","install","--no-index","--find-links",wheels,
                "-r",requirements(ROOT),timeout=900,capture=True)
        command(PY,"-m","pip","check")
    sync()
    if restoring:
        command("systemctl","daemon-reload")
    write_file(STATE/"pending","1")
    write_file(STATE/"validating","1")
    (STATE/"blocked").unlink()
    print(paint("Servis başlatılıyor ve yerel kontroller çalıştırılıyor…"))
    maintenance_log(state, "servis ve şema kontrolü")
    start()
    health(strict=True)
    maintenance_log(state, "arka plan ve erişim kontrolü")
    (STATE/"validating").unlink()
    wait_ready()
    if not state["active"]:
        service("stop")
    if not restoring and digest(ROOT/"update.sh") != digest(package/"update.sh"):
        replace(state, ROOT/"update.sh", package/"update.sh")
    sync()
    state["phase"]="committed"
    journal(state)


def release_package(folder, tag):
    print(paint(f"GitHub • v{tag} indiriliyor ve doğrulanıyor…"))
    archive = folder.with_suffix(".tar.gz")
    github("/tarball/v"+tag, archive)
    folder.mkdir()
    unpack(archive, folder, release=True)
    check_code(folder, release=True)
    require(version(folder)==tag, "Sürüm etiketi paketle uyuşmuyor.")


def fingerprints(folder):
    sources = {"app": folder/"app", "update.sh": folder/"update.sh"}
    files = {key: digest(path) for key, path in inventory(sources, folder/"app/__pycache__")
             if path.is_file()}
    return files


def show_files(label, names, color):
    print(paint(f"{label:<20} : {len(names)}", color))
    for name in sorted(names):
        print("  •", "".join(c if c.isprintable() else "?" for c in name))


def plan_files(reference, target, repair):
    original, local = fingerprints(reference), fingerprints(ROOT)
    missing = original.keys() - local.keys()
    changed = {k for k in original.keys() & local.keys() if original[k] != local[k]}
    extra = local.keys() - original.keys()
    print(paint("Dosya bütünlüğü • SHA-256"))
    print("Kontrol edilen       :", len(original))
    print(paint(f"Sağlam               : {len(original)-len(missing)-len(changed)}", 32))
    show_files("Eksik", missing, 31 if missing else 32)
    show_files("Değiştirilmiş", changed, 33 if changed else 32)
    if extra:
        show_files("Yerel ek dosyalar", extra, 36)
    for name in sorted(extra):
        dest = target/name
        require(not dest.exists() and not any(p.is_file() for p in dest.parents),
                f"Yerel dosya yeni sürümle çakışıyor: {name!r}. Dosyayı taşıyıp tekrar deneyin.")
    if not repair:
        print(paint(f"Güncelleme hedefi    : v{version(reference)} → v{version(target)}"))
    rebuild = needs_environment(target)
    if repair and not (missing or changed or rebuild):
        print(paint("Onarım gerekmiyor.", 32))
        return None
    print(paint("İşlem öncesinde otomatik yedek alınacak. Yerel ek dosyalar korunacak."))
    keep = set(extra)
    overwrite = bool(changed)
    if repair:
        if rebuild:
            print(paint("Python ortamı da yenilenecek.", 33))
        allow_keep = (missing or rebuild) and not (rebuild and "app/requirements.txt" in changed)
        if rebuild and "app/requirements.txt" in changed:
            print(paint("Paket onarımı için orijinal bağımlılık listesi gerekiyor.",33))
        if allow_keep:
            label = "Eksik dosyaları geri getir" if missing else "Python paketlerini onar"
            print(paint("1  "+label+(" • Değişiklikleri koru" if changed else ""), 32))
        if changed:
            print(paint("2  Tüm uygulama dosyalarını orijinal haline getir", 33))
        print("0  İptal")
        choice = input(paint("Seçiminiz > ", 33)).strip()
        if choice=="1" and allow_keep:
            keep.update(changed)
            overwrite = False
        elif choice!="2" or not changed:
            return None
    if overwrite:
        print(paint("DİKKAT • Değiştirilmiş dosyalardaki kişisel düzenlemeler kaybolacak.", 31))
        if input(paint("Devam etmek için ONAYLA yazın > ", 33)).strip()!="ONAYLA":
            return None
    elif not repair and input(paint("Güncelleme başlatılsın mı? [e/H] ", 33)).strip().lower()!="e":
        return None
    for name in sorted(keep):
        source = ROOT/name
        dest = target/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        require(digest(dest)==local[name], "Yerel dosya değişti. Yeniden deneyin.")
    return local, rebuild


def deploy(path=None, restore=False, expected=None, approve=None):
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        tmp=Path(tmp)
        folder=tmp/"package"
        repair = False
        fallback = None
        if restore:
            folder.mkdir()
            print("Yedek ve SHA-256 özeti doğrulanıyor…")
            require(path in backups() and intact(path), "Yedek SHA-256 doğrulaması başarısız.")
            unpack(path,folder)
            paths=layout()
            verify(folder,paths)
            print("Sürüm:",version(ROOT),"→",version(folder))
            rebuild=needs_environment(folder)
            if not approve():
                return
        else:
            current=version(ROOT)
            require(current!="unknown", "Kurulu sürüm bilinmiyor. Önce app/version.py dosyasını kontrol edin.")
            repair=current==expected
            require(repair or version_key(expected)>version_key(current), "Eski sürüme geçiş engellendi.")
            print(paint("Ekstre Takip • "+("Uygulama Onarımı" if repair else "Güncelleme")))
            reference=tmp/"reference"
            release_package(reference, current)
            if repair:
                # Veri yolu kontrolü gerekirse yerel değişikliklerden bağımsız bir kopya kullan.
                space(tmp,sum(p.stat().st_size for p in reference.rglob("*") if p.is_file()))
                shutil.copytree(reference,folder)
            else:
                release_package(folder, expected)
            plan=plan_files(reference,folder,repair)
            if not plan:
                print("İşlem yapılmadı.")
                return
            local,rebuild=plan
            command(PY, "-I", "-B", folder/"app/core/defaults.py")
            try:
                paths=layout()
            except subprocess.CalledProcessError:
                print(paint("Yerel modüller yüklenemedi. Veri yolları aynı sürümün paketiyle kontrol ediliyor.",33))
                fallback=reference
                paths=layout(fallback)
        targets=mapping(paths)
        wheels=tmp/"wheels"
        print(paint("Bağımlılıklar ve boş alan kontrol ediliyor…"))
        if rebuild:
            prepare_dependencies(folder,wheels)
        space(STORE,2*sum(p.stat().st_size+1024 for _,p in inventory(targets,paths[3])))
        state=pause(paths,fallback)
        try:
            state.update(source=version(ROOT),target=version(folder))
            maintenance_log(state, "geri yükleme" if restore else "güncelleme")
            targets=mapping(paths)
            saved=tmp/"saved"
            saved.mkdir()
            archive=snapshot("safety" if restore else "auto",paths,targets,saved)
            state["safety" if restore else "auto_backup"]=archive.name
            if not restore:
                require(fingerprints(saved)==local==fingerprints(ROOT),
                        "Onaydan sonra dosyalar değişti. Tekrar kontrol edin.")
            journal(state)
            data=folder if restore else saved
            if restore:
                # Teknik günlükleri eski yedekteki tarihe geri sarma.
                current_logs=saved/"data/logs"
                restored_logs=folder/"data/logs"
                if current_logs.is_dir():
                    if restored_logs.exists():
                        restored_logs.rename(tmp/"backup-logs")
                    restored_logs.parent.mkdir(exist_ok=True)
                    current_logs.rename(restored_logs)
                # Yedekten sonra silinen, özel konumdaki kullanıcı veritabanlarını da geri getir.
                for entry in data.glob("account_*.db"):
                    if re.fullmatch(r"account_\d+\.db",entry.name):
                        targets.setdefault(entry.name,paths[1]/entry.name)
                        for suffix in SQLITE_SUFFIXES:
                            targets.setdefault(entry.name+suffix,paths[1]/(entry.name+suffix))
            apply_changes(state,targets,folder,data,wheels,restore)
        except BaseException as exc:
            maintenance_log(state, "hata: "+type(exc).__name__)
            print(paint("İşlem tamamlanamadı. Önceki durum geri getiriliyor.",31,sys.stderr),file=sys.stderr)
            recover()
            print(paint("Önceki durum geri getirildi.",32,sys.stderr),file=sys.stderr)
            raise
        recover()
        result = "Geri yükleme" if restore else "Uygulama onarımı" if repair else "Güncelleme"
        print(paint(f"{result} tamamlandı. Sürüm: v{version(ROOT)}",32))
        return True


class GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(newurl.startswith("https://codeload.github.com/"),"Beklenmeyen indirme adresi.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def github(endpoint, destination=None):
    request=Request(API+endpoint,headers={"Accept":"application/vnd.github+json","User-Agent":"ekstre-takip"})
    try:
        with build_opener(GitHubRedirect()).open(request,timeout=RELEASE_TIMEOUT if destination is None else 30) as response:
            if destination is None:
                return json.loads(response.read(1024**2))
            with destination.open("xb") as output:
                while chunk:=response.read(1024**2):
                    require(output.tell()+len(chunk)<=128*1024**2,"Paket çok büyük.")
                    space(destination.parent,len(chunk))
                    output.write(chunk)
    except HTTPError as error:
        if destination is None:
            raise
        raise RuntimeError(f"GitHub HTTP {error.code}. Depo erişimini ve API sınırını kontrol edin.") from None


def paint(label, color=36, stream=None):
    if (stream or sys.stdout).isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb":
        return f"\033[1;{color}m{label}\033[0m"
    return str(label)


def version_label(value, color):
    return paint("Bilinmiyor" if value == "unknown" else "v" + value, color)


def version_key(value):
    return tuple(map(int, value.split(".")))


def release_http_error(error):
    if error.code == 429 or (error.code == 403 and (error.headers or {}).get("X-RateLimit-Remaining") == "0"):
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
        return "GitHub TLS sertifikası doğrulanamadı. Sistem saatini ve sertifikaları kontrol edin.", False
    if isinstance(cause, ssl.SSLError):
        return "GitHub ile güvenli TLS bağlantısı kurulamadı.", False
    if isinstance(cause, (ConnectionError, HTTPException)):
        return "GitHub bağlantısı kurulamadı veya kesildi.", True
    return "GitHub'a ulaşılamadı. Ağ bağlantısını kontrol edin.", True


def fetch_latest():
    def timeout(*_):
        raise TimeoutError()

    if not hasattr(signal, "SIGALRM"):
        return github("/releases/latest")
    # DNS dahil her denemeye ayrı süre tanı.
    previous = signal.signal(signal.SIGALRM, timeout)
    try:
        signal.alarm(RELEASE_TIMEOUT)
        return github("/releases/latest")
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def latest():
    print(paint("Güncellemeler kontrol ediliyor…"), flush=True)
    for attempt in range(2):
        try:
            release = fetch_latest()
            tag = release["tag_name"]
            require(not release["draft"] and not release["prerelease"] and re.fullmatch("v"+VERSION_RE,tag),
                    "Kararlı bir sürüm bulunamadı.")
            return tag[1:], ""
        except RuntimeError as error:
            return None, str(error)
        except (OSError, HTTPException) as error:
            message, retry = release_error(error)
            if attempt or not retry:
                return None, message
            print(paint(message + " Yeniden deneniyor (2/2)…", 33), flush=True)
        except (KeyError, ValueError, TypeError):
            return None, "GitHub sürüm bilgisi geçersiz"


def menu_action(current, new, error):
    if error:
        return error, 31, "Yeniden dene"
    if current=="unknown":
        return "Kurulu sürüm doğrulanamadı", 33, "Sürümü yeniden kontrol et"
    if current==new:
        return "Uygulama güncel", 32, "Uygulamayı onar"
    if version_key(current)>version_key(new):
        return "Kurulu sürüm daha yeni", 33, "Sürümü yeniden kontrol et"
    return "Yeni güncelleme mevcut", 33, "GitHub'dan güncelle"


def choose_backup():
    print(paint("Ekstre Takip • Yedekten Geri Yükleme"))
    items=backups()
    if not items:
        print(paint("Yedek yok.",33))
        return
    for idx,path in enumerate(items,1):
        kind,version_label,date,clock,_=path.name.split("_")
        stamp=datetime.strptime(date+clock,"%Y%m%d%H%M%S")
        label = {"safety":"Son geri yüklemeyi geri al", "failed":"Başarısız işlem öncesi"}.get(kind,"")
        print(paint(f"{idx:3}  {version_label}"), f" {stamp:%d.%m.%Y %H:%M}  {path.stat().st_size/1024**2:.1f} MiB",label)
    number=input("Yedek numarası (0 ile geri dön) > ").strip()
    if number and number!="0":
        require(number.isdecimal() and 1<=int(number)<=len(items),"Geçersiz seçim.")
        return items[int(number)-1]


def menu():
    divider = "─" * 44
    new, error = latest()
    while True:
        items=backups()
        last=datetime.fromtimestamp(items[0].stat().st_mtime).strftime("%d.%m.%Y %H:%M") if items else "Yok"
        current = "unknown"
        try:
            path = ROOT/"app/version.py"
            if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
                current = version(ROOT)
        except (OSError, UnicodeError, RuntimeError):
            pass
        status, color, action = menu_action(current, new, error)
        print(paint("\nEkstre Takip • Bakım"))
        print(divider)
        print("Mevcut sürüm  :",version_label(current,36))
        print("Güncel sürüm  :",version_label(new or "unknown",32 if new else 33))
        print("Durum         :",paint(status,color))
        state = service("state")
        running = paint("Çalışıyor",32) if state=="active" else paint("Durdu",31)
        print("Servis durumu :", running if state in ("active","inactive","failed") else paint("Geçişte",33))
        print("Son yedek     :",last)
        print(divider)
        print(paint("1  "+action,33 if error else 36))
        print(paint(2), " Yedekten geri yükle")
        print(paint(3), " Sistem kontrolü")
        print(divider)
        print(paint("4  Uygulamayı kaldır",31))
        print("0  Çıkış")
        print(divider)
        choice=input(paint("Seçiminiz > ",33)).strip()
        if choice=="0":
            return
        if choice=="1" and (error or current=="unknown" or version_key(current)>version_key(new)):
            new,error=latest()
            continue
        if choice in ("1","2","3"):
            require_runtime(repair=choice=="1")
            require(state in ("active","inactive","failed"), "Servis durum değiştiriyor. Tekrar deneyin.")
        if choice=="1":
            if deploy(expected=new):
                return
        elif choice=="2":
            path=choose_backup()
            if path:
                deploy(path,restore=True,approve=lambda:input(paint(
                    "Bu yedekten sonraki değişiklikler geri alınacak. Son güvenlik yedeği saklanacak.\nDevam etmek için ONAYLA yazın: ",33))=="ONAYLA")
                return
        elif choice=="3":
            print(paint("Ekstre Takip • Sistem Kontrolü"))
            health()
        elif choice=="4":
            if uninstall():
                return
        else:
            print(paint("Geçersiz seçim. 0 ile 4 arasında bir numara girin.",33))


def reject_mounts(targets):
    # Aynı cihazdaki bind mount'ları Path.is_mount() her zaman tanımaz.
    if MOUNTINFO is None:
        return
    for row in MOUNTINFO.read_text(errors="surrogateescape").splitlines():
        field=row.split(" ")[4]
        mounted=Path(re.sub(r"\\([0-7]{3})",lambda m:chr(int(m[1],8)),field))
        require(not any(mounted.is_relative_to(p) for p in targets),
                "Kaldırılacak dizinlerde başka bir dosya sistemi veya bağlı klasör var.")


def check_tree(path, *, code=False):
    # venv/bin/python gibi dosya bağlantılarını izleme. Bağlı diskleri geçme.
    require(not path.is_symlink() and not path.is_mount() and path.resolve()==path,
            f"Bağlı veya simgesel dizin kaldırılamaz: {path}")
    if path.is_dir():
        for entry in path.iterdir():
            if code:
                require(entry.name not in (".env","uploads",".git") and
                        entry.suffix.lower() not in (".db",".sqlite",".sqlite3",".pdf"),
                        "app içinde kullanıcı verisi bulundu. Kaldırmadan önce dosyaları koruyun.")
            if not entry.is_symlink() and entry.is_dir():
                check_tree(entry,code=code)
            elif not entry.is_symlink():
                require(not entry.is_mount(), "Ayrı bağlanmış dosya bulundu.")


def empty_directory(path):
    # /opt gibi üst düzey sistem dizinleri boş kalsa bile korunur.
    if path.parent == path.parent.parent:
        return
    if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
        path.rmdir()


def remove_nginx_site():
    site=NGINX_SITE
    if not site.is_file() or site.resolve()!=site:
        return
    data=site.read_bytes()
    owner,_,rest=data.partition(b"\n")
    if owner!=f"# ekstre-takip: {ROOT}".encode():
        return
    digest,_,rules=rest.partition(b"\n")
    if digest!=b"# "+hashlib.sha256(rules).hexdigest().encode():
        print("[UYARI] Elle düzenlenen Nginx dosyası korundu. Yönlendirmeyi kontrol edin:",site)
        return
    active=command("systemctl","show","nginx","-p","ActiveState","--value",capture=True)=="active"
    site.unlink()
    if active:
        try:
            command("nginx","-t")
            command("systemctl","reload","nginx")
        except Exception:
            write_file(site,data.decode())
            raise


def removal_targets():
    # Servis kimliği doğrulandı. Kurulu uygulamayı çalıştırma, özel yolları tahmin etme.
    data=ROOT/"data"
    db=data/"database"
    env=PY.parents[1]
    app=ROOT/"app"
    folders=[app,env,data/"uploads",data/"locks"]
    reject_mounts([app,env,data,ROOT/".env"])
    for path in (data,db,*folders):
        require(not path.is_symlink() and (not path.exists() or path.is_dir()),
                f"Kaldırma dizini doğrulanamadı: {path}")
    marker=env/"pyvenv.cfg"
    if not marker.is_file() or marker.is_symlink():
        folders.remove(env)
    targets=[]
    for path in folders:
        if path.exists():
            if path in (app,env):
                trusted(path)
            check_tree(path,code=path==app)
            targets.append(path)
    files=[ROOT/".env"]
    for path in files:
        if path.exists() or path.is_symlink():
            trusted(path)
            require(path.is_file() and not path.is_symlink(), f"Geçersiz dosya: {path}")
            targets.append(path)
    return targets, removal_databases(db)


def removal_databases(db):
    if not db.exists():
        return []
    files=[p for p in db.iterdir() if re.fullmatch(r"(kredi_ekstre|account_\d+)\.db(-wal|-shm|-journal)?",p.name)]
    for path in files:
        require(not path.is_symlink() and path.is_file() and not path.is_mount(),
                "Veritabanı yolu doğrulanamadı.")
    return files


def removal_busy(db):
    for path in removal_databases(db):
        if path.suffix!=".db" or not path.stat().st_size:
            continue
        try:
            if database_check(path,busy_only=True):
                return True
        except sqlite3.DatabaseError as error:
            if getattr(error,"sqlite_errorcode",None) not in (sqlite3.SQLITE_CORRUPT,sqlite3.SQLITE_NOTADB,sqlite3.SQLITE_ERROR):
                raise
            print("[UYARI] Bozuk veritabanında işlem durumu okunamadı:",path.name)
    return False


def uninstall():
    print(paint("\nEkstre Takip • Kaldırma",31),f"\n{ROOT}  ({UNIT.name})")
    data=ROOT/"data"
    db=data/"database"
    targets,_=removal_targets()
    drop=UNIT.with_name(UNIT.name+".d")/"90-ekstre-maintenance.conf"
    has_drop=drop.exists() or drop.is_symlink()
    if has_drop:
        require(drop.resolve()==drop and drop.read_text()==f"[Unit]\nConditionPathExists=!{STATE}/blocked\n",
                "Bakım kuralının sahipliği doğrulanamadı.")
    timer=UNIT.parent/"ekstre-backup.timer"
    scheduler=[timer,timer.with_suffix(".service")]
    scheduler=[p for p in scheduler if p.is_file() and not p.is_symlink()
               and p.read_text().startswith("# ekstre-takip: "+str(ROOT)+"\n")]
    print(paint("DİKKAT! Uygulama, hesaplar, ekstreler, PDF'ler ve ayarlar kalıcı olarak silinecek.",31))
    print("Yalnızca standart hesap veritabanları, uploads ve locks temizlenecek:",data)
    print("Özel veri yolları kullanıyorsanız bu konumları ayrıca kontrol edin.")
    if PY.parents[1].exists() and PY.parents[1] not in targets:
        print("[UYARI] Doğrulanamayan sanal ortam korunacak:",PY.parents[1])
    print("Mevcut yedekler korunacak. Yeni yedek oluşturulmayacak.")
    external=[UNIT,STATE,ROOT/"update.sh",drop]+scheduler
    reject_mounts(external)
    if input(paint("Devam etmek için KALDIR yazın > ",33)).strip()!="KALDIR":
        print("Kaldırma iptal edildi.")
        return False
    # Restart=on-failure nedeniyle başlatma döngüsündeki servisi de durdur.
    state=service("state")
    require(state in ("active","inactive","failed","activating","deactivating","reloading"),
            "Servis durumu doğrulanamadı.")
    active=state in ("active","reloading")
    if active:
        wait_idle(lambda: removal_busy(db))
    service("stop")
    require(not service("active"),"Servis durdurulamadı.")
    try:
        reject_mounts(external)
        targets,databases_to_remove=removal_targets()
        remove_nginx_site()
    except Exception:
        if active:
            service("start")
        raise
    if timer in scheduler:
        command("systemctl","disable","--now",timer.name)
    command("systemctl","disable",UNIT.name)
    for path in targets:
        remove(path)
    for path in databases_to_remove:
        path.unlink(missing_ok=True)
    for path in scheduler:
        path.unlink()
    if has_drop:
        drop.unlink()
        empty_directory(drop.parent)
    UNIT.unlink()
    command("systemctl","daemon-reload")
    empty_directory(db)
    empty_directory(data)
    (STATE/"lock").unlink(missing_ok=True)
    empty_directory(STATE)
    (ROOT/"update.sh").unlink()
    empty_directory(ROOT)
    print("Uygulama kaldırıldı.")
    if STORE.exists():
        print("Korunan yedek dizini:", STORE)
    if ROOT.exists():
        print("Uygulamaya ait olduğu doğrulanamayan dosyalar korundu:",ROOT)
    return True


def main():
    import fcntl
    require(sys.version_info >= (3,11) and re.fullmatch(r"/[a-zA-Z0-9_./-]+",str(ROOT)),
            "Python 3.11+ ve boşluksuz kurulum yolu gerekiyor.")
    require(sys.argv[1:] in ([],["--recover"]), "Kullanım: bash update.sh [--recover]")
    for path in (ROOT.parent,ROOT,ROOT/"update.sh"):
        trusted(path)
    for path in (STATE,STORE):
        path.mkdir(mode=0o700,exist_ok=True)
        trusted(path,private=True)
    with (STATE/"lock").open("a") as handle:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Başka bir bakım işlemi çalışıyor.") from None
        if (STATE/"transaction.json").exists():
            if sys.argv[1:]!=["--recover"]:
                raise RuntimeError("Yarım kalan işlem var. bash update.sh --recover çalıştırın.")
            recover()
            print(paint("Kurtarma tamamlandı.",32))
            return
        if sys.argv[1:]==["--recover"]:
            print("Yarım kalan işlem yok.")
            return
        detect_installation()
        trusted(UNIT)
        menu()


if __name__=="__main__":
    def interrupt(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,interrupt)
    try:
        main()
    except (EOFError,KeyboardInterrupt):
        sys.exit("Bakım iptal edildi. Yarım kalan işlem varsa --recover kullanın.")
    except Exception as exc:
        # İstisna metinleri gizli değerler veya indirme bağlantıları içerebilir.
        if isinstance(exc, subprocess.TimeoutExpired):
            message = "İşlem zaman aşımına uğradı."
        elif isinstance(exc, subprocess.CalledProcessError):
            message = "Bakım komutu çalıştırılamadı. Son adımı ve servis günlüğünü kontrol edin."
        else:
            message = str(exc) if type(exc) is RuntimeError else type(exc).__name__
        print(paint("Bakım başarısız:",31,sys.stderr),message,file=sys.stderr)
        if (STATE/"transaction.json").exists():
            print("Kurtarma gerekli. Yedeği koruyun ve bash update.sh --recover çalıştırın.",file=sys.stderr)
        sys.exit(1)
PYTHON
