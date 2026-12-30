from functools import lru_cache
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlmodel import Session as GlobalSession
from sqlmodel import create_engine, select

from app.core.account_scope import current_account
from app.core.config import PROJECT_ROOT, SETTINGS
from app.core.locking import file_lock
from app.persistence import (
    models as _models,  # Bütün tabloları SQLModel üstverisine kaydeder.
)
from app.persistence.database_layout import (
    account_database_path,
    account_marker,
    prepare_database,
    prepare_layout,
    require_account_file,
)
from app.persistence.migrations import initialize_schema

DATABASE_URL = SETTINGS.database_url
db_url = make_url(DATABASE_URL)
if db_url.drivername.startswith("sqlite") and db_url.database not in (None, "", ":memory:"):
    db_path = Path(db_url.database)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    db_url = db_url.set(database=str(db_path.absolute()))
connect_args = (
    {"timeout": 30, "check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
)


def _configure_sqlite(dbapi_connection, _):
    from app.statements.validation import bank_order, record_text, statement_period

    dbapi_connection.create_function("bank_order", 1, bank_order)
    dbapi_connection.create_function("record_text", 4, record_text)
    dbapi_connection.create_function("statement_period", 1, statement_period, deterministic=True)
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


engine = create_engine(db_url, echo=False, hide_parameters=True, connect_args=connect_args)
if engine.url.drivername.startswith("sqlite"):
    event.listen(engine, "connect", _configure_sqlite)


@lru_cache(maxsize=32)
def _account_engine(database_path):
    account_engine = create_engine(
        make_url("sqlite:///unused").set(database=str(database_path)),
        poolclass=NullPool,  # Windows üzerinde kapalı hesapların dosyalarını açık tutma.
        hide_parameters=True,
        connect_args={"timeout": 30, "check_same_thread": False},
    )
    event.listen(account_engine, "connect", _configure_sqlite)
    with file_lock("schema"):
        prepare_database(database_path)
        initialize_schema(account_engine)
    return account_engine


def data_engine(bind=engine):
    scope = current_account.get()
    if not scope or scope.is_owner or bind is not engine:
        return bind
    path = account_database_path(main_database_path(bind), scope.id)
    if not path.is_file():
        with GlobalSession(engine) as db:
            marker = db.get(_models.AppSetting, account_marker(scope.id))
            require_account_file(
                path,
                PROJECT_ROOT / SETTINGS.uploads_dir,
                scope.id,
                scope.username,
                marker is not None,
            )
        result = _account_engine(path)
        if not path.is_file():
            raise RuntimeError(f"{path.name} kayboldu. Hesap yedeğini kontrol edin.")
        with GlobalSession(engine) as db:
            db.merge(_models.AppSetting(key=account_marker(scope.id), value="new"))
            db.commit()
        return result
    return _account_engine(path)


def account_exists(user_id):
    user = _models.AppUser
    with GlobalSession(engine) as db:
        return (
            db.exec(
                select(user.id).where(user.id == user_id, user.deletion_pending.is_(False))
            ).first()
            is not None
        )


def main_database_path(bind):
    if bind.url.get_backend_name() == "sqlite" and bind.url.database not in (None, "", ":memory:"):
        return Path(bind.url.database)
    return PROJECT_ROOT / "data/database/kredi_ekstre.db"


class Session(GlobalSession):
    def __init__(self, bind=engine, **kwargs):
        super().__init__(data_engine(bind), **kwargs)


def account_session() -> GlobalSession:
    if current_account.get() is None:
        raise RuntimeError("Hesap bağlamı gerekli.")
    return GlobalSession(data_engine(engine))


def init_db():
    with file_lock("schema"):
        if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (
            None,
            "",
            ":memory:",
        ):
            prepare_layout(
                PROJECT_ROOT,
                main_database_path(engine),
                PROJECT_ROOT / SETTINGS.uploads_dir,
            )
        initialize_schema(engine)


def get_session():
    with Session(engine) as session:
        yield session


def dashboard_revision(session):
    from sqlalchemy import text

    revision = session.exec(
        text("SELECT revision FROM dashboard_revision WHERE id = 1")
    ).scalar_one()
    account = current_account.get()
    permissions = ",".join(sorted(account.disabled_features)) if account else ""
    return f"{revision}:{permissions}"
