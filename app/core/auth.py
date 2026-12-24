import hashlib
import re
import secrets

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app.persistence.models import AppUser, AuthSession

USERNAME_PATTERN = r"^[a-zA-Z0-9_.-]{3,64}$"


def validate_new_username(username):
    if not re.fullmatch(USERNAME_PATTERN, username):
        raise ValueError(
            "Kullanıcı adı 3–64 karakter olmalı. A-Z, a-z, 0-9, nokta, tire ve alt çizgi kullanın."
        )


def validate_new_password(password, minimum):
    if not minimum <= len(password) <= 1024 or not password.strip():
        raise ValueError(f"Parola {minimum}–1024 karakter olmalı ve yalnızca boşluk içermemeli.")


PASSWORD_HASH_ITERATIONS = 600_000
DUMMY_PASSWORD_HASH = f"{PASSWORD_HASH_ITERATIONS}${'00' * 16}${'00' * 32}"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_HASH_ITERATIONS)
    return f"{PASSWORD_HASH_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        iterations, salt_hex, digest_hex = encoded_hash.split("$", 2)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return secrets.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def ensure_app_user(
    engine, username: str, password: str, *, bootstrap: bool, min_password_length: int
) -> bool:
    from app.core.locking import file_lock

    with file_lock("auth-users"), Session(engine) as session:
        users = session.exec(select(AppUser)).all()
        if users:
            owner = next((user for user in users if user.username == username), None)
            if owner is None:
                raise RuntimeError(
                    "APP_USER mevcut kullanıcıyla eşleşmiyor. Otomatik yeni kullanıcı oluşturulmadı."
                )
            owner.role = "admin"
        else:
            if not bootstrap or not password:
                raise RuntimeError(
                    "Boş veritabanı: ilk kullanıcı için APP_BOOTSTRAP=true ve APP_PASS gerekir. Mevcut kurulumda veritabanı yolunu kontrol edin."
                )
            validate_new_username(username)
            validate_new_password(password, min_password_length)
            session.add(
                AppUser(username=username, password_hash=hash_password(password), role="admin")
            )
        session.commit()
        return not users


def account_by_username(engine, username: str):
    with Session(engine) as session:
        return session.exec(
            select(AppUser).where(func.lower(AppUser.username) == username.strip().lower())
        ).first()


def authenticate_user(engine, supplied_username: str, password: str):
    user = account_by_username(engine, supplied_username)
    password_matches = verify_password(
        password, user.password_hash if user else DUMMY_PASSWORD_HASH
    )
    return user if user and user.active and password_matches else None


def update_password(engine, username: str, current_password: str, new_password: str):
    from app.core.locking import file_lock

    with file_lock("auth-users"), Session(engine) as session:
        user = session.exec(select(AppUser).where(AppUser.username == username)).first()
        if not user or not verify_password(current_password, user.password_hash):
            return None
        user.password_hash = hash_password(new_password)
        user.session_version += 1
        session.exec(delete(AuthSession).where(AuthSession.user_id == user.id))
        session.add(user)
        session.commit()
        session.refresh(user)
        return user
