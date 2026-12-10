import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.core.chat_rate_limit import (
    RateLimiterUnavailable,
    consume_rate_limit,
)
from app.core.csrf import validate_csrf
from app.core.dependencies import get_current_user
from app.database.dependencies import get_db
from app.models.chat import ChatMessage
from app.models.user import User
from app.schemas.chat import ChatMessageCreate, ChatMessageRead
from app.services.ai_provider import (
    AIProviderUnavailable,
    DevelopmentMockProvider,
    create_ai_provider,
)
from app.services.chat_service import send_message


router = APIRouter(prefix="/api/v1/chat", tags=["chat"])
logger = logging.getLogger("ecotrack.chat")


@router.get("/history")
def get_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    recent_messages = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(100)
    ).all()
    mode = get_settings().ai_provider
    if mode != "mock" and recent_messages:
        latest_assistant = next(
            (message for message in recent_messages if message.role == "assistant"),
            None,
        )
        if latest_assistant and latest_assistant.content.startswith(
            "[Development mock - not AI-generated]"
        ):
            mode = "mock_fallback"
    return {
        "data": [
            ChatMessageRead.model_validate(message).model_dump(mode="json")
            for message in reversed(recent_messages)
        ],
        "mode": mode,
        "meta": {},
        "errors": [],
    }


@router.post("/messages")
async def post_message(
    payload: ChatMessageCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")

    settings = get_settings()
    user_key = f"ecotrack:rate-limit:chat:{current_user.id}"
    try:
        rate_limit = await run_in_threadpool(
            consume_rate_limit,
            user_key,
            settings.rate_limit_chat_per_minute,
        )
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting service is unavailable",
        ) from exc
    if not rate_limit.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Chat rate limit exceeded. Please try again later.",
            headers={"Retry-After": str(rate_limit.retry_after)},
        )

    response_mode = settings.ai_provider
    try:
        user_message, assistant_message = await send_message(
            db,
            current_user,
            payload.content,
            create_ai_provider(settings),
        )
    except AIProviderUnavailable as exc:
        logger.warning("Chat provider request failed (%s)", type(exc).__name__)
        if settings.ai_provider == "mock":
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Chat assistant is temporarily unavailable",
            ) from exc
        try:
            user_message, assistant_message = await send_message(
                db,
                current_user,
                payload.content,
                DevelopmentMockProvider(),
            )
            response_mode = "mock_fallback"
        except AIProviderUnavailable as fallback_exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Chat assistant is temporarily unavailable",
            ) from fallback_exc

    return {
        "data": {
            "user_message": ChatMessageRead.model_validate(user_message).model_dump(mode="json"),
            "assistant_message": ChatMessageRead.model_validate(assistant_message).model_dump(mode="json"),
            "mode": response_mode,
        },
        "meta": {},
        "errors": [],
    }


@router.delete("/history")
def delete_history(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    db.execute(delete(ChatMessage).where(ChatMessage.user_id == current_user.id))
    db.commit()
    return {"data": {"deleted": True}, "meta": {}, "errors": []}
