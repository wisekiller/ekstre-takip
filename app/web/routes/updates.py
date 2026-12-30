"""Administrator-only stable release metadata, without credentials."""

import re
import sys
from threading import Lock
from time import monotonic

import requests
from fastapi import APIRouter, Depends

from app.version import VERSION
from app.web.dependencies import require_admin, require_csrf

router = APIRouter(prefix="/settings", dependencies=[Depends(require_admin)])
_lock = Lock()
_cache = {}


def release_data():
    response = requests.get(
        "https://api.github.com/repositories/1502371158/releases/latest", timeout=(3, 6)
    )
    response.raise_for_status()
    data = response.json()
    tag = data["tag_name"]
    if data["draft"] or data["prerelease"] or not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError
    latest = tag[1:]
    return {
        "latest": latest,
        "available": tuple(map(int, latest.split("."))) > tuple(map(int, VERSION.split("."))),
    }


def _status(force=False):
    with _lock:
        age = monotonic() - _cache.get("time", -float("inf"))
        ttl = 300 if _cache.get("result", {}).get("failed") else 86400
        if age >= (10 if force else ttl):
            try:
                result = release_data()
            except (requests.RequestException, ValueError, TypeError, KeyError):
                result = {"failed": True}
            _cache.update(time=monotonic(), result=result)
        return {"windows": sys.platform == "win32", "current": VERSION, **_cache["result"]}


@router.get("/version")
def version_info():
    return _status()


@router.post("/version", dependencies=[Depends(require_csrf)])
def refresh_version():
    return _status(True)
