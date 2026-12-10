from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.chat_rate_limit import (
    RateLimiterUnavailable,
    consume_rate_limit,
)
from app.core.csrf import validate_csrf
from app.core.dependencies import get_current_user
from app.database.dependencies import get_db
from app.database.schema_status import (
    REQUIRED_HOUSEHOLD_MIGRATION,
    household_schema_available,
)
from app.models.user import User
from app.schemas.household import (
    HouseholdCreate,
    HouseholdUpdate,
    InvitationCreate,
    MembershipUpdate,
    OwnershipTransferRequest,
)
from app.services import household_service
from app.services.household_service import HouseholdOperationError


_INVITATION_LIMIT = 10
_INVITATION_LIMIT_PREFIX = "ecotrack:rate-limit:household-invitations:"


def require_household_schema(db: Session = Depends(get_db)) -> None:
    if not household_schema_available(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Household functionality is unavailable until migration "
                f"{REQUIRED_HOUSEHOLD_MIGRATION}_household_foundation is applied"
            ),
        )


router = APIRouter(
    prefix="/api/v1",
    tags=["households"],
    dependencies=[Depends(require_household_schema)],
)


def _validate_csrf(request: Request, db: Session) -> None:
    if not validate_csrf(request, db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token",
        )


def _call(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except HouseholdOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def _envelope(data):
    return {"data": data, "meta": {}, "errors": []}


def _json_model(value):
    return value.model_dump(mode="json")


@router.post("/households", status_code=status.HTTP_201_CREATED)
def post_household(
    payload: HouseholdCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    household = _call(
        household_service.create_household,
        db,
        current_user.id,
        payload,
    )
    return _envelope(_json_model(household))


@router.get("/households")
def get_households(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    households = household_service.list_households(db, current_user.id)
    return _envelope([_json_model(household) for household in households])


@router.get("/households/{household_id}")
def get_household(
    household_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    household = _call(
        household_service.get_household,
        db,
        current_user.id,
        household_id,
    )
    return _envelope(_json_model(household))


@router.patch("/households/{household_id}")
def patch_household(
    household_id: UUID,
    payload: HouseholdUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    household = _call(
        household_service.update_household,
        db,
        current_user.id,
        household_id,
        payload,
    )
    return _envelope(_json_model(household))


@router.get("/households/{household_id}/members")
def get_household_members(
    household_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    members = _call(
        household_service.list_members,
        db,
        current_user.id,
        household_id,
    )
    return _envelope([_json_model(member) for member in members])


@router.patch("/households/{household_id}/members/{membership_id}")
def patch_household_member(
    household_id: UUID,
    membership_id: UUID,
    payload: MembershipUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    member = _call(
        household_service.update_membership,
        db,
        current_user.id,
        household_id,
        membership_id,
        payload,
    )
    return _envelope(_json_model(member))


@router.delete(
    "/households/{household_id}/members/{membership_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_household_member(
    household_id: UUID,
    membership_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    _call(
        household_service.revoke_membership,
        db,
        current_user.id,
        household_id,
        membership_id,
    )
    return None


@router.post("/households/{household_id}/invitations", status_code=status.HTTP_202_ACCEPTED)
def post_household_invitation(
    household_id: UUID,
    payload: InvitationCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    rate_key = f"{_INVITATION_LIMIT_PREFIX}{current_user.id}"
    try:
        rate_limit = consume_rate_limit(rate_key, _INVITATION_LIMIT)
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting service is unavailable",
        ) from exc
    if not rate_limit.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Invitation request limit exceeded. Please try again later.",
            headers={"Retry-After": str(rate_limit.retry_after)},
        )
    _call(
        household_service.create_invitation,
        db,
        current_user.id,
        household_id,
        payload,
    )
    return _envelope(
        {
            "message": (
                "If the account is eligible, an invitation has been created."
            )
        }
    )


@router.get("/households/{household_id}/invitations")
def get_household_invitations(
    household_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitations = _call(
        household_service.list_household_invitations,
        db,
        current_user.id,
        household_id,
    )
    return _envelope([_json_model(invitation) for invitation in invitations])


@router.get("/invitations")
def get_invitation_inbox(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitations = household_service.list_invitation_inbox(db, current_user.id)
    return _envelope([_json_model(invitation) for invitation in invitations])


@router.get("/invitations/{invitation_id}")
def get_invitation(
    invitation_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitation = _call(
        household_service.get_invitation_for_recipient,
        db,
        current_user.id,
        invitation_id,
    )
    return _envelope(_json_model(invitation))


@router.post("/invitations/{invitation_id}/accept")
def post_accept_invitation(
    invitation_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    invitation = _call(
        household_service.accept_invitation,
        db,
        current_user.id,
        invitation_id,
    )
    return _envelope(_json_model(invitation))


@router.post("/invitations/{invitation_id}/reject")
def post_reject_invitation(
    invitation_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    invitation = _call(
        household_service.reject_invitation,
        db,
        current_user.id,
        invitation_id,
    )
    return _envelope(_json_model(invitation))


@router.delete("/households/{household_id}/invitations/{invitation_id}")
def delete_revoke_invitation(
    household_id: UUID,
    invitation_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    invitation = _call(
        household_service.revoke_invitation,
        db,
        current_user.id,
        household_id,
        invitation_id,
    )
    return _envelope(_json_model(invitation))


@router.post("/households/{household_id}/transfer-ownership")
def post_transfer_ownership(
    household_id: UUID,
    payload: OwnershipTransferRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _validate_csrf(request, db)
    household = _call(
        household_service.transfer_ownership,
        db,
        current_user.id,
        household_id,
        payload.target_membership_id,
    )
    return _envelope(_json_model(household))
