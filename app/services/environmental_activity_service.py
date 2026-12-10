from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carbon import CarbonAssessment
from app.models.user import User
from app.schemas.environmental_activities import (
    TransportationCapture,
    WaterCapture,
    WasteCapture,
    WastePreview,
)


CAPTURE_RECORD_TYPE = "environmental_activity_capture"
CAPTURE_CONTRACT_VERSION = "environmental-activity-capture.1"
PERSONAL_ASSESSMENT_RECORD_TYPE = "personal_carbon_assessment"
WATER_ALL_SCOPE = "ALL"
SUPPORTED_MODULES = {"transportation", "water", "waste"}


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different capture payload."""


class OverlappingWaterReading(ValueError):
    """A water category already has a reading covering part of this period."""


def is_environmental_capture(assessment: CarbonAssessment) -> bool:
    metadata = assessment.domain_results.get("capture_metadata")
    return isinstance(metadata, dict) and metadata.get("record_type") == CAPTURE_RECORD_TYPE


def carbon_assessment_only_clause():
    marker = CarbonAssessment.domain_results["capture_metadata"]["record_type"].as_string()
    # Carbon API v1 retains its original record set: historical calculator rows are
    # untagged. New environmental snapshots use explicit markers and remain isolated.
    return marker.is_(None)


def environmental_capture_only_clause():
    return CarbonAssessment.domain_results["capture_metadata"]["record_type"].as_string() == CAPTURE_RECORD_TYPE


def list_user_captures(
    db: Session,
    user: User,
    module: Literal["transportation", "water", "waste"] | None = None,
) -> list[CarbonAssessment]:
    rows = db.scalars(
        select(CarbonAssessment)
        .where(CarbonAssessment.user_id == user.id, environmental_capture_only_clause())
        .order_by(CarbonAssessment.period_start.desc(), CarbonAssessment.created_at.desc())
    ).all()
    captures = [row for row in rows if is_environmental_capture(row)]
    if module is not None:
        captures = [
            row for row in captures
            if row.domain_results["capture_metadata"].get("module") == module
        ]
    return captures


def _payload_model(payload: TransportationCapture | WaterCapture | WasteCapture):
    serialized = payload.model_dump(mode="json")
    # Preserve the pre-breakdown payload shape when callers omit these optional
    # waste details, including idempotent retries of existing requests.
    if isinstance(payload, WasteCapture) and serialized.get("waste_material_breakdown") is None:
        serialized.pop("waste_material_breakdown", None)
    return serialized


def _capture_calculation(db: Session, module: str, payload: dict[str, object], period_start: date, period_end: date) -> dict[str, object]:
    """Run the existing assessment calculator for this new immutable capture."""
    # Local import avoids the module cycle: sustainability_service also imports
    # the record-type constant from this service.
    from app.schemas.sustainability import CategoryAnswer
    from app.services.sustainability_service import _transport_estimate, _water_estimate, _waste_estimate

    if module == "transportation":
        answer_payload = payload.get("answer", {})
        answer_payload = answer_payload if isinstance(answer_payload, dict) else {}
        quantity_payload = answer_payload.get("quantity", {})
        quantity_payload = quantity_payload if isinstance(quantity_payload, dict) else {}
        attributes = answer_payload.get("attributes", {})
        attributes = attributes if isinstance(attributes, dict) else {}
        activity_code = answer_payload.get("activity_code")
        if activity_code == "transportation.road_fuel_consumed" and attributes.get("fuel_type") not in {"petrol", "diesel", "cng"}:
            reason = "fuel_type_not_supported_for_emissions_estimate"
            amount = quantity_payload.get("value")
            unit = quantity_payload.get("unit")
            return {
                "status": "unavailable", "reason": reason, "emissions": None,
                "metric": None, "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
                "activities": [{"activity_key": activity_code, "amount": amount, "unit": unit,
                                "status": "unavailable", "reason": reason, "emissions": None, "factor": None}],
            }
        powertrain = attributes.get("powertrain")
        if activity_code == "transportation.personal_road_vehicle_distance":
            # The current distance method is deliberately restricted to petrol
            # two-wheelers. Keep unsupported selected powertrains as captured
            # activity, but do not pass an invalid two-wheeler fuel pairing to
            # the assessment answer model.
            fuel_type = "petrol" if powertrain == "petrol" else None
        else:
            fuel_type = attributes.get("fuel_type") or (powertrain if powertrain in {"petrol", "diesel", "cng"} else None)
        category_answer = CategoryAnswer(
            status="provided",
            quantity=quantity_payload.get("value"),
            unit=quantity_payload.get("unit"),
            activity_code=activity_code,
            fuel_type=fuel_type,
            vehicle_type=(
                attributes.get("vehicle_type")
                if activity_code == "transportation.personal_road_vehicle_distance"
                else None
            ),
            fuel_efficiency_km_per_litre=payload.get("mileage_km_per_litre"),
            ev_charging_in_household_electricity=attributes.get("charging_included_in_household_electricity"),
        )
        result = _transport_estimate(db, period_start, period_end, category_answer)
    elif module == "water":
        measured_quantity = Decimal(str(payload.get("quantity")))
        input_unit = payload.get("unit")
        quantity_litres = measured_quantity * Decimal("1000") if input_unit == "kL" else measured_quantity
        category_answer = CategoryAnswer(
            status="provided", quantity=quantity_litres, unit="L",
            water_system=payload.get("water_system", "unknown"),
        )
        result = _water_estimate(db, period_start, period_end, category_answer)
        activities = result.get("activities")
        if isinstance(activities, list) and activities and isinstance(activities[0], dict):
            activities[0]["input_quantity"] = str(measured_quantity)
            activities[0]["input_unit"] = input_unit
            activities[0]["normalized_quantity_litres"] = str(quantity_litres)
    else:
        category_answer = CategoryAnswer(
            status="provided", quantity=payload.get("quantity"), unit=payload.get("unit"),
            waste_category=payload.get("category"), waste_treatment=payload.get("treatment"),
            waste_material_breakdown=payload.get("waste_material_breakdown"),
        )
        result = _waste_estimate(period_start, period_end, category_answer)

    # Normalize old category-calculator response shapes at the capture boundary.
    # Null means unavailable and is never converted to a numeric zero.
    result.setdefault("emissions", result.get("emissions_kg_co2"))
    result.setdefault("emissions_unit", None)
    result.setdefault("metric", None)
    result.setdefault("period_start", period_start.isoformat())
    result.setdefault("period_end", period_end.isoformat())
    result.setdefault("activities", [])
    return result


def create_user_capture(
    db: Session,
    user: User,
    module: Literal["transportation", "water", "waste"],
    idempotency_key: str,
    payload: TransportationCapture | WaterCapture | WasteCapture,
) -> CarbonAssessment:
    if module not in SUPPORTED_MODULES:
        raise ValueError("unsupported environmental activity module")

    serialized = _payload_model(payload)
    entry_id = uuid5(NAMESPACE_URL, f"ecotrack:capture:{user.id}:{idempotency_key}")
    existing = db.scalar(
        select(CarbonAssessment).where(
            CarbonAssessment.id == entry_id,
            CarbonAssessment.user_id == user.id,
        )
    )
    if existing is not None:
        metadata = existing.domain_results.get("capture_metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
        if (
            is_environmental_capture(existing)
            and metadata.get("module") == module
            and existing.activity_data[0].get("payload") == serialized
        ):
            return existing
        raise IdempotencyConflict("Idempotency-Key was already used for another activity")

    period_start, period_end = _period(module, payload)
    calculation = _capture_calculation(db, module, serialized, period_start, period_end)
    calculation_status = calculation.get("status", "unavailable")
    activities = calculation.get("activities")
    first_activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
    calculation_reason = calculation.get("reason") or first_activity.get("reason")

    if module == "water":
        for prior in list_user_captures(db, user, "water"):
            prior_entry = prior.activity_data[0]
            prior_payload = prior_entry.get("payload", {})
            if prior_payload.get("category") != serialized.get("category"):
                continue
            overlaps = payload.period_start <= prior.period_end and payload.period_end >= prior.period_start
            if overlaps:
                raise OverlappingWaterReading(
                    "A saved water reading for this category overlaps the selected period"
                )

    record = CarbonAssessment(
        id=entry_id,
        user_id=user.id,
        period_start=period_start,
        period_end=period_end,
        activity_data=[{
            "record_type": CAPTURE_RECORD_TYPE,
            "contract_version": CAPTURE_CONTRACT_VERSION,
            "module": module,
            "payload": serialized,
        }],
        domain_results={
            module: calculation,
            "capture_metadata": {
                "record_type": CAPTURE_RECORD_TYPE,
                "module": module,
                "calculation_status": calculation_status,
                "calculation_reason": calculation_reason,
            }
        },
        total_kg_co2=None,
        coverage_status="unavailable",
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = db.scalar(
            select(CarbonAssessment).where(
                CarbonAssessment.id == entry_id,
                CarbonAssessment.user_id == user.id,
            )
        )
        if duplicate is not None and is_environmental_capture(duplicate):
            metadata = duplicate.domain_results.get("capture_metadata", {})
            if not isinstance(metadata, dict):
                metadata = {}
            if metadata.get("module") == module and duplicate.activity_data[0].get("payload") == serialized:
                return duplicate
            raise IdempotencyConflict("Idempotency-Key was already used for another activity")
        raise
    db.refresh(record)
    return record


def preview_user_calculation(
    db: Session,
    module: Literal["transportation", "water", "waste"],
    payload: TransportationCapture | WaterCapture | WasteCapture | WastePreview,
) -> dict[str, object]:
    """Calculate a transient category preview without creating or changing records."""
    if module not in SUPPORTED_MODULES:
        raise ValueError("unsupported environmental activity module")
    serialized = payload.model_dump(mode="json")
    period_start, period_end = _period(module, payload)
    calculation = _capture_calculation(db, module, serialized, period_start, period_end)
    activities = calculation.get("activities")
    first_activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
    return {
        "module": module,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "calculation_status": calculation.get("status", "unavailable"),
        "calculation_reason": calculation.get("reason") or first_activity.get("reason"),
        "calculation_result": calculation,
    }


def _period(module: str, payload: TransportationCapture | WaterCapture | WasteCapture) -> tuple[date, date]:
    if module == "water":
        return payload.period_start, payload.period_end
    return payload.activity_date, payload.activity_date


def serialize_capture(row: CarbonAssessment) -> dict[str, object]:
    entry = row.activity_data[0]
    metadata = row.domain_results.get("capture_metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    # Legacy snapshots without calculation metadata remain unavailable; new
    # snapshots expose their saved result without recalculation.
    calculation_status = metadata.get("calculation_status")
    if calculation_status not in {"calculated", "estimated", "unavailable", "unknown", "not_applicable"}:
        calculation_status = "unavailable"
    calculation_reason = metadata.get("calculation_reason")
    if calculation_status == "unavailable" and not calculation_reason:
        calculation_reason = "no_approved_factor_or_method"
    payload = entry.get("payload", {})
    module = entry.get("module", metadata.get("module"))
    measurement_scope = None
    if module == "water" and isinstance(payload, dict):
        measurement_scope = "whole_use_total" if payload.get("category") == WATER_ALL_SCOPE else "category_specific"
    return {
        "id": str(row.id),
        "module": module,
        "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(),
        "payload": payload,
        "measurement_scope": measurement_scope,
        "calculation_status": calculation_status,
        "calculation_reason": calculation_reason,
        "calculation_result": row.domain_results.get(module) if isinstance(row.domain_results.get(module), dict) else None,
    }


def _decimal_add(target: dict[str, Decimal], key: str, value: object) -> None:
    target[key] += Decimal(str(value))


def _choice_code(value: object, aliases: dict[str, str]) -> str | None:
    """Read canonical codes and their legacy display labels without guessing."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().casefold()
    return aliases.get(normalized)


