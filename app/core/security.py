import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.session import AuthSession


password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)
settings = get_settings()
_DUMMY_PASSWORD_HASH = password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        matches = password_hasher.verify(password_hash or _DUMMY_PASSWORD_HASH, password)
        return bool(password_hash) and matches
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(
    db: Session,
    user_id: uuid.UUID,
    replace_token: str | None = None,
) -> tuple[str, datetime, str]:
    if replace_token:
        previous_session = db.query(AuthSession).filter(
            AuthSession.session_token_hash == hash_token(replace_token)
        ).first()
        if previous_session:
            db.delete(previous_session)

    raw_session_token = secrets.token_urlsafe(48)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours)
    csrf_token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            session_token_hash=hash_token(raw_session_token),
            user_id=user_id,
            csrf_token_hash=hash_token(csrf_token),
            expires_at=expires_at,
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    return raw_session_token, expires_at, csrf_token


def delete_session(db: Session, raw_session_token: str) -> None:
    record = db.query(AuthSession).filter(
        AuthSession.session_token_hash == hash_token(raw_session_token)
    ).first()
    if record:
        db.delete(record)
        db.commit()
