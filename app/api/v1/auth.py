from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.csrf import issue_csrf_token, sign_csrf_token, validate_csrf
from app.core.dependencies import get_current_user
from app.core.chat_rate_limit import RateLimiterUnavailable
from app.core.rate_limit import clear_login_failures, is_login_limited, record_login_failure
from app.core.security import hash_token
from app.database.dependencies import get_db
from app.models.session import AuthSession
from app.schemas.auth import LoginRequest, RegisterRequest, UserRead
from app.services.auth_service import (
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    authenticate_user,
    logout_user,
    register_user,
)


router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
settings = get_settings()


def set_auth_cookies(response: JSONResponse, session_token: str, csrf_token: str) -> JSONResponse:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_hours * 3600,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=sign_csrf_token(csrf_token),
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_hours * 3600,
    )
    return response


@router.get("/csrf")
async def csrf(request: Request, db: Session = Depends(get_db)):
    raw_token, signed_token = issue_csrf_token()
    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        record = db.query(AuthSession).filter(
            AuthSession.session_token_hash == hash_token(session_token)
        ).first()
        if record:
            record.csrf_token_hash = hash_token(raw_token)
            db.commit()
    response = JSONResponse({"data": {"csrf_token": raw_token}, "meta": {}, "errors": []})
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=signed_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    return response


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    try:
        user, session_token, _, csrf_token = register_user(db, payload)
    except EmailAlreadyExistsError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email address is already registered")
    response = JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content={
            "data": UserRead.model_validate(user).model_dump(mode="json"),
            "meta": {},
            "errors": [],
        },
    )
    return set_auth_cookies(response, session_token, csrf_token)


@router.post("/login")
async def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")

    key = request.client.host if request.client else "unknown"
    try:
        limited = is_login_limited(key)
    except RateLimiterUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Login protection is temporarily unavailable") from exc
    if limited:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many login attempts")

    try:
        user, session_token, _, csrf_token = authenticate_user(
            db,
            payload,
            request.cookies.get(settings.session_cookie_name),
        )
    except InvalidCredentialsError:
        try:
            record_login_failure(key)
        except RateLimiterUnavailable as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Login protection is temporarily unavailable") from exc
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    try:
        clear_login_failures(key)
    except RateLimiterUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Login protection is temporarily unavailable") from exc
    response = JSONResponse(
        content={
            "data": UserRead.model_validate(user).model_dump(mode="json"),
            "meta": {},
            "errors": [],
        }
    )
    return set_auth_cookies(response, session_token, csrf_token)


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        logout_user(db, session_token)
    response = JSONResponse({"data": {"logged_out": True}, "meta": {}, "errors": []})
    response.delete_cookie(settings.session_cookie_name)
    response.delete_cookie(settings.csrf_cookie_name)
    return response


@router.get("/me")
async def me(current_user=Depends(get_current_user)):
    return {
        "data": UserRead.model_validate(current_user).model_dump(mode="json"),
        "meta": {},
        "errors": [],
    }
