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
from app.core.rate_limit import clear_login_failures, is_login_limited, record_login_failure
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
    try:\n        limited = is_login_limited(client_key)\n    except RateLimiterUnavailable:\n        raw_token = get_or_create_csrf_token(request, db)\n        response = templates.TemplateResponse(\n            request, "login.html",\n            {"request": request, "csrf_token": raw_token, "error": "Login protection is temporarily unavailable. Please try again shortly."},\n            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,\n        )\n        set_csrf_cookie(response, raw_token)\n        return response\n    if limited:
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "login.html",
            {"request": request, "csrf_token": raw_token, "error": "Too many login attempts. Please try later."},
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
        set_csrf_cookie(response, raw_token)
        return response
    try:
        payload = LoginRequest(
            email=str(form.get("email", "")),
            password=str(form.get("password", "")),
        )
        _, session_token, _, session_csrf = authenticate_user(
            db,
            payload,
            request.cookies.get(settings.session_cookie_name),
        )
    except (InvalidCredentialsError, ValidationError):
        record_login_failure(client_key)
        raw_token = get_or_create_csrf_token(request, db)
        response = templates.TemplateResponse(
            request,
            "login.html",
            {
                "request": request,
                "csrf_token": raw_token,
                "error": "Invalid email or password",
                "email": str(form.get("email", "")),
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
        set_csrf_cookie(response, raw_token)
        return response

    clear_login_failures(client_key)
    response = RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    return set_page_auth_cookies(response, session_token, session_csrf)


@router.get("/dashboard")
async def dashboard(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "dashboard.html", "overview")


async def _authenticated_page(
    request: Request,
    db: Session,
    template_name: str,
    active_page: str,
    extra_context: dict[str, object] | None = None,
):
    user = find_optional_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    raw_token = get_or_create_csrf_token(request, db)
    context: dict[str, object] = {
        "request": request,
        "csrf_token": raw_token,
        "current_user": user,
        "chat_mode": settings.ai_provider,
        "active_page": active_page,
    }
    if extra_context:
        context.update(extra_context)
    response = templates.TemplateResponse(
        request,
        template_name,
        context,
    )
    set_csrf_cookie(response, raw_token)
    return response


@router.get("/assessment")
async def personal_assessment_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "personal_assessment.html", "assessment")


@router.get("/recommendations")
async def recommendations_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "recommendations.html", "recommendations")


@router.get("/electricity")
async def electricity_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "electricity.html", "electricity")


@router.get("/transportation")
async def transportation_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "activity_page.html", "transportation", {"activity_module": "transportation"})


@router.get("/water")
async def water_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "activity_page.html", "water", {"activity_module": "water"})


@router.get("/waste")
async def waste_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "activity_page.html", "waste", {"activity_module": "waste"})


@router.get("/assistant")
async def assistant_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "assistant.html", "assistant")


@router.get("/history")
async def history_page(request: Request, db: Session = Depends(get_db)):
    user = find_optional_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    assessments = db.scalars(
        select(CarbonAssessment)
        .where(CarbonAssessment.user_id == user.id, carbon_assessment_only_clause())
        .order_by(CarbonAssessment.created_at.desc())
    ).all()
    return await _authenticated_page(
        request,
        db,
        "history.html",
        "history",
        {
            "assessments": list(assessments),
            "personal_assessments": list_personal_assessments(db, user),
            "checkins": list_monthly_checkins(db, user),
            "recommendations": list_recommendations(db, user),
            "recommendation_history": list_recommendation_history(db, user),
            "activity_records": [serialize_capture(row) for row in list_user_captures(db, user)],
        },
    )


@router.get("/profile")
async def profile_page(request: Request, db: Session = Depends(get_db)):
    user = find_optional_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)

    personal_assessments = list_personal_assessments(db, user)
    latest_personal = personal_assessments[0] if personal_assessments else None
    profile_data: dict[str, object] = {}
    if latest_personal and latest_personal.activity_data:
        saved = latest_personal.activity_data[0]
        candidate = saved.get("profile")
        if isinstance(candidate, dict):
            profile_data = candidate

    carbon_assessments = db.scalars(
        select(CarbonAssessment)
        .where(CarbonAssessment.user_id == user.id, carbon_assessment_only_clause())
        .order_by(CarbonAssessment.created_at.desc())
    ).all()
    return await _authenticated_page(
        request,
        db,
        "profile.html",
        "profile",
        {
            "profile_data": profile_data,
            "personal_assessments": personal_assessments,
            "latest_personal_assessment": latest_personal,
            "latest_category_results": latest_saved_category_results(db, user),
            "carbon_assessments": list(carbon_assessments),
            "checkins": list_monthly_checkins(db, user),
            "monthly_comparison": compare_monthly_checkins(db, user),
            "recommendations": list_recommendations(db, user),
            "recommendation_history": list_recommendation_history(db, user),
            "activity_records": [serialize_capture(row) for row in list_user_captures(db, user)],
        },
    )


@router.get("/checkin")
async def monthly_checkin_page(request: Request, db: Session = Depends(get_db)):
    return await _authenticated_page(request, db, "monthly_checkin.html", "checkin")


@router.post("/logout")
async def logout_form(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    csrf_token = str(form.get("csrf_token", ""))
    if not validate_csrf(request, db, csrf_token):
        return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        logout_user(db, session_token)
    response = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(settings.session_cookie_name)
    response.delete_cookie(settings.csrf_cookie_name)
    return response
