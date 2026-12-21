#!/bin/bash
# Debian 12+ • Root olarak çalıştırın.
set -euo pipefail
umask 077
cd -P -- "$(dirname -- "$0")"
source_dir=$(pwd -P)
source_script="$source_dir/$(basename -- "$0")"
message() {
    if [[ -t 1 && ! -v NO_COLOR && ${TERM:-} != dumb ]]; then
        printf '\033[1;%sm%s\033[0m\n' "$1" "$2"
    else
        printf '%s\n' "$2"
    fi
}
step() { printf '\n'; message 36 "$1"; }
fail() { message 31 "Kurulum durdu: $*" >&2; exit 1; }
[[ $# == 0 || ( $# == 1 && $1 == --service-only ) ]] || fail "Kullanım: bash install.sh [--service-only]"
(( EUID == 0 )) || fail "Kurulumu root hesabıyla çalıştırın."
[[ -f /etc/debian_version && -d /run/systemd/system ]] || fail "Debian 12+ ve çalışan systemd gerekiyor."
target=/opt/ekstre-takip
if [[ ${1:-} == --service-only && -d .venv && -d data ]]; then target=$source_dir; fi
[[ ! -L $target ]] || fail "Kurulum dizini simgesel bağlantı olamaz."
mkdir -p -- "$target"
cd -P -- "$target"
root=$(pwd -P)
[[ $root =~ ^/[a-zA-Z0-9_./-]+$ && $root != /tmp/* && $root != /var/tmp/* ]] || fail "Geçici olmayan, boşluksuz bir kurulum dizini kullanın."

# Kullanıcıya ait dosya ya da bağlantı üzerinden root kodu çalıştırma.
for path in . "$source_script" .env .env.example app update.sh .venv venv data requirements.txt app/requirements.txt; do
    [[ ! -L $path ]] || fail "$path simgesel bağlantı olamaz."
    [[ -e $path ]] || continue
    [[ $(stat -c %u -- "$path") == 0 ]] || fail "$path root hesabına ait olmalı."
    mode=$(stat -c %a -- "$path")
    (( (8#$mode & 0022) == 0 )) || fail "$path için grup ve diğer kullanıcıların yazma iznini kaldırın."
done

service=ekstre.service
env_dir=.venv
py="$root/.venv/bin/python"
unit=/etc/systemd/system/$service
[[ ! -e $unit && ! -L $unit ]] || fail "$service zaten var. Güncelleme için bash update.sh kullanın."
state=$(systemctl show -p LoadState --value "$service" || true)
[[ $state == not-found ]] || fail "Sistemde $service zaten tanımlı."

if (( $# == 0 )); then
    [[ ! -e kredi_ekstre.db && ! -e data && ! -e uploads && ! -e locks ]] ||
        fail "Mevcut veriler korunuyor. Bakım menüsünü veya --service-only seçeneğini kullanın."
    if [[ -e .env && -d app ]] && ! grep -Eq '^[[:space:]]*GEMINI_MODEL[[:space:]]*=[[:space:]]*[^#[:space:]]' .env; then
        fail ".env içinde GEMINI_MODEL değerini girin."
    fi
    step "[1/5] Sistem paketleri kuruluyor."
    apt-get update
    apt-get install -y ca-certificates media-types python3 python3-venv poppler-utils tesseract-ocr tesseract-ocr-tur \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core
    python3 -c 'import sys, sqlite3; sys.exit(sys.version_info < (3,11) or sqlite3.sqlite_version_info < (3,35))' ||
        fail "Python 3.11+ ve SQLite 3.35+ gerekiyor."

    if [[ ! -e app ]]; then
        [[ ! -e update.sh && ! -e $env_dir ]] || fail "Dizinde başka bir kurulum var."
        python3 -I -B - "$source_dir" <<'BOOTSTRAP'
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError

class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://codeload.github.com/"):
            raise RuntimeError("Beklenmeyen indirme adresi.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def download(path):
    opener=build_opener(Redirect())
    def request(endpoint):
        req=Request("https://api.github.com/repos/wisekiller/esktre-takip"+endpoint,
                    headers={"User-Agent":"ekstre-takip"})
        token=Path("/etc/ekstre/github-token")
        if token.exists():
            for item,mask in ((token.parent,0o022),(token,0o077)):
                info=item.lstat()
                if item.is_symlink() or info.st_uid or info.st_mode & mask:
                    raise RuntimeError("GitHub anahtarının izinlerini kontrol edin.")
            req.add_unredirected_header("Authorization","Bearer "+token.read_text().strip())
        return opener.open(req,timeout=60)
    with request("/releases/latest") as response:
        release=json.loads(response.read(1024**2))
    tag=release["tag_name"]
    if release["draft"] or release["prerelease"] or not re.fullmatch(r"v\d+\.\d+\.\d+",tag):
        raise RuntimeError("Kararlı sürüm bulunamadı.")
    with request("/tarball/"+tag) as response, path.open("xb") as out:
        while chunk:=response.read(1024**2):
            if out.tell()+len(chunk)>128*1024**2:
                raise RuntimeError("Paket çok büyük.")
            out.write(chunk)
    return tag

def package_local(source, archive):
    # Kaynak dizindeki özel .env, Git geçmişi ve kullanıcı verilerini alma.
    def checked(entry):
        parts=PurePosixPath(entry.name).parts
        if "__pycache__" in parts or entry.name.endswith(".pyc"):
            return None
        if (not (entry.isfile() or entry.isdir()) or entry.uid != 0 or entry.mode & 0o022
                or ".env" in parts or "uploads" in parts or entry.name.endswith((".db",".pdf"))):
            raise RuntimeError("Yerel paketin dosya türünü, sahibini ve izinlerini kontrol edin.")
        return entry
    with tarfile.open(archive,"w:gz") as tar:
        for name in ("app","update.sh",".env.example"):
            tar.add(source/name,arcname="release/"+name,filter=checked)
        for name in ("requirements.txt", "LICENSE"):
            if (source/name).is_file():
                tar.add(source/name,arcname="release/"+name,filter=checked)


def bootstrap(source=None):
    with tempfile.TemporaryDirectory(dir=".") as temp:
        stage=Path(temp)
        archive=stage/"release.tar.gz"
        if source is not None and (source/"app").is_dir() and (source/"update.sh").is_file():
            print("Yerel kaynak paketi kuruluyor.")
            package_local(source,archive)
            tag=None
        else:
            print("GitHub üzerinden son kararlı sürüm indiriliyor.")
            tag=download(archive)
        prefix=None
        total=0
        with tarfile.open(archive,"r:gz") as tar:
            for entry in tar:
                parts=PurePosixPath(entry.name).parts
                total+=entry.size
                if (not parts or entry.name.startswith("/") or ".." in parts or "\\" in entry.name
                        or ":" in entry.name or not (entry.isfile() or entry.isdir())
                        or entry.sparse or total>256*1024**2):
                    raise RuntimeError("Geçersiz paket girdisi.")
                prefix=prefix or parts[0]
                if parts[0]!=prefix:
                    raise RuntimeError("Paket kökü uyuşmuyor.")
                if entry.isdir():
                    continue
                rel=parts[1:]
                if rel == ("LICENSE",):
                    rel = ("app", "LICENSE")
                if not rel or (rel[0]!="app" and rel not in (("update.sh",),("requirements.txt",),(".env.example",))):
                    continue
                target=stage.joinpath(*rel)
                target.parent.mkdir(parents=True,exist_ok=True)
                with tar.extractfile(entry) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src,dst)
        if (stage/"requirements.txt").is_file():
            if (stage/"app/requirements.txt").exists():
                raise RuntimeError("İki bağımlılık listesi bulundu.")
            (stage/"requirements.txt").rename(stage/"app/requirements.txt")
        for name in ("app/core/defaults.py","app/setup.py","app/main.py","app/doctor.py","app/core/local_access.py","app/version.py","update.sh","app/requirements.txt",".env.example"):
            if not (stage/name).is_file():
                raise RuntimeError("Paket eksik: "+name)
        if tag is None:
            match=re.fullmatch(r'VERSION = "(\d+\.\d+\.\d+)"',(stage/"app/version.py").read_text().strip())
            if not match:
                raise RuntimeError("Yerel sürüm bilgisi geçersiz.")
            tag="v"+match[1]
        if (stage/"app/version.py").read_text().strip()!='VERSION = "'+tag[1:]+'"':
            raise RuntimeError("Sürüm etiketi paketle uyuşmuyor.")
        if subprocess.run([sys.executable, "-I", "-B", stage/"app/core/defaults.py"]).returncode:
            sys.exit(1)
        (stage/"update.sh").chmod(0o700)
        if not Path(".env").exists():
            (stage/".env.example").rename(".env")
        (stage/"app").rename("app")
        (stage/"update.sh").rename("update.sh")
        print("Kurulacak sürüm:",tag)

if __name__=="__main__":
    try:
        bootstrap(Path(sys.argv[1]))
    except HTTPError as error:
        sys.exit(f"GitHub HTTP {error.code}. Depo erişimini kontrol edin.")
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        sys.exit(f"Kaynak paketi hazırlanamadı ({type(error).__name__}).")
BOOTSTRAP
    elif [[ ! -e .env && -f .env.example && ( -f app/requirements.txt || -f requirements.txt ) && -f update.sh ]]; then
        (set -C; cat .env.example > .env)
    fi
fi

[[ -f .env && -f app/setup.py && -f update.sh ]] || fail "Uygulama dosyaları veya .env eksik."
[[ -f app/core/defaults.py ]] || fail "app/core/defaults.py eksik."
python3 -I -B app/core/defaults.py
req=app/requirements.txt
[[ -f $req ]] || req=requirements.txt
[[ -f $req ]] || fail "Bağımlılık listesi eksik."
chmod 600 .env
# Aynı portta çalışan eski bir servis varsa yeni hesap veya servis oluşturma.
python3 -I -B -c '
import socket
with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", 8000))
    except OSError:
        raise SystemExit(1)
' || fail "127.0.0.1:8000 kullanılamıyor. Portu kullanan servisi kontrol edin: ss -ltnp 'sport = :8000'"
if (( $# == 0 )); then
    [[ -f app/core/local_access.py ]] || fail "app/core/local_access.py eksik. Kurucu ile uygulama aynı sürümde olmalı."
    grep -Eq '^[[:space:]]*GEMINI_MODEL[[:space:]]*=[[:space:]]*[^#[:space:]]' .env ||
        fail ".env içinde GEMINI_MODEL değerini girip bash install.sh çalıştırın."
    step "[2/5] Python ortamı hazırlanıyor."
    python3 -m venv "$env_dir"
    "$py" -m pip install -r "$req"
    "$py" -m pip check
    echo "Nginx ve yerel erişim kontrol ediliyor."
    "$py" -B -m app.core.local_access --prepare
    step "[3/5] Yönetici hesabı"
    "$py" -B -m app.setup
else
    [[ -x $py && -s data/database/kredi_ekstre.db ]] || fail "Servis için kurulu bir uygulama ve veritabanı gerekiyor."
fi

step "[4/5] $service hazırlanıyor."
home_protection=true
case "$root/" in
    /root/*|/home/*|/run/user/*) home_protection=read-only ;;
esac
# Denetimden sonra oluşturulmuş bir birimin üzerine de yazma.
(umask 022; set -C; cat > "$unit") <<UNIT
[Unit]
Description=Kredi Kartı Ekstre Takibi
After=network.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=exec
User=root
WorkingDirectory=$root
ExecStart=$py -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=$root/data
ProtectHome=$home_protection
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now "$service"

step "[5/5] Yerel servis ve sistem kontrolleri"
for attempt in {1..30}; do
    if "$py" -B -c 'from app.doctor import local_login; raise SystemExit(not local_login())'; then
        break
    fi
    sleep 1
done
"$py" -B -m app.doctor --strict || fail "Servis günlüğü: journalctl -u $service -n 50 --no-pager"
message 32 "Uygulama servisi hazır."
if (( $# == 0 )); then
    if ! "$py" -B -m app.core.local_access --installed; then
        message 33 "[UYARI] Ağ erişimini düzeltip şu komutu çalıştırın: $env_dir/bin/python -B -m app.core.local_access" >&2
        exit 1
    fi
fi
if [[ $req == app/requirements.txt && ! -e $source_dir/.git && ! -e $source_dir/.env.example && $(basename -- "$0") == install.sh && $source_script -ef /proc/$$/fd/255 ]]; then
    unlink "$source_script"
fi
