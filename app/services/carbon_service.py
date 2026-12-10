from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.carbon import CarbonAssessment, EmissionFactor
from app.models.user import User
from app.schemas.carbon import CarbonAssessmentCreate, CarbonDomain

DOMAINS = tuple(domain.value for domain in CarbonDomain)
SUPPORTED_FACTOR_KEYS = {"grid_electricity_kwh"}
EMISSIONS_QUANTUM = Decimal("0.000001")


class CalculationResult(TypedDict):
    period_start: date
    period_end: date
    activity_data: list[dict[str, str]]
    domain_results: dict[str, dict[str, object]]
    known_emissions_kg_co2: Decimal | None
    total_kg_co2: Decimal | None
    coverage_status: str


def _rounded(value: Decimal) -> Decimal:
    return value.quantize(EMISSIONS_QUANTUM, rounding=ROUND_HALF_UP)


def calculate_electricity_decimal(
    db: Session,
    quantity: Decimal,
    period_start: date,
    period_end: date,
) -> dict[str, object]:
    """Exact internal electricity calculation for derived activity estimates.

    The Carbon API v1 serializer remains unchanged. This helper keeps Decimal
    arithmetic available to other calculation paths that derive kWh from a
    measured quantity and a documented activity intensity.
    """
    factors = list(db.scalars(select(EmissionFactor).where(
        EmissionFactor.factor_code == "grid_electricity_kwh"
    )).all())
    matching = [factor for factor in factors if factor.valid_from is not None
                and factor.valid_to is not None
                and factor.valid_from <= period_start and factor.valid_to >= period_end]
    if len(matching) != 1:
        return {"status": "unavailable", "reason": (
            "no_factor_valid_for_period" if not matching else "multiple_factors_valid_for_period"
        ), "emissions_kg_co2": None, "factor": None}
    factor = matching[0]
    if factor.activity_unit != "kWh" or factor.domain != "home_energy" or factor.emissions_unit != "kgCO2":
        return {"status": "unavailable", "reason": "electricity_factor_incompatible", "emissions_kg_co2": None, "factor": None}
    factor_value = Decimal(str(factor.factor_value))
    emissions = quantity * factor_value
    return {
        "status": "calculated", "emissions_kg_co2": emissions,
        "factor": {
            "id": str(factor.id), "version": factor.version, "value": str(factor_value),
            "activity_unit": factor.activity_unit, "emissions_unit": factor.emissions_unit,
            "geography": factor.geography, "reference_period": factor.reference_period,
            "valid_from": factor.valid_from.isoformat(), "valid_to": factor.valid_to.isoformat(),
            "source_name": factor.source_name, "source_url": factor.source_url,
            "source_version": factor.source_version, "methodology": factor.methodology,
        },
    }


