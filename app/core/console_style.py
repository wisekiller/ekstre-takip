"""Kurulum ve bakım konsolları için bağımlılıksız, yönlendirme dostu renkler."""

import os
import sys

ERROR, OK, WARN, INFO = 31, 32, 33, 36


def _terminal(stream):
    if not stream or not stream.isatty():
        return False
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt
    from ctypes import wintypes

    console = ctypes.windll.kernel32
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    mode = wintypes.DWORD()
    # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    return console.GetConsoleMode(handle, ctypes.byref(mode)) and (
        mode.value & 4 or console.SetConsoleMode(handle, mode.value | 4)
    )


def paint(text, color=INFO, *, stream=None):
    if (
        "NO_COLOR" in os.environ
        or os.getenv("TERM") == "dumb"
        or not _terminal(stream or sys.stdout)
    ):
        return str(text)
    return f"\033[1;{color}m{text}\033[0m"
