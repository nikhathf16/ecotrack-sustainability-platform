from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carbon import CarbonAssessment, EmissionFactor
from app.models.user import User
from app.environmental_contract.fuel_factors import SMART_FREIGHT_CENTRE_INDIA_PETROL_WTW
from app.schemas.carbon import AssessmentActivity, CarbonAssessmentCreate, CarbonDomain
from app.schemas.sustainability import (
    AssessmentAnswers,
    CategoryAnswer,
    MonthlyCheckinCreate,
    PersonalAssessmentCreate,
    RecommendationUpdate,
)
from app.services.carbon_service import calculate_assessment, calculate_electricity_decimal
from app.services.environmental_activity_service import (
    CAPTURE_RECORD_TYPE,
    PERSONAL_ASSESSMENT_RECORD_TYPE,
)


PERSONAL_ASSESSMENT_TYPE = PERSONAL_ASSESSMENT_RECORD_TYPE
MONTHLY_CHECKIN_TYPE = "sustainability_monthly_checkin"
RECOMMENDATION_EVENT_TYPE = "sustainability_recommendation_event"
SUSTAINABILITY_CONTRACT_VERSION = "personal-sustainability.1"
RESULT_QUANTUM = Decimal("0.000001")
WATER_KWH_PER_KL = Decimal("1.97")
COMPOST_CH4_KG_PER_KG_WET = Decimal("0.004")
COMPOST_N2O_KG_PER_KG_WET = Decimal("0.00024")
AR6_GWP100_BIOGENIC_CH4 = Decimal("25.3")
AR6_GWP100_N2O = Decimal("267")
RECOMMENDATION_CODES = {
    "led_lighting": "consider_led_lighting",
    "public_transport": "consider_public_transport_for_suitable_trips",
    "water_leak": "repair_known_water_leak",
    "waste_separation": "separate_waste_by_material",
}


class SustainabilityConflict(ValueError):
    """An idempotency key or immutable month snapshot conflicts with saved data."""


def sustainability_record_clause(record_type: str):
    # Newer snapshots carry a queryable marker in domain_results. Older
    # snapshots may only have the record type in their immutable activity JSON.
    # Keep both selectors scoped by user_id in list_sustainability_records.
    return or_(
        CarbonAssessment.domain_results["capture_metadata"]["record_type"].as_string() == record_type,
        CarbonAssessment.activity_data[0]["record_type"].as_string() == record_type,
    )


def list_sustainability_records(
    db: Session,
    user: User,
    record_type: str,
) -> list[CarbonAssessment]:
    rows = db.scalars(
        select(CarbonAssessment)
        .where(
            CarbonAssessment.user_id == user.id,
            sustainability_record_clause(record_type),
        )
        .order_by(CarbonAssessment.period_start.desc(), CarbonAssessment.created_at.desc())
    ).all()
    return list(rows)


def list_personal_assessments(db: Session, user: User) -> list[CarbonAssessment]:
    rows = db.scalars(
        select(CarbonAssessment)
        .where(
            CarbonAssessment.user_id == user.id,
            sustainability_record_clause(PERSONAL_ASSESSMENT_TYPE),
        )
        .order_by(CarbonAssessment.created_at.desc(), CarbonAssessment.id.desc())
    ).all()
    return list(rows)


def latest_saved_category_results(db: Session, user: User) -> dict[str, dict[str, object]]:
    """Return each category's latest owner-scoped saved result without recalculation.

    Personal assessments provide a same-period snapshot for all four categories;
    standalone environmental captures can supersede their respective category.
    Legacy Carbon API assessments contribute electricity only. Monthly check-ins,
    recommendation events, and other records are deliberately excluded.
    """
    rows = db.scalars(
        select(CarbonAssessment)
        .where(CarbonAssessment.user_id == user.id)
        .order_by(CarbonAssessment.created_at.desc())
    ).all()
    latest: dict[str, dict[str, object]] = {}
    domain_keys = {
        "electricity": "home_energy",
        "transportation": "transport",
        "water": "water",
        "waste": "waste",
    }

    def saved_measurement(category: str, source_type: str, data: dict[str, object], row) -> tuple[object, object]:
        if source_type == PERSONAL_ASSESSMENT_RECORD_TYPE:
            answers = data.get("answers")
            answer = answers.get(category, {}) if isinstance(answers, dict) else {}
            if isinstance(answer, dict):
                return answer.get("quantity"), answer.get("unit")
        elif source_type == CAPTURE_RECORD_TYPE:
            payload = data.get("payload")
            if not isinstance(payload, dict):
                return None, None
            if category == "transportation":
                answer = payload.get("answer")
                quantity = answer.get("quantity") if isinstance(answer, dict) else None
                if isinstance(quantity, dict):
                    return quantity.get("value"), quantity.get("unit")
            return payload.get("quantity"), payload.get("unit")
        elif category == "electricity" and isinstance(row.activity_data, list):
            readings = [
                item for item in row.activity_data
                if isinstance(item, dict) and item.get("domain") == "home_energy"
                and item.get("activity_key") == "grid_electricity_kwh"
            ]
            if readings:
                try:
                    total = sum((Decimal(str(item["amount"])) for item in readings), Decimal("0"))
                    return str(total), readings[0].get("unit")
                except (KeyError, InvalidOperation, TypeError, ValueError):
                    return None, readings[0].get("unit")
        return None, None

    for row in rows:
        if not isinstance(row.activity_data, list) or not row.activity_data:
            continue
        data = row.activity_data[0]
        if not isinstance(data, dict):
            continue
        source_type = data.get("record_type")
        if source_type == PERSONAL_ASSESSMENT_RECORD_TYPE:
            categories = domain_keys
        elif source_type == CAPTURE_RECORD_TYPE:
            metadata = row.domain_results.get("capture_metadata")
            module = data.get("module") or (metadata.get("module") if isinstance(metadata, dict) else None)
            category = {"transportation": "transportation", "water": "water", "waste": "waste"}.get(module)
            # Capture snapshots use their module name as the result key
            # ("transportation"), while personal assessments use "transport".
            categories = {category: module} if category else {}
        elif source_type is None:
            categories = {"electricity": "home_energy"}
        else:
            # Monthly check-ins and recommendation-event snapshots are not
            # category-emissions assessments.
            continue

        for category, domain_key in categories.items():
            if category in latest:
                continue
            result = row.domain_results.get(domain_key)
            if not isinstance(result, dict):
                continue
            activities = result.get("activities")
            activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
            quantity, quantity_unit = saved_measurement(category, source_type, data, row)
            status_value = result.get("status", "unavailable")
            value = result.get("emissions")
            unit = result.get("emissions_unit")
            if category == "electricity":
                value = result.get("emissions_kg_co2", result.get("known_emissions_kg_co2", value))
                unit = "kgCO2"
            if status_value in {"calculated", "estimated"} and value is not None:
                display_status = status_value
            else:
                value = None
                display_status = status_value if status_value in {"unknown", "not_applicable"} else "unavailable"
            factor = activity.get("factor") if isinstance(activity, dict) else None
            reason = result.get("reason") or (activity.get("reason") if isinstance(activity, dict) else None)
            latest[category] = {
                "category": category,
                "period_start": row.period_start.isoformat(),
                "period_end": row.period_end.isoformat(),
                "quantity": quantity,
                "quantity_unit": quantity_unit,
                "status": display_status,
                "emissions": value,
                "emissions_unit": unit,
                "reason": reason,
                "factor": factor if isinstance(factor, dict) else {},
                "activity": activity,
                "source_type": source_type or "electricity_assessment",
            }
    return latest


def _answer_domain_status(answer: CategoryAnswer, unavailable_reason: str) -> dict[str, object]:
    if answer.status == "not_applicable":
        return {"status": "not_applicable", "known_emissions_kg_co2": None, "emissions_kg_co2": None}
    if answer.status == "unknown":
        return {"status": "unknown", "known_emissions_kg_co2": None, "emissions_kg_co2": None}
    return {
        "status": "unavailable",
        "known_emissions_kg_co2": None,
        "emissions_kg_co2": None,
        "activities": [{
            "amount": str(answer.quantity),
            "unit": answer.unit,
            "activity_key": answer.activity_code or "measured_activity",
            "status": "unavailable",
            "reason": unavailable_reason,
            "emissions_kg_co2": None,
            "factor": None,
        }],
    }


def _rounded(value: Decimal) -> str:
    return str(value.quantize(RESULT_QUANTUM, rounding=ROUND_HALF_UP))


def _period_valid_fuel_factor(db: Session, fuel_type: str, unit: str, period_start: date, period_end: date):
    factor_code = f"road_fuel_{fuel_type}_{'litre' if unit == 'L' else 'kg'}"
    factors = list(db.scalars(select(EmissionFactor).where(EmissionFactor.factor_code == factor_code)).all())
    matching = [factor for factor in factors if factor.valid_from is not None and factor.valid_to is not None
                and factor.valid_from <= period_start and factor.valid_to >= period_end]
    if (not matching and fuel_type == "petrol" and unit == "L"
            and period_start >= SMART_FREIGHT_CENTRE_INDIA_PETROL_WTW.publication_date):
        # Application adoption rule only; this source has no formal validity dates.
        return SMART_FREIGHT_CENTRE_INDIA_PETROL_WTW, None
    if not matching:
        return None, "no_fuel_factor_valid_for_selected_period"
    if len(matching) != 1:
        return None, "multiple_fuel_factors_valid_for_selected_period"
    factor = matching[0]
    provenance = (factor.source_name, factor.source_url, factor.source_version,
                  factor.version, factor.methodology, factor.geography, factor.reference_period)
    try:
        value = Decimal(str(factor.factor_value))
    except Exception:
        return None, "fuel_factor_value_invalid"
    if (factor.domain != "transport" or factor.activity_unit != unit
            or factor.emissions_unit not in {"kgCO2", "kgCO2e"}
            or not value.is_finite() or value < 0
            or any(not item or not str(item).strip() for item in provenance)
            or "india" not in factor.geography.casefold()):
        return None, "fuel_factor_unit_or_metric_incompatible"
    return factor, None