def calculate_assessment(
    db: Session,
    request: CarbonAssessmentCreate,
) -> CalculationResult:
    factors_by_code: dict[str, list[EmissionFactor]] = {}
    for factor in db.scalars(
        select(EmissionFactor).where(EmissionFactor.factor_code.in_(SUPPORTED_FACTOR_KEYS))
    ):
        factors_by_code.setdefault(factor.factor_code, []).append(factor)

    results: dict[str, dict[str, object]] = {}
    all_domains_calculated = True
    total_emissions = Decimal("0")
    any_activity_calculated = False

    for domain in DOMAINS:
        activities = [item for item in request.activities if item.domain.value == domain]
        if not activities:
            results[domain] = {
                "status": "not_provided",
                "known_emissions_kg_co2": None,
                "emissions_kg_co2": None,
            }
            all_domains_calculated = False
            continue

        domain_emissions = Decimal("0")
        activity_results: list[dict[str, object]] = []
        domain_calculated = True
        for activity in activities:
            matching_factors = [
                factor
                for factor in factors_by_code.get(activity.activity_key, [])
                if factor.valid_from is not None
                and factor.valid_to is not None
                and factor.valid_from <= request.period_start
                and factor.valid_to >= request.period_end
            ]
            factor = matching_factors[0] if len(matching_factors) == 1 else None
            if not matching_factors:
                unavailable_reason = "no_factor_valid_for_period"
            elif len(matching_factors) > 1:
                unavailable_reason = "multiple_factors_valid_for_period"
            elif activity.activity_key not in SUPPORTED_FACTOR_KEYS:
                unavailable_reason = "unsupported_activity"
            elif activity.unit != factor.activity_unit:
                unavailable_reason = "activity_unit_mismatch"
            elif activity.domain.value != factor.domain:
                unavailable_reason = "activity_domain_mismatch"
            elif factor.emissions_unit != "kgCO2":
                unavailable_reason = "unsupported_emissions_unit"
            else:
                unavailable_reason = None

            if unavailable_reason is not None:
                activity_results.append(
                    {
                        "activity_key": activity.activity_key,
                        "amount": str(activity.amount),
                        "unit": activity.unit,
                        "status": "unavailable",
                        "reason": unavailable_reason,
                        "emissions_kg_co2": None,
                        "factor": None,
                    }
                )
                domain_calculated = False
                continue

            emissions = activity.amount * Decimal(factor.factor_value)
            domain_emissions += emissions
            total_emissions += emissions
            any_activity_calculated = True
            activity_results.append(
                {
                    "activity_key": activity.activity_key,
                    "amount": str(activity.amount),
                    "unit": activity.unit,
                    "status": "calculated",
                    "emissions_kg_co2": float(_rounded(emissions)),
                    "factor": {
                        "id": str(factor.id),
                        "version": factor.version,
                        "value": float(factor.factor_value),
                        "activity_unit": factor.activity_unit,
                        "emissions_unit": factor.emissions_unit,
                        "geography": factor.geography,
                        "reference_period": factor.reference_period,
                        "valid_from": factor.valid_from.isoformat(),
                        "valid_to": factor.valid_to.isoformat(),
                        "source_name": factor.source_name,
                        "source_url": factor.source_url,
                        "source_version": factor.source_version,
                        "methodology": factor.methodology,
                    },
                }
            )

        if domain_calculated:
            results[domain] = {
                "status": "calculated",
                "known_emissions_kg_co2": float(_rounded(domain_emissions)),
                "emissions_kg_co2": float(_rounded(domain_emissions)),
                "activities": activity_results,
            }
        else:
            results[domain] = {
                "status": "unavailable",
                "known_emissions_kg_co2": (
                    float(_rounded(domain_emissions))
                    if any(item["status"] == "calculated" for item in activity_results)
                    else None
                ),
                "emissions_kg_co2": None,
                "activities": activity_results,
            }
            all_domains_calculated = False

    coverage_status = (
        "complete"
        if all_domains_calculated
        else "partial"
        if any_activity_calculated
        else "unavailable"
    )
    total = (
        _rounded(total_emissions)
        if all_domains_calculated
        else None
    )
    known_emissions = _rounded(total_emissions) if any_activity_calculated else None
    return {
        "period_start": request.period_start,
        "period_end": request.period_end,
        "activity_data": [
            {
                "domain": item.domain.value,
                "activity_key": item.activity_key,
                "amount": str(item.amount),
                "unit": item.unit,
            }
            for item in request.activities
        ],
        "domain_results": results,
        "known_emissions_kg_co2": known_emissions,
        "total_kg_co2": total,
        "coverage_status": coverage_status,
    }


def create_assessment(
    db: Session,
    user: User,
    request: CarbonAssessmentCreate,
) -> CarbonAssessment:
    calculation = calculate_assessment(db, request)
    assessment = CarbonAssessment(
        user_id=user.id,
        period_start=calculation["period_start"],
        period_end=calculation["period_end"],
        activity_data=calculation["activity_data"],
        domain_results=calculation["domain_results"],
        total_kg_co2=calculation["total_kg_co2"],
        coverage_status=calculation["coverage_status"],
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return assessment
