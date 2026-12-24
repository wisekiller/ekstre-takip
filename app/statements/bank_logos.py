"""Hesap logoları PDF arşivinden ve herkese açık görsellerden ayrıdır."""

import re
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.core.account_scope import account_uploads_dir, current_account
from app.core.config import UI_DIR
from app.statements.banks import bank_settings

MAX_LOGO_BYTES = 2 * 1024 * 1024
_icons = ContextVar("bank_icons", default=None)


def valid_logo_key(key):
    return bool(
        re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", key)
        and not re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", key)
    )


def logo_path(key):
    if not current_account.get() or not valid_logo_key(key):
        raise ValueError("Geçersiz banka veya hesap.")
    path = Path(account_uploads_dir()).parent / "images" / f"{key}.png"
    if path.resolve() != path.parent.parent.resolve() / "images" / path.name or path.is_symlink():
        raise ValueError("Geçersiz logo yolu.")
    return path


def default_icon(key):
    logo = bank_settings().get(key, {}).get("logo", "")
    if not valid_logo_key(logo):
        return ""
    name = logo + ".png"
    path = UI_DIR / "images" / name
    return f"/resources/{name}?v={path.stat().st_mtime_ns}" if path.is_file() else ""


def bank_icon(key):
    # Aynı istekte her ekstre ve açılır menü için tekrar diske gitme.
    scope = current_account.get()
    if scope is None:
        return default_icon(key)
    cache = _icons.get()
    if not cache or cache[0] is not scope:
        cache = (scope, {})
        _icons.set(cache)
    if key not in cache[1]:
        cache[1][key] = _resolve_icon(key)
    return cache[1][key]


def _resolve_icon(key):
    if valid_logo_key(key):
        try:
            path = logo_path(key)
            if path.is_file():
                return f"/settings/banks/{key}/logo?v={path.stat().st_mtime_ns}"
        except (OSError, ValueError):
            pass
    return default_icon(key)


def convert_logo(data):
    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as source:
            if max(source.size) > 4096 or getattr(source, "is_animated", False):
                raise ValueError
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((128, 128), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (128, 128))
            canvas.paste(image, ((128 - image.width) // 2, (128 - image.height) // 2))
            output = BytesIO()
            canvas.save(output, format="PNG", optimize=True)
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(
            "En fazla 4096 × 4096 piksel, hareketsiz bir PNG, JPG veya WebP seçin."
        ) from exc


def write_logo(path, data):
    _icons.set(None)
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            name = Path(temp.name)
            temp.write(data)
        name.replace(path)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)