def _transport_estimate(db: Session, period_start: date, period_end: date, answer: CategoryAnswer) -> dict[str, object]:
    code = answer.activity_code or "measured_activity"
    fuel_quantity = answer.quantity
    fuel_unit = answer.unit
    mileage = None
    estimated_fuel_litres = None
    if code == "transportation.personal_road_vehicle_distance":
        if not (answer.vehicle_type in {"two_wheeler", "car"} and answer.fuel_type == "petrol"):
            reason = "vehicle_fuel_or_type_not_supported_for_distance_estimate"
            return {"status": "unavailable", "reason": reason, "emissions": None, "metric": None,
                    "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
                    "activities": [{"activity_key": code, "amount": str(answer.quantity), "unit": answer.unit,
                                    "status": "unavailable", "reason": reason, "emissions": None, "factor": None}]}
        if answer.fuel_efficiency_km_per_litre is None:
            reason = "user_supplied_fuel_efficiency_required_for_estimate"
            return {"status": "unavailable", "reason": reason, "emissions": None, "metric": None,
                    "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [{
                        "activity_key": code, "amount": str(answer.quantity), "unit": answer.unit,
                        "status": "unavailable", "reason": reason, "vehicle_type": answer.vehicle_type,
                        "fuel_type": answer.fuel_type, "fuel_efficiency_km_per_litre": None,
                        "emissions": None, "factor": None,
                    }]}
        mileage = answer.fuel_efficiency_km_per_litre
        estimated_fuel_litres = answer.quantity / mileage
        fuel_quantity, fuel_unit = estimated_fuel_litres, "L"
    if code in {"transportation.road_fuel_consumed", "transportation.personal_road_vehicle_distance"} and answer.fuel_type in {"petrol", "diesel", "cng"}:
        expected_unit = "kg" if answer.fuel_type == "cng" else "L"
        if fuel_unit != expected_unit:
            return _answer_domain_status(answer, "fuel_quantity_unit_mismatch")
        factor, reason = _period_valid_fuel_factor(db, answer.fuel_type, fuel_unit, period_start, period_end)
        activity_key = code
        activity = {
            "activity_key": activity_key,
            "amount": str(answer.quantity), "unit": answer.unit,
            "status": "unavailable" if reason else "estimated",
            "emissions": None, "emissions_unit": None,
            "fuel_type": answer.fuel_type,
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
        }
        if estimated_fuel_litres is not None:
            activity.update({
                "estimated_fuel_litres": _rounded(estimated_fuel_litres),
                "fuel_efficiency_km_per_litre": str(mileage),
                "fuel_efficiency_status": "user_supplied",
                "fuel_estimation_formula": "measured vehicle_km / user-supplied km_per_litre",
            })
        if reason:
            activity["reason"] = reason
            return {"status": "unavailable", "reason": reason, "emissions": None, "metric": None,
                    "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [activity]}
        emissions = fuel_quantity * Decimal(str(factor.factor_value))
        emissions_unit = factor.emissions_unit
        activity.update({
            "status": "estimated", "emissions": _rounded(emissions), "emissions_unit": emissions_unit,
            "fuel_quantity": str(fuel_quantity), "fuel_unit": fuel_unit,
            "factor": {
                "value": str(factor.factor_value), "activity_unit": factor.activity_unit,
                "emissions_unit": factor.emissions_unit, "domain": factor.domain,
                "geography": factor.geography, "reference_period": factor.reference_period,
                "valid_from": factor.valid_from.isoformat() if factor.valid_from else None,
                "valid_to": factor.valid_to.isoformat() if factor.valid_to else None,
                "source_name": factor.source_name, "source_url": factor.source_url,
                "source_version": factor.source_version, "version": factor.version,
                "methodology": factor.methodology,
                "publication_date": getattr(factor, "publication_date", None).isoformat()
                    if getattr(factor, "publication_date", None) else None,
                "application_period_policy": getattr(factor, "application_period_policy", None),
                "factor_components": getattr(factor, "factor_components", None),
                "accounting_boundary": getattr(factor, "accounting_boundary", None),
            },
        })
        components = getattr(factor, "factor_components", None)
        if emissions_unit == "kgCO2e" and isinstance(components, dict):
            try:
                ttw_factor = Decimal(str(components["ttw_kg_co2e_per_litre"]))
                wtt_factor = Decimal(str(components["wtt_kg_co2e_per_litre"]))
                wtw_factor = Decimal(str(components["wtw_kg_co2e_per_litre"]))
                configured_factor = Decimal(str(factor.factor_value))
                component_values = (ttw_factor, wtt_factor, wtw_factor)
                if (all(item.is_finite() and item >= 0 for item in component_values)
                        and ttw_factor + wtt_factor == wtw_factor
                        and wtw_factor == configured_factor):
                    activity["emissions_components"] = {
                        "ttw_kg_co2e": _rounded(fuel_quantity * ttw_factor),
                        "wtt_kg_co2e": _rounded(fuel_quantity * wtt_factor),
                        "wtw_kg_co2e": _rounded(fuel_quantity * wtw_factor),
                        "fuel_quantity_litres": str(fuel_quantity),
                        "method": "estimated litres multiplied by source-published TTW/WTT/WTW factors; component sum verified against configured WTW factor",
                    }
            except (KeyError, InvalidOperation, TypeError, ValueError):
                # Missing or inconsistent component provenance must not be guessed.
                pass
        if estimated_fuel_litres is not None:
            activity["assumption"] = "Fuel consumption is estimated from the measured distance and user-supplied mileage; it is not measured fuel use."
        return {
            "status": "estimated", "metric": "co2e" if emissions_unit == "kgCO2e" else "co2",
            "emissions": _rounded(emissions), "emissions_unit": emissions_unit,
            "accounting_boundary": getattr(factor, "accounting_boundary", None),
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [activity],
        }
    if code == "transportation.public_intracity_bus_passenger_distance" and answer.unit == "passenger_km":
        return _answer_domain_status(answer, "historical_bus_factor_has_no_validity_interval_for_selected_period")
    if code == "transportation.ev_charging_electricity":
        if answer.ev_charging_in_household_electricity != "no":
            reason = "already_in_household_electricity" if answer.ev_charging_in_household_electricity == "yes" else "ev_electricity_inclusion_unknown"
            return {"status": "unavailable", "reason": reason, "emissions": None, "metric": None, "activities": [{
                "activity_key": code, "amount": str(answer.quantity), "unit": answer.unit,
                "status": "unavailable", "reason": reason, "emissions": None, "factor": None,
            }]}
        electricity = calculate_electricity_decimal(db, answer.quantity, period_start, period_end)
        if electricity["status"] != "calculated":
            reason = electricity.get("reason", "electricity_factor_unavailable")
            return {"status": "unavailable", "reason": reason, "emissions": None, "metric": None, "activities": [{
                "activity_key": code, "amount": str(answer.quantity), "unit": answer.unit,
                "status": "unavailable", "reason": reason, "emissions": None, "factor": None,
            }]}
        emissions = electricity["emissions_kg_co2"]
        return {"status": "estimated", "metric": "co2", "emissions": _rounded(emissions), "emissions_unit": "kgCO2", "activities": [{
            "activity_key": code, "amount": str(answer.quantity), "unit": answer.unit, "status": "estimated", "metric": "co2",
            "emissions": _rounded(emissions), "emissions_unit": "kgCO2", "factor": electricity["factor"],
            "assumption": "Measured charging kWh excluded from household electricity per user's explicit answer.",
        }]}
    return _answer_domain_status(answer, "no_supported_applicable_transport_method")


def _water_estimate(db: Session, period_start: date, period_end: date, answer: CategoryAnswer) -> dict[str, object]:
    if answer.water_system != "bengaluru_centralized_2016_17":
        return _answer_domain_status(answer, "water_system_boundary_not_selected_or_not_supported")
    # Litres -> kL exactly, then use the historical Bengaluru whole-system
    # operational-energy benchmark and the application's date-valid grid factor.
    energy_kwh = answer.quantity * Decimal("0.001") * WATER_KWH_PER_KL
    water_proxy = {
        "water_energy_intensity_kwh_per_kl": str(WATER_KWH_PER_KL),
        "water_source_name": "Energy Sensitive Urban Water Planning in Developing Countries: Bengaluru 2016/17 case study",
        "water_source_url": "https://opus.lib.uts.edu.au/handle/10453/142340",
        "water_source_version": "2016-17-case-study",
        "water_source_author": "Reba Paul",
        "water_source_publisher": "University of Technology Sydney, Institute for Sustainable Futures",
        "water_source_publication_year": 2020,
        "water_reference_period": "2016/17 Bengaluru system study; not validated as current utility performance.",
        "water_valid_from": None,
        "water_valid_to": None,
        "methodology": "Measured litres / 1000 x 1.97 kWh/kL; proxy estimates whole-system operational electricity only.",
        "assumption": "Historical centralized Bengaluru system proxy; not supplier-specific or a current water-supply emissions factor; excludes non-electric fuel.",
        "accounting_boundary": "water_system_operational_electricity_historical_proxy",
    }
    energy_result = calculate_electricity_decimal(db, energy_kwh, period_start, period_end)
    if energy_result["status"] != "calculated":
        reason = energy_result.get("reason", "electricity_factor_unavailable_for_water_period")
        return {"status": "unavailable", "reason": reason, "emissions": None, "emissions_unit": "kgCO2",
                "metric": None, "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [{
            "activity_key": "bengaluru_centralized_water_wastewater_energy", "amount": str(answer.quantity), "unit": "L",
            "status": "unavailable", "reason": reason, "emissions": None,
            "water_energy_proxy_kwh": _rounded(energy_kwh), "factor": water_proxy,
        }]}
    emissions = energy_result["emissions_kg_co2"]
    return {"status": "estimated", "metric": "co2", "emissions": _rounded(emissions), "emissions_unit": "kgCO2",
            "accounting_boundary": "water_system_operational_electricity_historical_proxy",
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [{
        "activity_key": "bengaluru_centralized_water_wastewater_energy", "amount": str(answer.quantity), "unit": "L",
        "status": "estimated", "metric": "co2", "emissions": _rounded(emissions), "emissions_unit": "kgCO2",
        "water_energy_proxy_kwh": _rounded(energy_kwh),
        "factor": water_proxy | {"grid_factor": energy_result["factor"],
                                  "methodology": "L / 1000 x 1.97 kWh/kL x date-valid grid factor kgCO2/kWh."},
    }]}


