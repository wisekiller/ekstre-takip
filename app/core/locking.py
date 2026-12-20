import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from app.core.account_scope import current_account
from app.core.config import PROJECT_ROOT, SETTINGS

_LOCAL_LOCKS = {}
_LOCAL_GUARD = threading.Lock()


@contextmanager
def file_lock(name, blocking=True):
    configured = Path(SETTINGS.locks_dir)
    locks_dir = configured if configured.is_absolute() else PROJECT_ROOT / configured
    account = current_account.get()
    if account and name not in {'auth-users', 'login-rate', 'scheduler', 'schema'}:
        directory = account.directory_name
        locks_dir /= "~global" if directory.casefold() == "global" else directory
    else:
        locks_dir /= "global"
    locks_dir.mkdir(parents=True, exist_ok=True)
    path = locks_dir / f'{name}.lock'
    with _LOCAL_GUARD:
        local = _LOCAL_LOCKS.setdefault(str(path), threading.Lock())
    if not local.acquire(blocking=blocking):
        yield False
        return
    handle = None
    acquired = False
    try:
        handle = open(path, 'a+b')
        if os.name == 'nt':
            import msvcrt
            if handle.seek(0, 2) == 0:
                handle.write(b'0')
                handle.flush()
            handle.seek(0)
            deadline = time.monotonic() + 30
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    acquired = True
                    break
                except OSError as exc:
                    if exc.errno not in (13, 36):
                        raise
                    if not blocking:
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Lock timed out: {name}") from exc
                    time.sleep(0.05)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                acquired = True
            except BlockingIOError:
                pass
        yield acquired
    finally:
        if acquired:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)
        if handle:
            handle.close()
        local.release()


def try_file_lock(name):
    context = file_lock(name, blocking=False)
    if context.__enter__():
        return context
    context.__exit__(None, None, None)
    return None


def release_file_lock(context):
    if context is not None:
        context.__exit__(None, None, None)
