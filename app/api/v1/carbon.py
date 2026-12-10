from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.csrf import validate_csrf
from app.database.dependencies import get_db
from app.models.carbon import CarbonAssessment, EmissionFactor
from app.models.user import User
from app.schemas.carbon import (
    CarbonAssessmentCreate,
    CarbonAssessmentRead,
    CarbonCalculationRead,
    CarbonSummaryRead,
    EmissionFactorRead,
    ElectricityPreviewRequest,
)
from app.services.carbon_service import calculate_assessment, calculate_electricity_decimal, create_assessment
from app.services.environmental_activity_service import carbon_assessment_only_clause

router = APIRouter(prefix="/api/v1/carbon", tags=["carbon"])


@router.post("/preview/electricity")
async def preview_electricity(
    payload: ElectricityPreviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    calculation = calculate_electricity_decimal(db, payload.amount, payload.period_start, payload.period_end)
    if calculation["status"] != "calculated":
        return {
            "calculation_status": "unavailable",
            "calculation_reason": calculation.get("reason", "no_factor_valid_for_period"),
            "emissions_kg_co2": None,
            "emissions_unit": "kg CO2",
            "factor": None,
            "period_start": payload.period_start.isoformat(),
            "period_end": payload.period_end.isoformat(),
        }
    return {
        "calculation_status": "calculated",
        "calculation_reason": None,
        "emissions_kg_co2": str(Decimal(calculation["emissions_kg_co2"]).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP,
        )),
        "emissions_unit": "kg CO2",
        "factor": calculation["factor"],
        "period_start": payload.period_start.isoformat(),
        "period_end": payload.period_end.isoformat(),
    }


@router.post(
    "/calculate",
    response_model=CarbonCalculationRead,
    dependencies=[Depends(get_current_user)],
)
async def calculate(
    payload: CarbonAssessmentCreate,
    db: Session = Depends(get_db),
):
    return calculate_assessment(db, payload)


@router.get("/factors", response_model=list[EmissionFactorRead])
async def list_emission_factors(
    db: Session = Depends(get_db),
    period_start: date | None = Query(default=None),
    period_end: date | None = Query(default=None),
):
    if (period_start is None) != (period_end is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="period_start and period_end must be provided together",
        )
    if period_start is None:
        period_start = period_end = date.today()
    if period_end < period_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="period_end must be on or after period_start",
        )

    factors = db.scalars(
        select(EmissionFactor)
        .where(EmissionFactor.is_current.is_(True))
        .order_by(EmissionFactor.domain, EmissionFactor.factor_code)
    )
    response = []
    for factor in factors:
        valid_for_period = bool(
            factor.valid_from is not None
            and factor.valid_to is not None
            and factor.valid_from <= period_start
            and factor.valid_to >= period_end
        )
        item = {
            name: getattr(factor, name)
            for name in EmissionFactorRead.model_fields
            if name not in {"is_catalog_preferred", "is_valid_for_period"}
        }
        item["is_catalog_preferred"] = factor.is_current
        item["is_valid_for_period"] = valid_for_period
        response.append(item)
    return response


@router.get("/summary", response_model=CarbonSummaryRead)
async def assessment_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assessment_filter = (
        CarbonAssessment.user_id == current_user.id,
        carbon_assessment_only_clause(),
    )
    assessment_count = db.scalar(
        select(func.count()).select_from(CarbonAssessment).where(*assessment_filter)
    )
    latest = db.scalar(
        select(CarbonAssessment)
        .where(*assessment_filter)
        .order_by(CarbonAssessment.created_at.desc())
        .limit(1)
    )
    return {
        "assessment_count": assessment_count or 0,
        "latest_assessment": latest,
        "known_emissions_kg_co2": latest.known_emissions_kg_co2 if latest else None,
        "total_kg_co2": latest.total_kg_co2 if latest else None,
        "coverage_status": latest.coverage_status if latest else "unavailable",
    }


@router.post(
    "/assessments",
    response_model=CarbonAssessmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def submit_assessment(
    payload: CarbonAssessmentCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not validate_csrf(request, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")
    assessment = create_assessment(db, current_user, payload)
    return assessment


@router.get("/assessments", response_model=list[CarbonAssessmentRead])
async def list_assessments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assessments = db.scalars(
        select(CarbonAssessment)
        .where(CarbonAssessment.user_id == current_user.id, carbon_assessment_only_clause())
        .order_by(CarbonAssessment.created_at.desc())
    )
    return list(assessments)


@router.get("/assessments/{assessment_id}", response_model=CarbonAssessmentRead)
async def get_assessment(
    assessment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assessment = db.scalar(
        select(CarbonAssessment).where(
            CarbonAssessment.id == assessment_id,
            CarbonAssessment.user_id == current_user.id,
            carbon_assessment_only_clause(),
        )
    )
    if assessment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found")
    return assessment