def _composting_factor_metadata() -> dict[str, object]:
    return {
        "material": "organic_wet",
        "treatment": "composting",
        "ch4_kg_per_kg_wet_waste": str(COMPOST_CH4_KG_PER_KG_WET),
        "n2o_kg_per_kg_wet_waste": str(COMPOST_N2O_KG_PER_KG_WET),
        "factor_units": {"ch4": "kg CH4/kg wet waste", "n2o": "kg N2O/kg wet waste"},
        "gwp100_ch4_non_fossil_ar6": str(AR6_GWP100_BIOGENIC_CH4),
        "gwp100_ch4_non_fossil_ar6_errata_2025": str(AR6_GWP100_BIOGENIC_CH4),
        "gwp100_n2o_ar6_errata_2025": str(AR6_GWP100_N2O),
        "output_metric": "kgCO2e",
        "source_name": "2006 IPCC Guidelines, Volume 5, Chapter 4, Table 4.1 (2015 corrigendum wet-weight N2O EF); IPCC AR6 WGI Table 7.15",
        "source_url": "https://www.ipcc-nggip.iges.or.jp/guidelines/2006gl/vol5",
        "source_publication_year": "2006",
        "corrigendum_name": "9th Corrigenda to the 2006 IPCC Guidelines",
        "corrigendum_publication_date": "2015-07",
        "corrigendum_url": "https://archive.ipcc-nggip.iges.or.jp/public/2006gl/corrigenda9.html",
        "gwp_source_url": "https://www.ipcc.ch/report/ar6/wg1/downloads/report/IPCC_AR6_WGI_Errata.pdf",
        "gwp_source_version": "IPCC Sixth Assessment Report, Working Group I (2021), corrected by version 7 errata dated 2025-10-07",
        "gwp_errata_publication_date": "2025-10-07",
        "source_version": "IPCC-2006-Volume5-Ch4-Table4.1-2015-corrigendum+AR6-GWP100-2025-errata",
        "publication_date": "2006",
        "geography": "Global IPCC default; not India-specific or household-facility specific",
        "methodology": "Wet composted organic waste x CH4/N2O factors converted using AR6 GWP100, including the 7 October 2025 correction to non-fossil CH4 (25.3) and N2O (267).",
        "accounting_boundary": "waste_composting_direct_process_ghg",
        "reference_period": "IPCC default method; not an observation-period-specific facility factor.",
        "valid_from": None,
        "valid_to": None,
        "validity_interval": None,
        "assumption": "Generic IPCC default for wet-weight organic waste reported as composted; this is not India- or household-specific facility monitoring. It estimates direct compost process emissions only and excludes facility-specific measurement, collection/transport, energy use. No avoided-emissions or recycling credit is applied.",
    }


def _waste_estimate(period_start: date, period_end: date, answer: CategoryAnswer) -> dict[str, object]:
    material_detail: dict[str, object] = {}
    composted_organic_kg = answer.quantity
    unquantified_kg = Decimal("0")
    coverage_status = "complete"
    if answer.waste_material_treatments is not None:
        entries = answer.waste_material_treatments
        allocated = sum((entry.quantity_kg for entry in entries), Decimal("0"))
        composted_organic_kg = sum((
            entry.quantity_kg for entry in entries
            if entry.material == "organic_wet" and entry.treatment == "composting"
        ), Decimal("0"))
        unquantified_kg = answer.quantity - composted_organic_kg
        coverage_status = "complete" if composted_organic_kg == answer.quantity else "partial"
        measured: dict[str, str] = {}
        treatment_results: list[dict[str, object]] = []
        for entry in entries:
            measured[entry.material] = str(entry.quantity_kg)
            if entry.material == "organic_wet" and entry.treatment == "composting":
                treatment_results.append({
                    "material": entry.material, "quantity_kg": str(entry.quantity_kg),
                    "treatment": entry.treatment, "status": "estimated",
                    "method": "IPCC default wet-organic composting method; estimated direct process GHG only.",
                    "factor": _composting_factor_metadata(),
                })
                continue
            reason = {
                "recycling": "no_documented_household_recycling_process_factor_or_boundary",
                "landfill": "landfill_method_requires_site_and_historical_waste_stream_data",
                "incineration": "incineration_method_requires_facility_specific_process_and_gas_inputs",
                "unknown": "waste_treatment_not_recorded",
                "composting": "composting_is_supported_only_for_explicitly_measured_organic_wet_material",
            }[entry.treatment]
            if entry.material == "other_unknown":
                reason = "material_composition_not_classified"
            treatment_results.append({
                "material": entry.material, "quantity_kg": str(entry.quantity_kg),
                "treatment": entry.treatment, "status": "unavailable", "reason": reason,
            })
        material_detail = {
            "measured_material_kg": measured,
            "unallocated_material_kg": str(answer.quantity - allocated),
            "calculated_quantity_kg": str(composted_organic_kg),
            "unquantified_quantity_kg": str(unquantified_kg),
            "coverage_status": coverage_status,
            "material_treatment_results": treatment_results,
            "material_breakdown_note": (
                "Only explicitly reported organic/wet mass treated by composting uses the existing IPCC estimate. "
                "Recycling, landfill, incineration, unknown treatment, and unallocated mass have no factor applied "
                "because the required treatment-specific boundary or facility inputs are not available."
            ),
        }
    elif answer.waste_material_breakdown is not None:
        measured = {
            key: str(value)
            for key, value in answer.waste_material_breakdown.model_dump().items()
            if value is not None
        }
        allocated = answer.waste_material_breakdown.measured_total()
        # When a material breakdown is supplied, apply the composting default
        # only to its explicitly measured organic-wet portion. Never apply it
        # to the total or infer the composition of unallocated/non-organic mass.
        composted_organic_kg = answer.waste_material_breakdown.organic_wet_kg or Decimal("0")
        unquantified_kg = answer.quantity - composted_organic_kg
        coverage_status = "complete" if unquantified_kg == 0 else "partial"
        material_detail = {
            "measured_material_kg": measured,
            "unallocated_material_kg": str(answer.quantity - allocated),
            "calculated_quantity_kg": str(composted_organic_kg),
            "unquantified_quantity_kg": str(unquantified_kg),
            "coverage_status": coverage_status,
            "material_breakdown_note": (
                "For composting, an estimate applies only to explicitly measured organic_wet_kg. "
                "no factor is applied to other measured materials or unallocated mass."
            ),
        }
    per_material_treatments = answer.waste_material_treatments is not None
    legacy_compost = answer.waste_category == "organic_wet" and answer.waste_treatment == "composted"
    if not per_material_treatments and not legacy_compost:
        result = _answer_domain_status(answer, "no_supported_waste_category_treatment_method")
        if result["status"] == "unavailable":
            result["reason"] = "no_supported_waste_category_treatment_method"
            result["activities"][0].update(material_detail)
        return result
    has_explicit_compost_entry = per_material_treatments and any(
        entry.material == "organic_wet" and entry.treatment == "composting"
        for entry in answer.waste_material_treatments or []
    )
    if composted_organic_kg == 0 and (
        answer.quantity > 0 or (per_material_treatments and not has_explicit_compost_entry)
    ):
        reason = (
            "no_supported_waste_category_treatment_method" if per_material_treatments
            else "no_measured_organic_wet_mass_available_for_composting_method"
        )
        activity = {
            "activity_key": "material_specific_waste_treatments" if per_material_treatments else "organic_wet_composting",
            "amount": str(answer.quantity), "unit": "kg",
            "status": "unavailable", "reason": reason, "emissions": None,
            "coverage_status": "unavailable", **material_detail,
        }
        return {
            "status": "unavailable", "reason": reason, "emissions": None,
            "metric": None, "emissions_unit": "kgCO2e", "coverage_status": "unavailable",
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
            "activities": [activity],
        }
    methane = composted_organic_kg * COMPOST_CH4_KG_PER_KG_WET
    nitrous = composted_organic_kg * COMPOST_N2O_KG_PER_KG_WET
    emissions = methane * AR6_GWP100_BIOGENIC_CH4 + nitrous * AR6_GWP100_N2O
    return {"status": "estimated", "metric": "co2e", "emissions": _rounded(emissions), "emissions_unit": "kgCO2e",
            "coverage_status": coverage_status,
            "accounting_boundary": "waste_composting_direct_process_ghg",
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(), "activities": [{
        "activity_key": "material_specific_waste_treatments" if per_material_treatments else "organic_wet_composting",
        "amount": str(answer.quantity), "unit": "kg",
        "status": "estimated", "metric": "co2e", "emissions": _rounded(emissions), "emissions_unit": "kgCO2e",
        "calculated_quantity_kg": str(composted_organic_kg),
        "unquantified_quantity_kg": str(unquantified_kg),
        "coverage_status": coverage_status,
        "accounting_boundary": "waste_composting_direct_process_ghg",
        **material_detail,
        "factor": _composting_factor_metadata(),
    }]}