_WASTE_CATEGORY_ALIASES = {
    "organic_wet": "organic_wet", "organic/wet": "organic_wet", "organic / wet": "organic_wet",
    "dry_recyclable": "dry_recyclable", "dry/recyclable": "dry_recyclable", "dry / recyclable": "dry_recyclable",
    "plastic": "plastic", "paper": "paper", "e_waste": "e_waste", "e-waste": "e_waste",
}
_WASTE_TREATMENT_ALIASES = {
    value: value for value in ("recycled", "composted", "disposed", "reused", "unknown")
}


def _transport_measurement(payload: object) -> tuple[str, str, str, Decimal] | None:
    """Read current and previously stored transportation capture shapes."""
    if not isinstance(payload, dict):
        return None
    answer = payload.get("answer")
    if not isinstance(answer, dict):
        answer = payload
    quantity = answer.get("quantity")
    if isinstance(quantity, dict):
        value = quantity.get("value")
        unit = quantity.get("unit")
    else:
        value = quantity
        unit = answer.get("unit", payload.get("unit"))
    code = answer.get("activity_code", payload.get("activity_code"))
    quality = answer.get("measurement_quality", payload.get("measurement_quality"))
    if not isinstance(code, str) or not code.strip() or not isinstance(unit, str) or not unit.strip():
        return None
    if value is None:
        return None
    try:
        measured = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not measured.is_finite() or measured < 0:
        return None
    # Missing legacy quality is surfaced as unknown, never inferred as measured.
    quality_code = quality if isinstance(quality, str) and quality else "unknown"
    return code, unit, quality_code, measured


