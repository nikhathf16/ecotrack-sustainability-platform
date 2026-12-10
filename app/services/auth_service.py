from datetime import datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    create_session,
    delete_session,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest


class EmailAlreadyExistsError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


def register_user(db: Session, request: RegisterRequest) -> tuple[User, str, datetime, str]:
    email = str(request.email).strip().lower()
    existing = db.query(User).filter(func.lower(User.email) == email).first()
    if existing:
        raise EmailAlreadyExistsError

    user = User(
        full_name=request.full_name.strip(),
        email=email,
        password_hash=hash_password(request.password),
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
        session_token, expires_at, csrf_token = create_session(db, user.id)
    except IntegrityError:
        db.rollback()
        if db.query(User).filter(func.lower(User.email) == email).first():
            raise EmailAlreadyExistsError
        raise
    db.refresh(user)
    return user, session_token, expires_at, csrf_token


def authenticate_user(
    db: Session,
    request: LoginRequest,
    existing_session_token: str | None = None,
) -> tuple[User, str, datetime, str]:
    email = str(request.email).strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email).first()
    password_matches = verify_password(user.password_hash if user else None, request.password)
    if not user or not user.is_active or not password_matches:
        raise InvalidCredentialsError

    session_token, expires_at, csrf_token = create_session(
        db,
        user.id,
        replace_token=existing_session_token,
    )
    return user, session_token, expires_at, csrf_token


def logout_user(db: Session, session_token: str) -> None:
    delete_session(db, session_token)