def _grid_factor_identity(factor: object) -> tuple[str, ...] | None:
    if not isinstance(factor, dict) or factor.get("emissions_unit") != "kgCO2":
        return None
    required = (
        "source_name", "source_version", "source_url", "version", "value", "activity_unit",
        "emissions_unit", "geography", "valid_from", "valid_to", "methodology",
    )
    if any(factor.get(key) in (None, "") for key in required):
        return None
    try:
        normalized_value = str(Decimal(str(factor["value"])).normalize())
    except Exception:
        return None
    return tuple(normalized_value if key == "value" else str(factor[key]) for key in required)


def _presentation_factor_provenance(factor: object) -> list[dict[str, str]]:
    """Return saved factor source details for display-only quantified totals."""
    if not isinstance(factor, dict):
        return []
    candidates = [factor]
    if isinstance(factor.get("grid_factor"), dict):
        candidates.append(factor["grid_factor"])
    output: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for candidate in candidates:
        source = candidate.get("source_name") or candidate.get("water_source_name")
        if not isinstance(source, str) or not source.strip():
            continue
        item = {
            key: str(candidate[key])
            for key in ("source_name", "source_version", "version", "source_url", "publication_date", "reference_period", "methodology")
            if candidate.get(key) not in (None, "")
        }
        if "source_name" not in item:
            item["source_name"] = str(source)
        if "source_url" not in item and candidate.get("water_source_url"):
            item["source_url"] = str(candidate["water_source_url"])
        if "source_version" not in item and candidate.get("water_source_version"):
            item["source_version"] = str(candidate["water_source_version"])
        identity = (item.get("source_name", ""), item.get("version", item.get("source_version", "")), item.get("source_url", ""))
        if identity not in seen:
            seen.add(identity)
            output.append(item)
    return output


def _total_quantified_emissions_estimate(
    category_results: dict[str, dict[str, object]],
    domain_results: dict[str, object],
    period_start: date,
    period_end: date,
) -> dict[str, object]:
    """Sum saved category results for presentation; this is not the strict footprint gate."""
    category_order = ("electricity", "transportation", "water", "waste")
    sources = {"electricity": "home_energy", "transportation": "transport", "water": "water", "waste": "waste"}
    start_text, end_text = period_start.isoformat(), period_end.isoformat()
    contributions: list[dict[str, object]] = []
    excluded: list[dict[str, str]] = []
    total = Decimal("0")

    for category in category_order:
        item = category_results.get(category)
        if not isinstance(item, dict) or item.get("status") not in {"calculated", "estimated"}:
            domain = domain_results.get(sources[category])
            activities = domain.get("activities") if isinstance(domain, dict) else None
            activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
            reason = (domain.get("reason") if isinstance(domain, dict) else None) or activity.get("reason") or (domain.get("status") if isinstance(domain, dict) else None) or "calculation_unavailable"
            excluded.append({"category": category, "reason": str(reason)})
            continue
        if item.get("period_start") != start_text or item.get("period_end") != end_text or not item.get("period_explicit", False):
            excluded.append({"category": category, "reason": "reporting_period_not_explicitly_compatible_with_assessment"})
            continue
        unit = item.get("unit")
        if unit not in {"kgCO2", "kgCO2e"}:
            excluded.append({"category": category, "reason": "emissions_unit_missing_or_unsupported"})
            continue
        try:
            value = Decimal(str(item.get("value")))
        except Exception:
            excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
            continue
        provenance = item.get("factor_provenance")
        boundary = item.get("accounting_boundary")
        if not value.is_finite() or value < 0:
            excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
            continue
        if not boundary or not isinstance(provenance, list) or not provenance:
            excluded.append({"category": category, "reason": "factor_source_or_accounting_boundary_not_saved"})
            continue
        total += value
        contributions.append({
            "category": category,
            "value_kg_co2e": _rounded(value),
            "source_value": _rounded(value),
            "source_unit": unit,
            "conversion": "GWP100(CO2)=1; numeric value preserved" if unit == "kgCO2" else "Already expressed as kgCO2e",
            "status": item.get("status"),
            "coverage_status": item.get("coverage_status", "complete"),
            "period_start": start_text,
            "period_end": end_text,
            "accounting_boundary": boundary,
            "factor_provenance": provenance,
        })

    available = bool(contributions)
    all_categories = len(contributions) == len(category_order) and not excluded
    return {
        "status": "unavailable" if not available else "calculated" if all_categories else "partial",
        "label": "Total quantified emissions estimate (available category results)",
        "value": _rounded(total) if available else None,
        "unit": "kgCO2e" if available else None,
        "period_start": start_text,
        "period_end": end_text,
        "included_categories": [item["category"] for item in contributions],
        "category_contributions": contributions,
        "excluded_categories": excluded,
        "aggregation_method": "presentation_subtotal_of_saved_category_results_only",
        "is_complete_personal_footprint": False,
        "basis": (
            "Presentation subtotal only: sums available same-period saved category emissions after expressing kgCO2 as kgCO2e with GWP100(CO2)=1. "
            "Category accounting boundaries and factor sources are disclosed per contribution; this arithmetic does not make those boundaries equivalent and is not a verified complete personal footprint."
        ),
    }


def _saved_category_results_for_presentation(
    domain_results: dict[str, object], period_start: date, period_end: date,
) -> dict[str, dict[str, object]]:
    """Adapt saved result fields only; never rerun factors or category calculators."""
    output: dict[str, dict[str, object]] = {}
    start_text, end_text = period_start.isoformat(), period_end.isoformat()
    for category, domain_key in (("electricity", "home_energy"), ("transportation", "transport"), ("water", "water"), ("waste", "waste")):
        domain = domain_results.get(domain_key)
        if not isinstance(domain, dict):
            continue
        activities = domain.get("activities")
        activities = activities if isinstance(activities, list) else []
        activity = next((entry for entry in activities if isinstance(entry, dict) and entry.get("status") in {"calculated", "estimated"}), None)
        if activity is None and domain_key == "home_energy":
            activity = next((entry for entry in activities if isinstance(entry, dict) and entry.get("emissions_kg_co2") is not None), None)
        if not isinstance(activity, dict):
            continue
        if domain_key == "home_energy":
            value, unit = activity.get("emissions_kg_co2"), "kgCO2"
            factor = activity.get("factor")
            boundary = "grid_generation_operational_co2" if isinstance(factor, dict) and str(factor.get("source_name", "")).startswith("Central Electricity Authority") else None
            status = "calculated"
            result_start, result_end, explicit = start_text, end_text, True
        else:
            value, unit = domain.get("emissions"), domain.get("emissions_unit")
            factor = activity.get("factor")
            boundary = domain.get("accounting_boundary") or activity.get("accounting_boundary") or (factor.get("accounting_boundary") if isinstance(factor, dict) else None)
            status = domain.get("status")
            explicit = domain.get("period_start") is not None and domain.get("period_end") is not None
            result_start, result_end = str(domain.get("period_start", "")), str(domain.get("period_end", ""))
            if domain_key == "water" and isinstance(factor, dict):
                factor = {**factor, "grid_factor": factor.get("grid_factor")}
        output[category] = {
            "status": status, "value": value, "unit": unit,
            "period_start": result_start, "period_end": result_end,
            "period_explicit": explicit, "accounting_boundary": boundary,
            "coverage_status": domain.get("coverage_status", "complete"),
            "factor_provenance": _presentation_factor_provenance(factor),
        }
    return output


def presentation_summary_from_saved_snapshot(
    domain_results: dict[str, object], period_start: date, period_end: date,
) -> dict[str, object]:
    """Build a response-only arithmetic subtotal from immutable saved results."""
    category_results = _saved_category_results_for_presentation(domain_results, period_start, period_end)
    return _total_quantified_emissions_estimate(category_results, domain_results, period_start, period_end)


