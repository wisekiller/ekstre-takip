from contextlib import ExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from app.core.config import APP_USER, UPLOADS_DIR
from app.core.permissions import Feature, disabled_features
from app.persistence.database_layout import account_directory


@dataclass(frozen=True)
class AccountScope:
    id: int
    username: str
    role: str
    disabled_features: frozenset[str]

    @property
    def is_owner(self) -> bool:
        return self.username == APP_USER

    @property
    def directory_name(self) -> str:
        return account_directory(self.username)


current_account: ContextVar[AccountScope | None] = ContextVar("current_account", default=None)


class AccountUnavailable(Exception):
    """İşlem başlamadan silinen veya silinmekte olan hesap."""


@contextmanager
def _locked_account(user):
    from app.core.locking import account_access
    from app.persistence.database import account_exists

    scope = AccountScope(
        user.id, user.username, user.role, disabled_features(user.disabled_features)
    )
    with ExitStack() as stack:
        if not scope.is_owner:
            try:
                stack.enter_context(account_access(scope.id))
            except BlockingIOError as exc:
                raise AccountUnavailable from exc
            # Liste okunurken başlayan bir silmeden sonra dizinleri yeniden oluşturma.
            if not account_exists(scope.id):
                raise AccountUnavailable
        yield scope


@contextmanager
def _bind_account(scope):
    token = current_account.set(scope)
    try:
        yield
    finally:
        current_account.reset(token)


@contextmanager
def account_scope(user):
    with _locked_account(user) as scope, _bind_account(scope):
        yield


@asynccontextmanager
async def async_account_scope(user):
    # Kilit ve SQLite işlemlerini olay döngüsünden ayır. ContextVar istekte kalır.
    from starlette.concurrency import run_in_threadpool

    with ExitStack() as stack:
        scope = await run_in_threadpool(stack.enter_context, _locked_account(user))
        with _bind_account(scope):
            yield


def feature_allowed(feature: Feature) -> bool:
    account = current_account.get()
    return account is None or feature.value not in account.disabled_features


def account_uploads_dir() -> str:
    scope = current_account.get()
    if not scope:
        return UPLOADS_DIR
    root = Path(UPLOADS_DIR)
    directory = root / scope.directory_name
    if (directory / "pdf").resolve() != root.resolve() / scope.directory_name / "pdf":
        raise ValueError("Geçersiz hesap dizini.")
    return str(directory / "pdf")
