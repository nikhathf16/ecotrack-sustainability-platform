import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.csrf import validate_csrf
from app.core.dependencies import get_current_user
from app.database.dependencies import get_db
from app.environmental_contract.contract import (
    ChargingElectricityInclusion,
    HybridClassification,
    MeasurementQuality,
    PublicTransportService,
    RoadFuelType,
    RoadVehicleType,
    TransportationActivityCode,
    TRANSPORTATION_ACTIVITY_CATALOG,
    VehiclePowertrain,
)
from app.models.user import User
from app.schemas.environmental_activities import (
    EnvironmentalActivityEntries,
    TransportationCapture,
    WaterCapture,
    WasteCapture,
    WastePreview,
)
from app.services.environmental_activity_service import (
    IdempotencyConflict,
    OverlappingWaterReading,
    activity_summary,
    create_user_capture,
    list_user_captures,
    preview_user_calculation,
    serialize_capture,
)


router = APIRouter(prefix="/api/v1/environmental-activities", tags=["environmental activities"])
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,120}$")


def _check_write(request: Request, db: Session, key: str | None) -> str:
    if not validate_csrf(request, db):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    if key is None or not _IDEMPOTENCY_KEY.fullmatch(key):
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    return key


def _save(db: Session, user: User, module: Literal["transportation", "water", "waste"], key: str, payload):
    try:
        row = create_user_capture(db, user, module, key, payload)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OverlappingWaterReading as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return serialize_capture(row)


def _check_preview_csrf(request: Request, db: Session) -> None:
    if not validate_csrf(request, db):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


@router.post("/preview/transportation")
async def preview_transportation(
    payload: TransportationCapture,
    request: Request,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    _check_preview_csrf(request, db)
    return preview_user_calculation(db, "transportation", payload)


@router.post("/preview/water")
async def preview_water(
    payload: WaterCapture,
    request: Request,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    _check_preview_csrf(request, db)
    return preview_user_calculation(db, "water", payload)


@router.post("/preview/waste")
async def preview_waste(
    payload: WastePreview,
    request: Request,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    _check_preview_csrf(request, db)
    return preview_user_calculation(db, "waste", payload)


@router.post("/transportation", status_code=status.HTTP_201_CREATED)
async def capture_transportation(
    payload: TransportationCapture,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = _check_write(request, db, idempotency_key)
    return _save(db, current_user, "transportation", key, payload)


@router.post("/water", status_code=status.HTTP_201_CREATED)
async def capture_water(
    payload: WaterCapture,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = _check_write(request, db, idempotency_key)
    return _save(db, current_user, "water", key, payload)


@router.post("/waste", status_code=status.HTTP_201_CREATED)
async def capture_waste(
    payload: WasteCapture,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = _check_write(request, db, idempotency_key)
    return _save(db, current_user, "waste", key, payload)


@router.get("/entries", response_model=EnvironmentalActivityEntries)
async def environmental_activity_entries(
    module: Literal["transportation", "water", "waste"] | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"entries": [serialize_capture(row) for row in list_user_captures(db, current_user, module)]}


@router.get("/summary")
async def environmental_activity_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return activity_summary(db, current_user)


@router.get("/catalog")
async def environmental_activity_catalog(
    response: Response,
    _current_user: User = Depends(get_current_user),
):
    # Activity definitions change infrequently, but this restriction must take
    # effect immediately after release rather than reusing a cached broad catalog.
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    definitions = [
        {
            "code": code.value,
            "display_name": definition.display_name,
            "allowed_units": [unit.value for unit in definition.allowed_units],
            "allowed_attribute_fields": list(definition.allowed_attribute_fields),
            "required_attribute_fields": list(definition.required_attribute_fields),
            "allowed_services": [service.value for service in definition.allowed_services],
            "measurement_quality_options": [quality.value for quality in definition.measurement_quality_options],
        }
        for code, definition in TRANSPORTATION_ACTIVITY_CATALOG.items()
        if definition.enabled_for_collection and code == TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE
    ]
    return {
        "transportation": definitions,
        "attribute_options": {
            "vehicle_type": [RoadVehicleType.TWO_WHEELER.value, RoadVehicleType.CAR.value],
            "fuel_type": [item.value for item in RoadFuelType],
            "powertrain": [item.value for item in VehiclePowertrain],
            "hybrid_classification": [item.value for item in HybridClassification],
            "service": [item.value for item in PublicTransportService],
            "charging_included_in_household_electricity": [item.value for item in ChargingElectricityInclusion],
        },
        "measurement_quality": [item.value for item in MeasurementQuality],
    }