def _calculation_summary(
    results: dict[str, object], period_start: date, period_end: date,
) -> dict[str, object]:
    category_results: dict[str, dict[str, object]] = {}
    eligible: list[tuple[str, Decimal]] = []
    excluded: list[dict[str, str]] = []
    grid_factor_identity: tuple[str, ...] | None = None
    period_start_text, period_end_text = period_start.isoformat(), period_end.isoformat()

    def consider(category: str, value: object, unit: object, factor: object, result: dict[str, object]) -> None:
        nonlocal grid_factor_identity
        result_start = str(result.get("period_start", period_start_text))
        result_end = str(result.get("period_end", period_end_text))
        identity = _grid_factor_identity(factor)
        if unit != "kgCO2" or identity is None:
            excluded.append({"category": category, "reason": "not_kgCO2_with_comparable_grid_factor_provenance"})
        elif result_start != period_start_text or result_end != period_end_text:
            excluded.append({"category": category, "reason": "reporting_period_differs_from_assessment"})
        elif grid_factor_identity is not None and identity != grid_factor_identity:
            excluded.append({"category": category, "reason": "grid_factor_or_operational_boundary_differs"})
        else:
            try:
                decimal_value = Decimal(str(value))
            except Exception:
                excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
                return
            if not decimal_value.is_finite() or decimal_value < 0:
                excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
                return
            grid_factor_identity = identity
            eligible.append((category, decimal_value))

    for key in ("home_energy", "transport", "water", "waste"):
        result = results.get(key)
        if not isinstance(result, dict):
            continue
        if key == "home_energy":
            activities = result.get("activities", [])
            calculated = next((item for item in activities if isinstance(item, dict) and item.get("status") == "calculated"), None) if isinstance(activities, list) else None
            if calculated:
                value = calculated.get("emissions_kg_co2")
                factor = calculated.get("factor")
                category_results["electricity"] = {
                    "status": "calculated", "metric": "co2", "value": value,
                    "unit": "kgCO2", "period_start": period_start_text, "period_end": period_end_text,
                    "period_explicit": True,
                    "period_scope": "assessment_period_only",
                    "accounting_boundary": (
                        "grid_generation_operational_co2"
                        if isinstance(factor, dict)
                        and str(factor.get("source_name", "")).startswith("Central Electricity Authority")
                        else None
                    ),
                    "factor_provenance": _presentation_factor_provenance(factor),
                }
                consider("electricity", value, "kgCO2", factor, result)
            else:
                excluded.append({"category": "electricity", "reason": str(result.get("status", "no_calculation"))})
        elif result.get("status") in {"calculated", "estimated"}:
            category = {"transport": "transportation", "water": "water", "waste": "waste"}[key]
            activities = result.get("activities", [])
            first_activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
            saved_factor = first_activity.get("factor")
            factor = saved_factor
            if key == "water" and isinstance(factor, dict):
                factor = factor.get("grid_factor")
            value = result.get("emissions")
            unit = result.get("emissions_unit")
            category_results[category] = {
                "status": result.get("status"), "metric": result.get("metric"),
                "value": value, "unit": unit,
                "coverage_status": result.get("coverage_status", "complete"),
                "period_start": str(result.get("period_start", period_start_text)),
                "period_end": str(result.get("period_end", period_end_text)),
                "period_explicit": result.get("period_start") is not None and result.get("period_end") is not None,
                "period_scope": "assessment_period_only",
                "accounting_boundary": result.get("accounting_boundary") or first_activity.get("accounting_boundary")
                    or (factor.get("accounting_boundary") if isinstance(factor, dict) else None),
                "factor_provenance": _presentation_factor_provenance(saved_factor),
            }
            consider(category, value, unit, factor, result)
        else:
            excluded.append({"category": {"transport": "transportation", "water": "water", "waste": "waste"}[key],
                             "reason": str(result.get("reason", result.get("status", "calculation_unavailable")))})

    partial_total = sum((value for _, value in eligible), Decimal("0")) if eligible else None
    included_categories = [category for category, _ in eligible]
    # The compatible CO2 subset can be expressed in kgCO2e because CO2 has
    # GWP100 = 1. This deliberately retains the strict shared-grid-factor and
    # period gate above; CO2e results from other boundaries are not folded in.
    combined_emissions = partial_total
    combined_contributions = [
        {
            "category": category,
            "value_kg_co2e": _rounded(value),
            "source_unit": "kgCO2",
            "conversion": "CO2 GWP100 = 1; numeric value preserved",
        }
        for category, value in eligible
    ]
    combined_excluded = [dict(item) for item in excluded]
    for category, result in category_results.items():
        if category not in included_categories and result.get("status") in {"calculated", "estimated"}:
            if not any(item.get("category") == category for item in combined_excluded):
                combined_excluded.append({
                    "category": category,
                    "reason": "emissions_metric_or_factor_boundary_not_compatible_with_verified_grid_CO2_subset",
                })
    # This display-only aggregate reports the saved numeric results as recorded.
    # It intentionally does not normalize CO2 to CO2e or imply comparable
    # accounting boundaries; the strict subtotals below remain authoritative.
    known_category_names = ("electricity", "transportation", "water", "waste")
    category_sources = {
        "electricity": "home_energy",
        "transportation": "transport",
        "water": "water",
        "waste": "waste",
    }
    indicative_values: list[tuple[str, Decimal, str, dict[str, object]]] = []
    indicative_excluded: list[dict[str, str]] = []
    for category in known_category_names:
        category_result = category_results.get(category)
        if category_result is None:
            source = results.get(category_sources[category])
            reason = "calculation_unavailable"
            if isinstance(source, dict):
                activities = source.get("activities")
                activity = activities[0] if isinstance(activities, list) and activities and isinstance(activities[0], dict) else {}
                reason = str(source.get("reason") or activity.get("reason") or source.get("status") or reason)
            indicative_excluded.append({"category": category, "reason": reason})
            continue
        if category_result.get("period_start") != period_start_text or category_result.get("period_end") != period_end_text:
            indicative_excluded.append({"category": category, "reason": "reporting_period_differs_from_assessment"})
            continue
        if category_result.get("status") not in {"calculated", "estimated"}:
            indicative_excluded.append({"category": category, "reason": str(category_result.get("status") or "calculation_unavailable")})
            continue
        unit = category_result.get("unit")
        if unit not in {"kgCO2", "kgCO2e"}:
            indicative_excluded.append({"category": category, "reason": "emissions_unit_missing_or_unsupported"})
            continue
        try:
            value = Decimal(str(category_result.get("value")))
        except Exception:
            indicative_excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
            continue
        if not value.is_finite() or value < 0:
            indicative_excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
            continue
        indicative_values.append((category, value, str(unit), category_result))
    indicative_sum = sum((value for _, value, _, _ in indicative_values), Decimal("0")) if indicative_values else None
    indicative_units = {unit for _, _, unit, _ in indicative_values}
    indicative_unit = (
        next(iter(indicative_units)) if len(indicative_units) == 1
        else "mixed_kg_CO2_and_kg_CO2e" if indicative_units
        else None
    )
    indicative_summary = {
        "status": (
            "unavailable" if not indicative_values
            else "all_categories_reported" if len(indicative_values) == len(known_category_names)
            else "partial"
        ),
        "label": "Indicative known-emissions aggregate (reported values; boundaries may differ)",
        "value": _rounded(indicative_sum) if indicative_sum is not None else None,
        "unit": indicative_unit,
        "period_start": period_start_text,
        "period_end": period_end_text,
        "included_categories": [category for category, _, _, _ in indicative_values],
        "category_contributions": [
            {
                "category": category,
                "value": _rounded(value),
                "unit": unit,
                "status": category_result.get("status"),
                "coverage_status": category_result.get("coverage_status", "complete"),
                "accounting_boundary": category_result.get("accounting_boundary"),
                "disclosure": (
                    "Historical Bengaluru 2016/17 water-energy proxy; estimate, not current supplier-specific emissions."
                    if category == "water" and category_result.get("accounting_boundary") == "water_system_operational_electricity_historical_proxy"
                    else None
                ),
            }
            for category, value, unit, category_result in indicative_values
        ],
        "excluded_categories": indicative_excluded,
        "basis": (
            "Indicative arithmetic over calculated emissions saved in this assessment snapshot only. CO2 and CO2e values retain their reported metrics; a mixed-metric sum is not standardized kgCO2e. Estimates and historical proxies remain identified. This aggregate does not establish compatible accounting boundaries or a complete personal footprint."
        ),
    }
    quantified_emissions_estimate = _total_quantified_emissions_estimate(
        category_results, results, period_start, period_end,
    )
    combined_summary = {
        "status": "partial" if combined_emissions is not None else "unavailable",
        "label": "Combined emissions subtotal (partial; category coverage is incomplete)",
        "value": _rounded(combined_emissions) if combined_emissions is not None else None,
        "unit": "kgCO2e",
        "period_start": period_start_text,
        "period_end": period_end_text,
        "included_categories": included_categories,
        "category_contributions": combined_contributions,
        "excluded_categories": combined_excluded,
        "reason": None if combined_emissions is not None else "no_compatible_calculated_category_results",
        "basis": (
            "Includes only same-period kgCO2 results with matching CEA grid-factor provenance and operational boundary. "
            "Each included CO2 mass is expressed as CO2e using GWP100(CO2)=1. CO2e results with other factor boundaries, "
            "unavailable categories, and unsupported methods are excluded; this is not a complete personal footprint."
        ),
    }
    # A four-category total is permitted only for exact-period results with
    # recognized, non-overlapping category boundaries. These method-specific
    # boundaries are intentionally not treated as interchangeable factors.
    complete_categories = ("electricity", "transportation", "water", "waste")
    expected_boundaries = {
        "electricity": "grid_generation_operational_co2",
        "transportation": "road_fuel_well_to_wheel",
        "water": "water_system_verified_supply_and_wastewater",
        "waste": "waste_composting_direct_process_ghg",
    }
    complete_excluded: list[dict[str, str]] = []
    complete_eligible: list[tuple[str, Decimal, str, str]] = []
    missing_or_unavailable_category = False
    boundary_provenance_unverified = False
    incomplete_category_coverage = False
    for category in complete_categories:
        category_result = category_results.get(category)
        if category_result is None:
            missing_or_unavailable_category = True
            source_key = {"electricity": "home_energy", "transportation": "transport"}.get(category, category)
            source_result = results.get(source_key)
            reason = source_result.get("reason", source_result.get("status", "calculation_unavailable")) \
                if isinstance(source_result, dict) else "calculation_unavailable"
            complete_excluded.append({"category": category, "reason": str(reason)})
            continue
        if category_result["period_start"] != period_start_text or category_result["period_end"] != period_end_text:
            complete_excluded.append({"category": category, "reason": "reporting_period_differs_from_assessment"})
            continue
        if category_result.get("coverage_status", "complete") != "complete":
            incomplete_category_coverage = True
            complete_excluded.append({"category": category, "reason": "category_scope_partially_quantified"})
            continue
        boundary = category_result.get("accounting_boundary")
        # The Bengaluru water number is an explicitly historical energy proxy.
        # It can remain in the like-for-like operational CO2 subtotal, but it
        # is not a current water-system emissions result suitable for a complete
        # four-category total.
        if category == "water" and boundary == "water_system_operational_electricity_historical_proxy":
            boundary_provenance_unverified = True
            complete_excluded.append({"category": category, "reason": "historical_water_proxy_not_compatible_with_complete_four_category_total"})
            continue
        if boundary != expected_boundaries[category]:
            boundary_provenance_unverified = True
            complete_excluded.append({"category": category, "reason": "accounting_boundary_not_verified_for_four_category_total"})
            continue
        try:
            amount = Decimal(str(category_result["value"]))
        except Exception:
            complete_excluded.append({"category": category, "reason": "calculated_value_missing_or_invalid"})
            continue
        unit = str(category_result.get("unit"))
        if not amount.is_finite() or amount < 0 or unit not in {"kgCO2", "kgCO2e"}:
            complete_excluded.append({"category": category, "reason": "calculated_metric_or_value_invalid"})
            continue
        complete_eligible.append((category, amount, unit, boundary))
    complete_value = None
    if len(complete_eligible) == len(complete_categories) and not complete_excluded:
        # CO2 contributes the same numeric mass as CO2e under GWP100(CO2)=1.
        complete_value = sum((value for _, value, _, _ in complete_eligible), Decimal("0"))
    complete_contributions = [
        {
            "category": category,
            "value_kg_co2e": _rounded(value),
            "source_unit": unit,
            "conversion": "GWP100(CO2)=1; numeric value preserved" if unit == "kgCO2" else "Already expressed as kgCO2e",
            "accounting_boundary": boundary,
        }
        for category, value, unit, boundary in complete_eligible
    ]
    if complete_value is not None:
        complete_reason = None
    elif missing_or_unavailable_category:
        complete_reason = "one_or_more_categories_missing_or_unavailable"
    elif incomplete_category_coverage:
        complete_reason = "one_or_more_categories_partially_quantified"
    elif boundary_provenance_unverified:
        complete_reason = "compatible_calculated_results_and_common_accounting_boundary_not_established"
    else:
        complete_reason = "one_or_more_categories_missing_or_boundary_incompatible"
    complete_total = {
        "status": "calculated" if complete_value is not None else "unavailable",
        "label": "Complete four-category emissions total",
        "value": _rounded(complete_value) if complete_value is not None else None,
        "unit": "kgCO2e",
        "period_start": period_start_text,
        "period_end": period_end_text,
        "required_categories": list(complete_categories),
        "included_categories": list(complete_categories) if complete_value is not None else [],
        "category_contributions": complete_contributions if complete_value is not None else [],
        "eligible_categories": [category for category, _, _, _ in complete_eligible],
        "excluded_categories": complete_excluded,
        "reason": complete_reason,
        "basis": "Same reporting period; one calculated result per category; category boundaries are explicit and non-overlapping. CO2 is expressed as CO2e using GWP100(CO2)=1. This four-category scope is not a claim that all personal emissions are covered.",
    }
    return {
        "assessment_period": {"start": period_start_text, "end": period_end_text},
        "period_scope": "assessment_period_only",
        "category_results": category_results,
        "total_quantified_emissions_estimate": quantified_emissions_estimate,
        "indicative_known_emissions_aggregate": indicative_summary,
        "subtotals": {"co2": None, "co2e": None},
        "subtotals_units": {"co2": "kgCO2", "co2e": "kgCO2e"},
        "combined_total": complete_total["value"],
        "combined_total_status": complete_total["status"],
        "complete_four_category_total": complete_total,
        "combined_emissions_summary": combined_summary,
        "partial_total": {
            "status": "calculated" if partial_total is not None else "unavailable",
            "label": "Partial compatible operational CO2 subtotal (not a complete footprint)",
            "value": _rounded(partial_total) if partial_total is not None else None,
            "unit": "kgCO2",
            "period_start": period_start_text,
            "period_end": period_end_text,
            "included_categories": included_categories,
            "excluded_categories": excluded,
            "basis": "Only same-period kgCO2 results with matching grid-factor source, version, geography and validity interval are summed. This is not kgCO2e and not a complete personal footprint.",
        },
        "complete_footprint_status": "incomplete",
        "note": "No complete standardized kgCO2e footprint is emitted. The separate indicative aggregate is raw arithmetic over saved reported values and is marked mixed when it contains both kgCO2 and kgCO2e; it does not normalize them or establish compatible boundaries. Incompatible or unavailable categories remain explicitly excluded.",
    }


