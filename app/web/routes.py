from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.csrf import (
    get_or_create_csrf_token,
    set_csrf_cookie,
    sign_csrf_token,
    validate_csrf,
)
from app.core.chat_rate_limit import RateLimiterUnavailable\nfrom app.core.security import hash_token
from app.core.rate_limit import consume_login_attempt
from app.database.dependencies import get_db
from app.models.session import AuthSession
from app.models.carbon import CarbonAssessment
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services.auth_service import (
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    authenticate_user,
    logout_user,
    register_user,
)
from app.services.environmental_activity_service import (
    carbon_assessment_only_clause,
    list_user_captures,
    serialize_capture,
)
from app.services.sustainability_service import (
    compare_monthly_checkins,
    latest_saved_category_results,
    list_monthly_checkins,
    list_personal_assessments,
    list_recommendation_history,
    list_recommendations,
)


settings = get_settings()
router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")


def set_page_auth_cookies(response: RedirectResponse, session_token: str, csrf_token: str) -> RedirectResponse:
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


def find_optional_user(request: Request, db: Session) -> User | None:
    session_token = request.cookies.get(settings.session_cookie_name)
    if not session_token:
        return None
    record = db.query(AuthSession).filter(
        AuthSession.session_token_hash == hash_token(session_token)
    ).first()
    if not record:
        return None
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        db.delete(record)
        db.commit()
        return None
    user = db.query(User).filter(User.id == record.user_id, User.is_active.is_(True)).first()
    return user


@router.get("/")
async def landing(request: Request, db: Session = Depends(get_db)):
    raw_token = get_or_create_csrf_token(request, db)
    response = templates.TemplateResponse(
        request,
        "index.html",
        {"request": request, "csrf_token": raw_token, "current_user": find_optional_user(request, db)},
    )
    set_csrf_cookie(response, raw_token)
    return response


@router.get("/register")
async def register_page(request: Request, db: Session = Depends(get_db)):
    raw_token = get_or_create_csrf_token(request, db)
    response = templates.TemplateResponse(
        request,
        "register.html",
        {"request": request, "csrf_token": raw_token, "current_user": find_optional_user(request, db)},
    )
    set_csrf_cookie(response, raw_token)
    return response


@router.post("/register")
async def register_form(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    csrf_token = str(form.get("csrf_token", ""))
    if not validate_csrf(request, db, csrf_token):
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "register.html",
            {"request": request, "csrf_token": raw_token, "error": "Invalid security token. Please try again."},
            status_code=status.HTTP_403_FORBIDDEN,
        )
        set_csrf_cookie(response, raw_token)
        return response
    try:
        payload = RegisterRequest(
            full_name=str(form.get("full_name", "")),
            email=str(form.get("email", "")),
            password=str(form.get("password", "")),
        )
        _, session_token, _, session_csrf = register_user(db, payload)
    except EmailAlreadyExistsError:
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "register.html",
            {
                "request": request,
                "csrf_token": raw_token,
                "error": "Email address is already registered",
                "full_name": str(form.get("full_name", "")),
                "email": str(form.get("email", "")),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        set_csrf_cookie(response, raw_token)
        return response
    except ValidationError as exc:
        raw_token = get_or_create_csrf_token(request, db)
        error = "; ".join(
            item["msg"] for item in exc.errors(include_input=False)
        )
        response = templates.TemplateResponse(
            request,
            "register.html",
            {
                "request": request,
                "csrf_token": raw_token,
                "error": error,
                "full_name": str(form.get("full_name", "")),
                "email": str(form.get("email", "")),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        set_csrf_cookie(response, raw_token)
        return response

    response = RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    return set_page_auth_cookies(response, session_token, session_csrf)


@router.get("/login")
async def login_page(request: Request, db: Session = Depends(get_db)):
    raw_token = get_or_create_csrf_token(request, db)
    response = templates.TemplateResponse(
        request,
        "login.html",
        {"request": request, "csrf_token": raw_token, "current_user": find_optional_user(request, db)},
    )
    set_csrf_cookie(response, raw_token)
    return response


@router.post("/login")
async def login_form(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    csrf_token = str(form.get("csrf_token", ""))
    if not validate_csrf(request, db, csrf_token):
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "login.html",
            {"request": request, "csrf_token": raw_token, "error": "Invalid security token. Please try again."},
            status_code=status.HTTP_403_FORBIDDEN,
        )
        set_csrf_cookie(response, raw_token)
        return response
    client_key = request.client.host if request.client else "unknown"
    try:
        rate_limit = consume_login_attempt(client_key)
    except RateLimiterUnavailable:
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request, "login.html",
            {"request": request, "csrf_token": raw_token, "error": "Login protection is temporarily unavailable. Please try again shortly."},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        set_csrf_cookie(response, raw_token)
        return response
    if not rate_limit.allowed:
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "login.html",
            {"request": request, "csrf_token": raw_token, "error": "Too many login attempts. Please try later."},
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
        set_csrf_cookie(response, raw_token)
        return response

