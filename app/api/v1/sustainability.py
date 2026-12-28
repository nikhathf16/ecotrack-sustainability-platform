import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.csrf import validate_csrf
from app.core.dependencies import get_current_user
from app.database.dependencies import get_db
from app.models.carbon import CarbonAssessment
from app.models.user import User
from app.schemas.sustainability import (
    MonthlyCheckinCreate,
    PersonalAssessmentCreate,
    RecommendationUpdate,
)
from app.services.environmental_activity_service import PERSONAL_ASSESSMENT_RECORD_TYPE
from app.services.sustainability_service import (
    SustainabilityConflict,
    compare_monthly_checkins,
    create_monthly_checkin,
    create_personal_assessment,
    list_monthly_checkins,
    list_personal_assessments,
    list_recommendations,
    list_recommendation_history,
    sustainability_record_clause,
    update_recommendation,
    presentation_summary_from_saved_snapshot,
)


router = APIRouter(prefix="/api/v1/sustainability", tags=["sustainability"])
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,120}$")


def _check_write(request: Request, db: Session, key: str | None = None) -> str | None:
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    if key is not None and not _IDEMPOTENCY_KEY.fullmatch(key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    return key


def _assessment_response(row: CarbonAssessment) -> dict[str, object]:
    domain_results = dict(row.domain_results)
    activity_snapshot = row.activity_data[0] if isinstance(row.activity_data, list) and row.activity_data and isinstance(row.activity_data[0], dict) else {}
    calculation_summary = activity_snapshot.get("calculation_summary")
    if not isinstance(calculation_summary, dict):
        calculation_summary = {}
    if "total_quantified_emissions_estimate" not in calculation_summary:
        # Legacy rows are summarized from their immutable saved emissions only.
        # This does not rerun a category calculator or modify the stored snapshot.
        calculation_summary = dict(calculation_summary)
        calculation_summary["total_quantified_emissions_estimate"] = presentation_summary_from_saved_snapshot(
            domain_results, row.period_start, row.period_end,
        )
    transport_result = domain_results.get("transport")
    if isinstance(transport_result, dict):
        transport_result = dict(transport_result)
        transport_emissions = transport_result.get("emissions")
        co2_value = (
            transport_emissions
            if transport_result.get("status") in {"calculated", "estimated"}
            and transport_result.get("emissions_unit") == "kgCO2"
            and transport_emissions is not None
            else None
        )
        # Keep this explicit CO2-only field stable for both new and historical
        # snapshots. CO2e results remain in `emissions` with their own unit.
        transport_result["emissions_kg_co2"] = str(co2_value) if co2_value is not None else None
        domain_results["transport"] = transport_result
    return {
        "id": str(row.id),
        "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(),
        "answers": row.activity_data[0]["answers"],
        "profile": row.activity_data[0]["profile"],
        "domain_results": domain_results,
        "calculation_summary": calculation_summary,
        "coverage_status": row.coverage_status,
        "known_emissions_kg_co2": str(row.known_emissions_kg_co2) if row.known_emissions_kg_co2 is not None else None,
        "total_kg_co2": str(row.total_kg_co2) if row.total_kg_co2 is not None else None,
        "recommendations": row.activity_data[0]["recommendations"],
        "created_at": row.created_at.isoformat(),
    }


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def submit_personal_assessment(
    payload: PersonalAssessmentCreate,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = _check_write(request, db, idempotency_key)
    if key is None:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    try:
        row = create_personal_assessment(db, current_user, key, payload)
    except SustainabilityConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _assessment_response(row)


@router.get("/assessments")
async def list_personal_assessment_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = list_personal_assessments(db, current_user)
    return {"assessments": [_assessment_response(row) for row in rows]}


@router.get("/assessments/latest")
async def latest_personal_assessment(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.scalar(
        select(CarbonAssessment)
        .where(
            CarbonAssessment.user_id == current_user.id,
            sustainability_record_clause(PERSONAL_ASSESSMENT_RECORD_TYPE),
        )
        .order_by(CarbonAssessment.created_at.desc(), CarbonAssessment.id.desc())
        .limit(1)
    )
    return {"assessment": _assessment_response(row) if row else None}


@router.get("/recommendations")
async def get_recommendations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"recommendations": list_recommendations(db, current_user)}


@router.get("/recommendations/history")
async def get_recommendation_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"events": list_recommendation_history(db, current_user)}


@router.post("/recommendations/{recommendation_id}")
async def save_recommendation_status(
    recommendation_id: UUID,
    payload: RecommendationUpdate,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = _check_write(request, db, idempotency_key)
    if key is None:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    try:
        result = update_recommendation(db, current_user, recommendation_id, key, payload)
    except SustainabilityConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    return {"recommendation": result}


@router.post("/checkins", status_code=status.HTTP_201_CREATED)
async def submit_monthly_checkin(
    payload: MonthlyCheckinCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _check_write(request, db)
    allowed = {item["id"] for item in list_recommendations(db, current_user)}
    if not set(payload.recommendation_statuses).issubset(allowed):
        raise HTTPException(status_code=422, detail="Check-in contains an unknown recommendation reference")
    try:
        row = create_monthly_checkin(db, current_user, payload)
    except SustainabilityConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    data = row.activity_data[0]
    return {
        "id": str(row.id),
        "month_start": row.period_start.isoformat(),
        "month_end": row.period_end.isoformat(),
        "answers": data["payload"]["answers"],
        "recommendation_statuses": data["payload"]["recommendation_statuses"],
        "coverage_status": row.coverage_status,
        "domain_results": row.domain_results,
    }


@router.get("/checkins")
async def get_monthly_checkins(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"checkins": list_monthly_checkins(db, current_user)}


@router.get("/checkins/comparison")
async def get_monthly_comparison(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return compare_monthly_checkins(db, current_user)