def _assessment_calculation(
    db: Session,
    period_start: date,
    period_end: date,
    answers: AssessmentAnswers,
    *,
    include_estimates: bool = True,
) -> tuple[dict[str, object], Decimal | None, str, dict[str, object] | None]:
    electricity = answers.electricity
    if electricity.status == "provided":
        base = calculate_assessment(
            db,
            CarbonAssessmentCreate(
                period_start=period_start,
                period_end=period_end,
                activities=[AssessmentActivity(
                    domain=CarbonDomain.HOME_ENERGY,
                    activity_key="grid_electricity_kwh",
                    amount=electricity.quantity,
                    unit="kWh",
                )],
            ),
        )
        results = base["domain_results"]
        known_emissions = base["known_emissions_kg_co2"]
        coverage = base["coverage_status"]
    else:
        results = {}
        known_emissions = None
        coverage = "unavailable"

    results["home_energy"] = (
        results.get("home_energy") if electricity.status == "provided"
        else _answer_domain_status(electricity, "electricity_factor_unavailable")
    )
    if include_estimates:
        results["transport"] = (
            _transport_estimate(db, period_start, period_end, answers.transportation)
            if answers.transportation.status == "provided"
            else _answer_domain_status(answers.transportation, "no_supported_transport_method")
        )
        results["water"] = (
            _water_estimate(db, period_start, period_end, answers.water)
            if answers.water.status == "provided"
            else _answer_domain_status(answers.water, "no_supported_water_method")
        )
        results["waste"] = (
            _waste_estimate(period_start, period_end, answers.waste)
            if answers.waste.status == "provided"
            else _answer_domain_status(answers.waste, "no_supported_waste_method")
        )
        calculation_summary = _calculation_summary(results, period_start, period_end)
    else:
        for key, answer in (("transport", answers.transportation), ("water", answers.water), ("waste", answers.waste)):
            results[key] = _answer_domain_status(answer, "no_approved_factor_or_method")
        calculation_summary = None
    # The existing v1 factor supplies CO2 only; the estimates include CO2e, and
    # the coverage/combined-total contract therefore cannot report completeness.
    if include_estimates and (coverage == "complete" or any(
        isinstance(results.get(key), dict) and results[key].get("status") == "estimated"
        for key in ("transport", "water", "waste")
    )):
        coverage = "partial"
    return results, known_emissions, coverage, calculation_summary


