"""İlk kurulumda tarayıcı adresini hazırla. Uygulama yalnızca loopback'te kalır."""

import hashlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from app.core.console_style import OK, WARN, paint
from app.doctor import ROOT, assets_ok, local_login

SITE = Path("/etc/nginx/conf.d/ekstre-takip.conf")
NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def private_addresses(values):
    result = []
    for value in values.split():
        if ":" in value:
            continue
        ip = IPv4Address(value)
        if any(ip in net for net in NETWORKS) and value not in result:
            result.append(value)
    return result


def addresses():
    options = private_addresses(subprocess.check_output(["hostname", "-I"], text=True))
    if len(options) > 1 and shutil.which("ip"):
        # Yalnız çekirdeğin yönlendirme tablosuna bakar, ağ paketi göndermez.
        route = subprocess.run(
            ["ip", "-4", "route", "get", "192.0.2.1"], capture_output=True, text=True, check=False
        )
        src = re.search(r"\bsrc\s+(\S+)", route.stdout)
        if src and src[1] in options:
            options.remove(src[1])
            options.insert(0, src[1])
    return options


def port_free():
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", 80))
        except OSError:
            return False
        return True


def prepare():
    installed = shutil.which("nginx")
    if not port_free() and (
        not installed
        or subprocess.run(["systemctl", "is-active", "--quiet", "nginx"], check=False).returncode
    ):
        raise RuntimeError("80 numaralı port başka bir servis tarafından kullanılıyor.")
    if not installed:
        run("apt-get", "install", "-y", "nginx")
    run("nginx", "-t")
    print(paint("[OK]", OK), "Nginx")


def site_text(ip, upload_mb):
    rules = f"""server {{
    listen 80;
    server_name {ip};
    if ($host != {ip}) {{ return 404; }}
    if ($server_addr != {ip}) {{ return 404; }}
    allow 10.0.0.0/8;
    allow 172.16.0.0/12;
    allow 192.168.0.0/16;
    deny all;
    access_log off;
    client_max_body_size {upload_mb + 1}m;
    location / {{
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Ekstre-Local-HTTP 1;
        proxy_set_header CF-Connecting-IP "";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
    }}
}}
"""
    return f"# ekstre-takip: {ROOT}\n# {hashlib.sha256(rules.encode()).hexdigest()}\n{rules}"


def run(*args):
    subprocess.run(args, check=True, umask=0o022)


def managed_site():
    if SITE.is_symlink() or SITE.resolve() != SITE:
        raise RuntimeError(f"Beklenmeyen Nginx dosya yolu: {SITE}")
    if not SITE.exists():
        return None
    data = SITE.read_bytes()
    owner, _, rest = data.partition(b"\n")
    digest, _, rules = rest.partition(b"\n")
    if (
        owner != f"# ekstre-takip: {ROOT}".encode()
        or digest != b"# " + hashlib.sha256(rules).hexdigest().encode()
    ):
        raise RuntimeError(f"{SITE} başka bir kuruluma ait veya elle düzenlenmiş. Dosya korundu.")
    return data


def write_site(content, previous):
    with tempfile.TemporaryDirectory(dir=SITE.parent) as folder:
        tmp = Path(folder) / "site"
        tmp.write_bytes(content)
        if previous is None:
            SITE.hardlink_to(tmp)
        elif managed_site() == previous:
            tmp.replace(SITE)
        else:
            raise RuntimeError("Nginx ayarları değişti. İşlem durduruldu.")


def verify_assets(ip):
    if not assets_ok(ip, 80):
        raise RuntimeError(
            "Nginx üzerindeki /static/ ve /resources/ yönlendirmelerini kontrol edin."
        )


def install_nginx(ip, content, previous):
    write_site(content, previous)
    applied = False
    try:
        run("nginx", "-t")
        applied = True
        run("systemctl", "enable", "--now", "nginx")
        run("systemctl", "reload", "nginx")
        for _ in range(10):
            if local_login(ip, 80):
                verify_assets(ip)
                return
            time.sleep(0.3)
        raise RuntimeError("Nginx üzerinden giriş ekranı doğrulanamadı.")
    except BaseException:
        if managed_site() == content:
            if previous is None:
                SITE.unlink()
            else:
                write_site(previous, content)
            if applied:
                run("systemctl", "reload", "nginx")
        raise


def show_access(ip, installed):
    if installed:
        print("Gemini API anahtarını Ayarlar → Entegrasyonlar bölümünden yönetebilirsiniz.")
    print("\n" + "─" * 54)
    if installed:
        print(paint("Kurulum tamamlandı.", OK))
    if not ip:
        print("Tarayıcınızdan alan adınızın HTTPS adresini açın.")
        return
    print("Aynı ağdaki tarayıcınızdan şu adrese erişebilirsiniz.")
    address = f"Uygulama adresi: http://{ip}"
    print("\n" + paint(address, OK))


def configure(https, upload_mb, *, installed=False):
    if https:
        print("Aynı sunucudaki HTTPS tüneli veya ters vekil için hedef: http://127.0.0.1:8000")
        print("Kurucu sertifika oluşturmaz.")
        show_access(None, installed)
        return
    options = addresses()
    if not options:
        raise RuntimeError("Yerel ağ için özel bir IPv4 adresi bulunamadı.")
    ip = options[0]
    previous = managed_site()
    content = site_text(ip, upload_mb).encode()
    if previous in (None, content) and local_login(ip, 80):
        verify_assets(ip)
    else:
        install_nginx(ip, content, previous)
    print(paint("[UYARI]", WARN), "HTTP şifrelenmez. Yalnızca güvenilir yerel ağlarda kullanın.")
    print("HTTPS için README'deki HTTPS adımlarını izleyin.")
    show_access(ip, installed)


def main():
    try:
        if sys.argv[1:] == ["--prepare"]:
            prepare()
        else:
            from app.core.config import SETTINGS

            configure(SETTINGS.https, SETTINGS.max_upload_mb, installed="--installed" in sys.argv)
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        sys.exit(f"Tarayıcı erişimi hazırlanamadı. {error}")


if __name__ == "__main__":
    main()
