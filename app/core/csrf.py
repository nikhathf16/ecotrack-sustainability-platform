import secrets

from itsdangerous import BadSignature, URLSafeSerializer
from starlette.requests import Request
from sqlalchemy.orm import Session
from fastapi import Response

from app.config import get_settings
from app.core.security import hash_token
from app.models.session import AuthSession


settings = get_settings()
serializer = URLSafeSerializer(
    settings.secret_key.get_secret_value(),
    salt="ecotrack-csrf",
)


def issue_csrf_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    signed_token = serializer.dumps(raw_token)
    return raw_token, signed_token


def sign_csrf_token(raw_token: str) -> str:
    return serializer.dumps(raw_token)


def get_or_create_csrf_token(request: Request, db: Session) -> str:
    signed_cookie = request.cookies.get(settings.csrf_cookie_name)
    if signed_cookie:
        try:
            raw_token = serializer.loads(signed_cookie)
        except BadSignature:
            raw_token = None
        if raw_token:
            session_token = request.cookies.get(settings.session_cookie_name)
            record = None
            if session_token:
                record = db.query(AuthSession).filter(
                    AuthSession.session_token_hash == hash_token(session_token)
                ).first()
            if not record or secrets.compare_digest(record.csrf_token_hash, hash_token(raw_token)):
                return raw_token

    raw_token = secrets.token_urlsafe(32)
    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        record = db.query(AuthSession).filter(
            AuthSession.session_token_hash == hash_token(session_token)
        ).first()
        if record:
            record.csrf_token_hash = hash_token(raw_token)
            db.commit()
    return raw_token


def set_csrf_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=sign_csrf_token(raw_token),
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def validate_csrf(request: Request, db: Session, supplied_token: str | None = None) -> bool:
    csrf_token = supplied_token or request.headers.get("x-csrf-token")
    if not csrf_token:
        return False

    signed_cookie = request.cookies.get(settings.csrf_cookie_name)
    if not signed_cookie:
        return False

    try:
        cookie_token = serializer.loads(signed_cookie)
    except BadSignature:
        return False

    if not secrets.compare_digest(csrf_token, cookie_token):
        return False

    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        record = db.query(AuthSession).filter(
            AuthSession.session_token_hash == hash_token(session_token)
        ).first()
        if record and not secrets.compare_digest(record.csrf_token_hash, hash_token(csrf_token)):
            return False

    return True