def activity_summary(db: Session, user: User) -> dict[str, object]:
    captures = list_user_captures(db, user)
    transport_by_code: dict[str, Decimal] = defaultdict(Decimal)
    transport_monthly: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    transport_unmeasured_count = 0
    water_by_category: dict[str, Decimal] = defaultdict(Decimal)
    water_daily_by_month: dict[str, Decimal] = defaultdict(Decimal)
    water_full_month_readings: dict[str, Decimal] = defaultdict(Decimal)
    water_whole_use_by_period: dict[str, Decimal] = defaultdict(Decimal)
    water_ranges: list[tuple[str, date, date]] = []
    water_overlap_conflict = False
    water_conflict_reason: str | None = None
    waste_by_category: dict[str, Decimal] = defaultdict(Decimal)
    waste_monthly: dict[str, Decimal] = defaultdict(Decimal)
    recycled_kg = Decimal("0")
    water_count = 0
    waste_count = 0
    transport_count = 0

    for row in captures:
        records = row.activity_data if isinstance(row.activity_data, list) else []
        entry = records[0] if records and isinstance(records[0], dict) else {}
        metadata = row.domain_results.get("capture_metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        module = entry.get("module") or metadata.get("module")
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        month = row.period_start.strftime("%Y-%m")
        if module == "transportation":
            answer_payload = payload.get("answer")
            answer_payload = answer_payload if isinstance(answer_payload, dict) else {}
            attributes = answer_payload.get("attributes")
            attributes = attributes if isinstance(attributes, dict) else {}
            activity_code = answer_payload.get("activity_code", payload.get("activity_code"))
            vehicle_type = attributes.get("vehicle_type", payload.get("vehicle_type"))
            # Legacy records remain stored, but this module summary now reflects
            # only the currently supported personal road-vehicle measurements.
            if activity_code != "transportation.personal_road_vehicle_distance" or vehicle_type not in {"two_wheeler", "car"}:
                continue
            transport_count += 1
            measurement = _transport_measurement(payload)
            if measurement is None:
                transport_unmeasured_count += 1
                continue
            code, unit, quality, quantity = measurement
            grouping = f"{code}|{unit}|{quality}"
            _decimal_add(transport_by_code, grouping, quantity)
            _decimal_add(transport_monthly[month], grouping, quantity)
        elif module == "water":
            category = payload["category"]
            try:
                quantity_litres = Decimal(str(payload["quantity"]))
                if payload.get("unit", "L") == "kL":
                    quantity_litres *= Decimal("1000")
            except (InvalidOperation, ValueError, KeyError):
                continue
            if not quantity_litres.is_finite() or quantity_litres < 0:
                continue
            water_count += 1
            for previous_category, previous_start, previous_end in water_ranges:
                overlaps = row.period_start <= previous_end and row.period_end >= previous_start
                if not overlaps:
                    continue
                if category == WATER_ALL_SCOPE or previous_category == WATER_ALL_SCOPE:
                    water_overlap_conflict = True
                    water_conflict_reason = "whole_use_and_category_overlap"
                elif category == previous_category:
                    water_overlap_conflict = True
                    water_conflict_reason = water_conflict_reason or "same_category_period_overlap"
            water_ranges.append((category, row.period_start, row.period_end))
            if category == WATER_ALL_SCOPE:
                period_key = f"{row.period_start.isoformat()}..{row.period_end.isoformat()}"
                _decimal_add(water_whole_use_by_period, period_key, quantity_litres)
            else:
                _decimal_add(water_by_category, category, quantity_litres)
                if payload["period_type"] == "monthly":
                    _decimal_add(water_full_month_readings, month, quantity_litres)
                else:
                    _decimal_add(water_daily_by_month, month, quantity_litres)
        elif module == "waste":
            waste_count += 1
            category = _choice_code(payload.get("category"), _WASTE_CATEGORY_ALIASES)
            treatment = _choice_code(payload.get("treatment"), _WASTE_TREATMENT_ALIASES)
            try:
                quantity = Decimal(str(payload.get("quantity")))
            except (InvalidOperation, ValueError):
                continue
            if category is None or not quantity.is_finite() or quantity < 0:
                continue
            _decimal_add(waste_by_category, category, quantity)
            _decimal_add(waste_monthly, month, quantity)
            if treatment == "recycled" and category != "organic_wet":
                recycled_kg += quantity

    return {
        "transportation": {
            "entry_count": transport_count,
            "unmeasured_entry_count": transport_unmeasured_count,
            "by_activity": [
                {
                    "activity_code": key.split("|", 2)[0],
                    "unit": key.split("|", 2)[1],
                    "measurement_quality": key.split("|", 2)[2],
                    "quantity": str(value),
                }
                for key, value in sorted(transport_by_code.items())
            ],
            "monthly": {
                month: [
                    {
                        "activity_code": key.split("|", 2)[0],
                        "unit": key.split("|", 2)[1],
                        "measurement_quality": key.split("|", 2)[2],
                        "quantity": str(value),
                    }
                    for key, value in sorted(rows.items())
                ]
                for month, rows in sorted(transport_monthly.items())
            },
        },
        "water": {
            "entry_count": water_count,
            "aggregation_status": "conflict" if water_overlap_conflict else ("available" if water_count else "not_assessed"),
            "aggregation_reason": water_conflict_reason,
            "total_litres": str(sum(water_by_category.values(), Decimal("0")) + sum(water_whole_use_by_period.values(), Decimal("0"))) if water_count and not water_overlap_conflict else None,
            "by_category": {key: str(value) for key, value in sorted(water_by_category.items())} if not water_overlap_conflict else {},
            "daily_recorded_litres_by_month": {
                key: str(value) for key, value in sorted(water_daily_by_month.items())
            } if not water_overlap_conflict else {},
            "full_month_readings_litres_by_month": {
                key: str(value) for key, value in sorted(water_full_month_readings.items())
            } if not water_overlap_conflict else {},
            "whole_use_litres_by_period": {
                key: str(value) for key, value in sorted(water_whole_use_by_period.items())
            } if not water_overlap_conflict else {},
        },
        "waste": {
            "entry_count": waste_count,
            "total_kg": str(sum(waste_by_category.values(), Decimal("0"))) if waste_count else None,
            "recycled_kg": str(recycled_kg) if waste_count else None,
            "by_category": {key: str(value) for key, value in sorted(waste_by_category.items())},
            "monthly_kg": {key: str(value) for key, value in sorted(waste_monthly.items())},
        },
        "recent_entries": [serialize_capture(row) for row in captures[:30]],
        "calculation_status": "unavailable",
        "calculation_reason": "no_approved_factor_or_method",
    }