def _recommendations(
    user_id: UUID,
    payload: PersonalAssessmentCreate,
    created_at: datetime,
    monthly_comparison: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    candidates: list[dict[str, str]] = []

    def add(code: str, title: str, explanation: str, action: str, priority: str, trigger: str) -> None:
        candidates.append({
            "code": code, "title": title, "explanation": explanation,
            "suggested_alternative": action, "priority": priority, "trigger": trigger,
        })

    habits = payload.habits
    if habits.uses_led_lighting == "no":
        add(
            "led_lighting", "Consider LED lighting",
            "You reported that LED lighting is not currently used.",
            "Review frequently used lights and consider LED replacements.", "low", "uses_led_lighting=no",
        )
    transit_answer = payload.answers.transportation
    if (
        transit_answer.status == "provided"
        and transit_answer.activity_code
        and transit_answer.activity_code.endswith("personal_road_vehicle_distance")
        and habits.public_transport_available == "yes"
    ):
        add(
            "public_transport", "Consider public transport for suitable trips",
            f"You recorded {transit_answer.quantity} {transit_answer.unit} of private road travel and reported that public transport is available.",
            "Compare public transport for trips where it is practical.", "normal",
            "transportation=provided and public_transport_available=yes",
        )
    if habits.known_water_leak == "yes":
        add(
            "water_leak", "Address a known water leak",
            "You reported a known water leak.",
            "Inspect the affected fixture and arrange a repair if needed.", "high", "known_water_leak=yes",
        )
    waste_answer = payload.answers.waste
    if waste_answer.status == "provided" and habits.separates_waste == "no":
        add(
            "waste_separation", "Separate waste by material",
            f"You reported {waste_answer.quantity} {waste_answer.unit} of waste and said it is not currently separated.",
            "Use separate collection for materials accepted by your local service.", "normal",
            "waste=provided and separates_waste=no",
        )
    if waste_answer.status == "provided":
        treatment_entries = waste_answer.waste_material_treatments or []
        unknown_entries = [entry for entry in treatment_entries if entry.treatment == "unknown"]
        category_treatment_unknown = waste_answer.waste_treatment == "unknown"
        if unknown_entries and any(entry.material in {"paper_cardboard", "plastic", "glass", "metal"} for entry in unknown_entries):
            measured = ", ".join(f"{entry.quantity_kg} kg {entry.material.replace('_', ' ')}" for entry in unknown_entries)
            add(
                "confirm_recycling_route", "Check actual recycling arrangements",
                f"You recorded recyclable-material entries ({measured}) but marked their treatment as unknown.",
                "Check which of these materials your local collection service accepts and record the actual route next month.",
                "normal", "measured recyclable materials have unknown treatment",
            )
        elif unknown_entries or category_treatment_unknown:
            evidence = (
                ", ".join(f"{entry.quantity_kg} kg {entry.material.replace('_', ' ')}" for entry in unknown_entries)
                if unknown_entries else f"{waste_answer.quantity} {waste_answer.unit} of {waste_answer.waste_category or 'waste'}"
            )
            add(
                "record_waste_treatment", "Record the actual waste treatment",
                f"You recorded {evidence} without a known treatment route.",
                "Check the actual collection or treatment route and record it; EcoTrack does not infer treatment from material names.",
                "normal", "waste treatment is unknown",
            )

    # Monthly trend suggestions only use the same latest-consecutive-month,
    # same-unit/activity comparisons returned by the monitoring service.
    if isinstance(monthly_comparison, dict) and monthly_comparison.get("status") == "compared":
        comparisons = monthly_comparison.get("comparisons", {})
        for category, code, title, action in (
            ("electricity", "electricity_increase", "Review electricity use", "Review high-consumption appliances and usage patterns to understand the increase."),
            ("water", "water_increase", "Review increasing water use", "Check recent household usage and investigate possible leaks or changed routines."),
        ):
            trend = comparisons.get(category) if isinstance(comparisons, dict) else None
            if not isinstance(trend, dict) or trend.get("status") != "compared" or trend.get("direction") != "higher_activity":
                continue
            previous_month = str(monthly_comparison.get("previous_month", ""))[:7]
            current_month = str(monthly_comparison.get("current_month", ""))[:7]
            unit = str(trend.get("unit", ""))
            add(
                code, title,
                f"Your saved {category} measurement increased from {trend.get('previous')} {unit} in {previous_month} to {trend.get('current')} {unit} in {current_month}.",
                action, "normal", f"comparable monthly {category} activity increased",
            )
    return [
        {
            # The same user-scoped recommendation code keeps one stable identity
            # across repeated assessments. Status events continue to append to
            # that identity instead of creating a new pending copy per submission.
            "id": str(uuid5(NAMESPACE_URL, f"ecotrack:recommendation:{user_id}:{candidate['code']}")),
            "code": candidate["code"],
            "title": candidate["title"],
            "explanation": candidate["explanation"],
            "trigger": candidate["trigger"],
            "suggested_alternative": candidate["suggested_alternative"],
            "expected_benefit": None,
            "priority": candidate["priority"],
            "created_at": created_at.isoformat(),
            "status": "not_started",
            "implementation_start_date": None,
            "completion_date": None,
            "notes": None,
        }
        for candidate in candidates
    ]


def _record(
    *,
    user: User,
    record_id: UUID,
    period_start: date,
    period_end: date,
    record_type: str,
    data: dict[str, object],
    domain_results: dict[str, object] | None = None,
    coverage_status: str = "unavailable",
    total_kg_co2: Decimal | None = None,
    created_at: datetime | None = None,
) -> CarbonAssessment:
    timestamp = created_at or datetime.now(timezone.utc)
    results = dict(domain_results or {})
    results["capture_metadata"] = {
        "record_type": record_type,
        "contract_version": SUSTAINABILITY_CONTRACT_VERSION,
    }
    return CarbonAssessment(
        id=record_id,
        user_id=user.id,
        period_start=period_start,
        period_end=period_end,
        activity_data=[data],
        domain_results=results,
        total_kg_co2=total_kg_co2,
        coverage_status=coverage_status,
        created_at=timestamp,
    )


def _find_record(db: Session, user: User, record_id: UUID) -> CarbonAssessment | None:
    return db.scalar(select(CarbonAssessment).where(
        CarbonAssessment.id == record_id,
        CarbonAssessment.user_id == user.id,
    ))


def create_personal_assessment(
    db: Session,
    user: User,
    idempotency_key: str,
    payload: PersonalAssessmentCreate,
) -> CarbonAssessment:
    record_id = uuid5(NAMESPACE_URL, f"ecotrack:personal-assessment:{user.id}:{idempotency_key}")
    serialized = payload.model_dump(mode="json", exclude_none=True)
    existing = _find_record(db, user, record_id)
    if existing is not None:
        data = existing.activity_data[0]
        if data.get("record_type") == PERSONAL_ASSESSMENT_TYPE and data.get("payload") == serialized:
            return existing
        raise SustainabilityConflict("Idempotency-Key was already used for another record")

    domain_results, known, coverage, calculation_summary = _assessment_calculation(
        db, payload.period_start, payload.period_end, payload.answers
    )
    now = datetime.now(timezone.utc)
    recs = _recommendations(user.id, payload, now, compare_monthly_checkins(db, user))
    record = _record(
        user=user,
        record_id=record_id,
        period_start=payload.period_start,
        period_end=payload.period_end,
        record_type=PERSONAL_ASSESSMENT_TYPE,
        data={
            "record_type": PERSONAL_ASSESSMENT_TYPE,
            "contract_version": SUSTAINABILITY_CONTRACT_VERSION,
            "profile": payload.profile.model_dump(mode="json"),
            "answers": serialized["answers"],
            "habits": serialized["habits"],
            "recommendations": recs,
            "calculation_summary": calculation_summary,
            "payload": serialized,
            "idempotency_key": idempotency_key,
        },
        domain_results=domain_results,
        coverage_status=coverage,
        total_kg_co2=None,
        created_at=now,
    )
    # The electricity service reports known, verified CO2 separately; total remains
    # null because the personal assessment's broader scope is incomplete.
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = _find_record(db, user, record_id)
        if duplicate is not None and duplicate.activity_data[0].get("payload") == serialized:
            return duplicate
        raise SustainabilityConflict("Assessment could not be saved without replacing an existing record")
    db.refresh(record)
    return record


def _recommendation_state(
    db: Session, user: User,
) -> tuple[dict[str, dict[str, object]], dict[str, datetime]]:
    assessments = db.scalars(
        select(CarbonAssessment)
        .where(
            CarbonAssessment.user_id == user.id,
            sustainability_record_clause(PERSONAL_ASSESSMENT_TYPE),
        )
        .order_by(CarbonAssessment.created_at.asc())
    ).all()
    recommendations: dict[str, dict[str, object]] = {}
    for assessment in assessments:
        if assessment.activity_data and assessment.activity_data[0].get("record_type") == PERSONAL_ASSESSMENT_TYPE:
            for recommendation in assessment.activity_data[0].get("recommendations", []):
                recommendations[str(recommendation["id"])] = dict(recommendation)
    history: list[tuple[datetime, str, dict[str, object]]] = []
    for event in list_sustainability_records(db, user, RECOMMENDATION_EVENT_TYPE):
        data = event.activity_data[0]
        history.append((event.created_at, str(data.get("recommendation_id")), data["update"]))
    for checkin in list_sustainability_records(db, user, MONTHLY_CHECKIN_TYPE):
        statuses = checkin.activity_data[0]["payload"].get("recommendation_statuses", {})
        for recommendation_id, status in statuses.items():
            history.append((checkin.created_at, recommendation_id, {"status": status}))
    latest_status_update: dict[str, datetime] = {}
    for _timestamp, recommendation_id, update in sorted(history, key=lambda item: item[0]):
        if recommendation_id in recommendations:
            recommendations[recommendation_id].update(update)
            latest_status_update[recommendation_id] = _timestamp
    return recommendations, latest_status_update


def _recommendation_map(db: Session, user: User) -> dict[str, dict[str, object]]:
    return _recommendation_state(db, user)[0]


def list_recommendations(db: Session, user: User) -> list[dict[str, object]]:
    recommendations, latest_status_update = _recommendation_state(db, user)
    grouped: dict[str, list[dict[str, object]]] = {}
    for recommendation in recommendations.values():
        grouped.setdefault(str(recommendation.get("code", recommendation.get("id"))), []).append(recommendation)

    def as_datetime(value: object) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return datetime.min.replace(tzinfo=timezone.utc)

    visible: list[dict[str, object]] = []
    for candidates in grouped.values():
        chosen = max(
            candidates,
            key=lambda item: (
                latest_status_update.get(str(item["id"])) is not None,
                as_datetime(latest_status_update.get(str(item["id"])) or item.get("created_at")),
                as_datetime(item.get("created_at")),
            ),
        )
        visible.append(chosen)
    return sorted(visible, key=lambda item: (item["status"], item["title"]))


def list_recommendation_history(db: Session, user: User) -> list[dict[str, object]]:
    return [
        {
            "recommendation_id": record.activity_data[0]["recommendation_id"],
            "update": record.activity_data[0]["update"],
            "created_at": record.created_at.isoformat(),
        }
        for record in list_sustainability_records(db, user, RECOMMENDATION_EVENT_TYPE)
    ]


def update_recommendation(
    db: Session,
    user: User,
    recommendation_id: UUID,
    idempotency_key: str,
    payload: RecommendationUpdate,
) -> dict[str, object] | None:
    known = _recommendation_map(db, user)
    current = known.get(str(recommendation_id))
    if current is None:
        return None
    event_id = uuid5(NAMESPACE_URL, f"ecotrack:recommendation-event:{user.id}:{idempotency_key}")
    serialized = payload.model_dump(mode="json")
    existing = _find_record(db, user, event_id)
    if existing is not None:
        data = existing.activity_data[0]
        if data.get("record_type") == RECOMMENDATION_EVENT_TYPE and data.get("recommendation_id") == str(recommendation_id) and data.get("update") == serialized:
            return known[str(recommendation_id)]
        raise SustainabilityConflict("Idempotency-Key was already used for another record")
    event = _record(
        user=user,
        record_id=event_id,
        period_start=date.today(),
        period_end=date.today(),
        record_type=RECOMMENDATION_EVENT_TYPE,
        data={
            "record_type": RECOMMENDATION_EVENT_TYPE,
            "contract_version": SUSTAINABILITY_CONTRACT_VERSION,
            "recommendation_id": str(recommendation_id),
            "update": serialized,
            "idempotency_key": idempotency_key,
        },
    )
    db.add(event)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = _find_record(db, user, event_id)
        if duplicate is not None:
            data = duplicate.activity_data[0]
            if (
                data.get("record_type") == RECOMMENDATION_EVENT_TYPE
                and data.get("recommendation_id") == str(recommendation_id)
                and data.get("update") == serialized
            ):
                return _recommendation_map(db, user).get(str(recommendation_id))
        raise SustainabilityConflict("Recommendation status could not be saved without replacing an existing event")
    current.update(serialized)
    return current


def create_monthly_checkin(
    db: Session,
    user: User,
    payload: MonthlyCheckinCreate,
) -> CarbonAssessment:
    month_end = date(
        payload.month_start.year,
        payload.month_start.month,
        monthrange(payload.month_start.year, payload.month_start.month)[1],
    )
    record_id = uuid5(NAMESPACE_URL, f"ecotrack:monthly-checkin:{user.id}:{payload.month_start.isoformat()}")
    serialized = payload.model_dump(mode="json", exclude_none=True)
    existing = _find_record(db, user, record_id)
    if existing is not None:
        if existing.activity_data[0].get("record_type") == MONTHLY_CHECKIN_TYPE and existing.activity_data[0].get("payload") == serialized:
            return existing
        raise SustainabilityConflict("A monthly snapshot already exists for this user and month")
    domain_results, known, coverage, _ = _assessment_calculation(
        db, payload.month_start, month_end, payload.answers, include_estimates=False
    )
    record = _record(
        user=user,
        record_id=record_id,
        period_start=payload.month_start,
        period_end=month_end,
        record_type=MONTHLY_CHECKIN_TYPE,
        data={
            "record_type": MONTHLY_CHECKIN_TYPE,
            "contract_version": SUSTAINABILITY_CONTRACT_VERSION,
            "payload": serialized,
        },
        domain_results=domain_results,
        coverage_status=coverage,
        created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = _find_record(db, user, record_id)
        if duplicate is not None and duplicate.activity_data[0].get("payload") == serialized:
            return duplicate
        raise SustainabilityConflict("A monthly snapshot already exists for this user and month")
    db.refresh(record)
    return record


def list_monthly_checkins(db: Session, user: User) -> list[dict[str, object]]:
    output = []
    for record in list_sustainability_records(db, user, MONTHLY_CHECKIN_TYPE):
        activity_data = record.activity_data
        data = activity_data[0] if isinstance(activity_data, list) and activity_data else {}
        data = data if isinstance(data, dict) else {}
        payload = data.get("payload", {})
        payload = payload if isinstance(payload, dict) else {}
        if not payload and isinstance(data.get("answers"), dict):
            # Backward-compatible read for early monthly snapshots that stored
            # payload fields directly. Nothing is rewritten during retrieval.
            payload = data
        answers = payload.get("answers", {})
        recommendation_statuses = payload.get("recommendation_statuses", {})
        output.append({
            "id": str(record.id),
            "month_start": record.period_start.isoformat(),
            "month_end": record.period_end.isoformat(),
            "created_at": record.created_at.isoformat(),
            "answers": answers if isinstance(answers, dict) else {},
            "recommendation_statuses": recommendation_statuses if isinstance(recommendation_statuses, dict) else {},
            "implementation_frequency": payload.get("implementation_frequency"),
            "obstacles": payload.get("obstacles"),
            "progress_notes": payload.get("progress_notes"),
            "domain_results": record.domain_results if isinstance(record.domain_results, dict) else {},
            "coverage_status": record.coverage_status,
        })
    return output


def build_monthly_chart_series(records: list[dict[str, object]], max_points: int = 6) -> dict[str, list[dict[str, str]]]:
    """Return the latest uninterrupted, unit-compatible measured run per category."""
    series: dict[str, list[dict[str, str]]] = {}
    ordered = sorted(records, key=lambda item: item["month_start"])[-max_points:]
    for category in ("electricity", "transportation", "water", "waste"):
        run: list[dict[str, str]] = []
        for record in ordered:
            # Stored/API dates are YYYY-MM-DD; compare normalized YYYY-MM keys
            # against the next-month key generated below.
            month = date.fromisoformat(str(record["month_start"])).strftime("%Y-%m")
            answer = record["answers"].get(category, {})
            if answer.get("status") != "provided" or answer.get("quantity") is None or answer.get("unit") is None:
                run = []
                continue
            unit = str(answer["unit"])
            activity_code = str(answer["activity_code"]) if answer.get("activity_code") is not None else ""
            if run:
                previous_month = date.fromisoformat(f"{run[-1]['month']}-01")
                next_month = date(
                    previous_month.year + (previous_month.month == 12),
                    previous_month.month % 12 + 1,
                    1,
                ).strftime("%Y-%m")
                if (
                    month != next_month
                    or unit != run[-1]["unit"]
                    or activity_code != run[-1]["activity_code"]
                ):
                    run = []
            run.append({
                "month": month[:7],
                "quantity": str(answer["quantity"]),
                "unit": unit,
                "activity_code": activity_code,
            })
        # A single observation is a point, not a trend; do not draw a chart from it.
        series[category] = run if len(run) >= 2 else []
    return series


def compare_monthly_checkins(db: Session, user: User) -> dict[str, object]:
    records = list_monthly_checkins(db, user)
    chart_series = build_monthly_chart_series(records)
    if len(records) < 2:
        return {"status": "not_enough_data", "comparisons": {}, "chart_series": chart_series}
    current, previous = records[0], records[1]
    previous_start = date.fromisoformat(previous["month_start"])
    current_start = date.fromisoformat(current["month_start"])
    expected_current = date(previous_start.year + (previous_start.month == 12), previous_start.month % 12 + 1, 1)
    if current_start != expected_current:
        return {
            "status": "incomparable",
            "reason": "checkins_are_not_consecutive_months",
            "comparisons": {},
            "chart_series": chart_series,
        }
    comparisons: dict[str, object] = {}
    for category in ("electricity", "transportation", "water", "waste"):
        now = current.get("answers", {}).get(category, {})
        before = previous.get("answers", {}).get(category, {})
        now = now if isinstance(now, dict) else {}
        before = before if isinstance(before, dict) else {}
        now_status = now.get("status", "unknown")
        before_status = before.get("status", "unknown")
        if now_status != "provided" or before_status != "provided":
            state = "not_applicable" if now_status == before_status == "not_applicable" else "missing_data"
            comparisons[category] = {"status": state}
            continue
        if (
            now.get("quantity") is None
            or before.get("quantity") is None
            or now.get("unit") is None
            or before.get("unit") is None
        ):
            comparisons[category] = {"status": "missing_data"}
            continue
        if now["unit"] != before["unit"] or now.get("activity_code") != before.get("activity_code"):
            comparisons[category] = {"status": "incomparable"}
            continue
        delta = Decimal(now["quantity"]) - Decimal(before["quantity"])
        comparisons[category] = {
            "status": "compared",
            "unit": now["unit"],
            "current": now["quantity"],
            "previous": before["quantity"],
            "change": str(delta),
            "direction": "lower_activity" if delta < 0 else "higher_activity" if delta > 0 else "no_change",
        }
    def electricity_result(item: dict[str, object]) -> dict[str, object] | None:
        domain = item.get("domain_results", {}).get("home_energy", {})
        activities = domain.get("activities", []) if isinstance(domain, dict) else []
        return next((activity for activity in activities if activity.get("activity_key") == "grid_electricity_kwh"), None)

    current_electricity = electricity_result(current)
    previous_electricity = electricity_result(previous)
    if not current_electricity or not previous_electricity or current_electricity.get("status") != "calculated" or previous_electricity.get("status") != "calculated":
        comparisons["electricity_emissions"] = {"status": "missing_data"}
    else:
        current_factor = current_electricity.get("factor") or {}
        previous_factor = previous_electricity.get("factor") or {}
        same_factor = current_factor.get("id") == previous_factor.get("id") and current_factor.get("version") == previous_factor.get("version")
        if not same_factor:
            comparisons["electricity_emissions"] = {"status": "incomparable"}
        else:
            delta = Decimal(str(current_electricity["emissions_kg_co2"])) - Decimal(str(previous_electricity["emissions_kg_co2"]))
            comparisons["electricity_emissions"] = {
                "status": "compared",
                "unit": "kg CO2",
                "current": str(current_electricity["emissions_kg_co2"]),
                "previous": str(previous_electricity["emissions_kg_co2"]),
                "change": str(delta),
                "direction": "lower_emissions" if delta < 0 else "higher_emissions" if delta > 0 else "no_change",
                "factor_id": current_factor.get("id"),
                "factor_version": current_factor.get("version"),
            }
    current_statuses = current["recommendation_statuses"]
    previous_statuses = previous["recommendation_statuses"]
    if set(current_statuses) != set(previous_statuses):
        comparisons["recommendation_implementation_rate"] = {"status": "incomparable"}
    elif not current_statuses:
        comparisons["recommendation_implementation_rate"] = {"status": "not_applicable"}
    else:
        count = len(current_statuses)
        current_implemented = sum(value == "implemented" for value in current_statuses.values())
        previous_implemented = sum(value == "implemented" for value in previous_statuses.values())
        change = current_implemented - previous_implemented
        comparisons["recommendation_implementation_rate"] = {
            "status": "compared",
            "unit": "implemented recommendations / same recommendation set",
            "current": f"{current_implemented}/{count}",
            "previous": f"{previous_implemented}/{count}",
            "change": str(change),
            "direction": "higher_implementation" if change > 0 else "lower_implementation" if change < 0 else "no_change",
        }
    return {
        "status": "compared",
        "current_month": current["month_start"],
        "previous_month": previous["month_start"],
        "comparisons": comparisons,
        "chart_series": chart_series,
        "coverage_note": "Activity quantities are compared separately; this is not a complete footprint comparison.",
    }
