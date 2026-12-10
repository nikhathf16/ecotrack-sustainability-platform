from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.carbon import CarbonAssessment, EmissionFactor
from app.schemas.environmental_activities import TransportationCapture, WaterCapture, WasteCapture, WastePreview
from app.schemas.sustainability import PersonalAssessmentCreate
from app.services.carbon_service import calculate_electricity_decimal
from app.services.environmental_activity_service import preview_user_calculation
from app.services.sustainability_service import _assessment_calculation


def _grid_factor(start=date(2026, 1, 1), end=date(2026, 12, 31)):
    return EmissionFactor(
        factor_code="grid_electricity_kwh", version=f"preview-unit-{uuid4().hex[:8]}",
        domain="home_energy", factor_value="0.6812", activity_unit="kWh", emissions_unit="kgCO2",
        geography="India", reference_period="synthetic unit-test period", valid_from=start, valid_to=end,
        source_name="Synthetic unit-test grid factor", source_url="https://example.invalid/unit-test",
        source_version="test-only", methodology="Synthetic test fixture only.", is_current=True,
    )


def test_electricity_preview_uses_factor_covering_entire_period_and_missing_factor_is_unavailable(db_session):
    db_session.add(_grid_factor())
    db_session.flush()
    before = db_session.query(CarbonAssessment).count()
    valid = calculate_electricity_decimal(db_session, 250, date(2026, 2, 1), date(2026, 2, 28))
    assert valid["status"] == "calculated"
    assert str(valid["emissions_kg_co2"]) == "170.300000000"
    assert valid["factor"]["valid_from"] == "2026-01-01"
    outside = calculate_electricity_decimal(db_session, 250, date(2025, 12, 31), date(2026, 1, 1))
    assert outside["status"] == "unavailable"
    assert outside["reason"] == "no_factor_valid_for_period"
    assert db_session.query(CarbonAssessment).count() == before


def test_september_2026_assessment_does_not_carry_fy2025_26_cea_factor_forward(db_session):
    db_session.add(EmissionFactor(
        factor_code="grid_electricity_kwh", version="cea-v22-test-fy2025-26",
        domain="home_energy", factor_value="0.675098683", activity_unit="kWh", emissions_unit="kgCO2",
        geography="India unified grid", reference_period="FY 2025-26",
        valid_from=date(2025, 4, 1), valid_to=date(2026, 3, 31),
        source_name="Central Electricity Authority, CO2 Baseline Database Version 22.0",
        source_url="https://cea.nic.in/api/cdm-report-version/view-excel/en/83", source_version="22.0",
        methodology="Synthetic test fixture with the production CEA FY 2025-26 applicability interval.", is_current=True,
    ))
    payload = PersonalAssessmentCreate.model_validate({
        "period_start": "2026-09-01", "period_end": "2026-09-30",
        "profile": {"household_size": 1, "general_location": "Bengaluru", "living_arrangement": "alone"},
        "answers": {
            "electricity": {"status": "provided", "quantity": "200", "unit": "kWh"},
            "transportation": {
                "status": "provided", "quantity": "62.5", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
            },
            "water": {"status": "provided", "quantity": "35000", "unit": "L",
                      "water_system": "bengaluru_centralized_2016_17"},
            "waste": {"status": "provided", "quantity": "50", "unit": "kg",
                      "waste_category": "dry_recyclable", "waste_treatment": "disposed"},
        },
        "habits": {
            "uses_led_lighting": "unknown", "public_transport_available": "unknown",
            "known_water_leak": "unknown", "separates_waste": "unknown",
        },
    })

    results, known_emissions, coverage, summary = _assessment_calculation(
        db_session, date(2026, 9, 1), date(2026, 9, 30), payload.answers,
    )

    electricity = results["home_energy"]["activities"][0]
    assert electricity["status"] == "unavailable"
    assert electricity["reason"] == "no_factor_valid_for_period"
    assert electricity["emissions_kg_co2"] is None
    assert results["transport"]["emissions"] == "3.682125"
    assert results["water"]["reason"] == "no_factor_valid_for_period"
    assert results["water"]["emissions"] is None
    assert results["water"]["activities"][0]["water_energy_proxy_kwh"] == "68.950000"
    assert results["waste"]["reason"] == "no_supported_waste_category_treatment_method"
    assert results["waste"].get("emissions") is None
    assert known_emissions is None
    assert coverage == "partial"
    assert summary["complete_four_category_total"]["status"] == "unavailable"
    assert summary["complete_four_category_total"]["value"] is None
    assert summary["combined_emissions_summary"]["status"] == "unavailable"
    assert summary["combined_emissions_summary"]["value"] is None


def test_transport_preview_reuses_mileage_factor_and_ttw_wtt_wtw_calculation_without_saving(db_session):
    payload = TransportationCapture.model_validate({
        "activity_date": "2026-05-02", "mileage_km_per_litre": "50",
        "answer": {
            "activity_code": "transportation.personal_road_vehicle_distance", "answer_status": "provided",
            "quantity": {"value": "78", "unit": "vehicle_km"}, "measurement_quality": "direct_measurement",
            "attributes": {"vehicle_type": "two_wheeler", "powertrain": "petrol"},
        },
    })
    before = db_session.query(CarbonAssessment).count()
    result = preview_user_calculation(db_session, "transportation", payload)
    activity = result["calculation_result"]["activities"][0]
    assert result["calculation_status"] == "estimated"
    assert activity["estimated_fuel_litres"] == "1.560000"
    assert activity["emissions_components"]["ttw_kg_co2e"] == "3.481920"
    assert activity["emissions_components"]["wtt_kg_co2e"] == "1.113372"
    assert result["calculation_result"]["emissions"] == "4.595292"
    assert db_session.query(CarbonAssessment).count() == before


def test_water_preview_requires_explicit_proxy_and_preserves_proxy_energy_when_grid_factor_missing(db_session):
    payload = WaterCapture.model_validate({
        "period_start": "2026-02-01", "period_end": "2026-02-28", "period_type": "monthly",
        "category": "ALL", "quantity": "42500", "unit": "L", "measurement_quality": "meter_reading",
        "water_system": "bengaluru_centralized_2016_17",
    })
    result = preview_user_calculation(db_session, "water", payload)
    activity = result["calculation_result"]["activities"][0]
    assert result["calculation_status"] == "unavailable"
    assert activity["water_energy_proxy_kwh"] == "83.725000"
    assert result["calculation_reason"] == "no_factor_valid_for_period"

    unselected = WaterCapture.model_validate({
        "period_start": "2026-03-01", "period_end": "2026-03-01", "period_type": "daily",
        "category": "cooking", "quantity": "100", "unit": "L", "measurement_quality": "meter_reading",
    })
    result = preview_user_calculation(db_session, "water", unselected)
    assert result["calculation_status"] == "unavailable"
    assert result["calculation_reason"] == "water_system_boundary_not_selected_or_not_supported"


def test_water_kilolitre_preview_normalizes_to_litres_without_persisting(db_session):
    payload = WaterCapture.model_validate({
        "period_start": "2026-02-01", "period_end": "2026-02-28", "period_type": "monthly",
        "category": "ALL", "quantity": "1.25", "unit": "kL", "measurement_quality": "meter_reading",
        "water_system": "bengaluru_centralized_2016_17",
    })
    before = db_session.query(CarbonAssessment).count()
    result = preview_user_calculation(db_session, "water", payload)
    activity = result["calculation_result"]["activities"][0]
    assert activity["input_quantity"] == "1.25"
    assert activity["input_unit"] == "kL"
    assert activity["normalized_quantity_litres"] == "1250.00"
    assert activity["water_energy_proxy_kwh"] == "2.462500"
    assert db_session.query(CarbonAssessment).count() == before


def test_waste_preview_only_calculates_existing_supported_compost_method(db_session):
    supported = WastePreview.model_validate({
        "activity_date": "2026-05-03", "category": "organic_wet", "quantity": "2.5", "unit": "kg",
        "treatment": "composted", "measurement_quality": "direct_measurement",
    })
    compost = preview_user_calculation(db_session, "waste", supported)
    assert compost["calculation_status"] == "estimated"
    assert compost["calculation_result"]["emissions_unit"] == "kgCO2e"

    unsupported = WastePreview.model_validate({
        "activity_date": "2026-05-04", "category": "dry_recyclable", "quantity": "54", "unit": "kg",
        "treatment": "recycled", "measurement_quality": "direct_measurement",
        "waste_material_breakdown": {"paper_kg": "1.2", "other_unclassified_kg": "0.5"},
    })
    recycled = preview_user_calculation(db_session, "waste", unsupported)
    assert recycled["calculation_status"] == "unavailable"
    assert recycled["calculation_reason"] == "no_supported_waste_category_treatment_method"
    assert recycled["calculation_result"]["emissions"] is None
    assert recycled["calculation_result"]["activities"][0]["unallocated_material_kg"] == "52.3"
    assert recycled["calculation_result"]["activities"][0]["measured_material_kg"]["paper_kg"] == "1.2"


def test_waste_material_breakdown_cannot_exceed_total_in_capture_or_preview():
    payload = {
        "activity_date": "2026-05-03", "category": "dry_recyclable", "quantity": "2", "unit": "kg",
        "treatment": "recycled", "measurement_quality": "direct_measurement",
        "waste_material_breakdown": {"paper_kg": "1.5", "plastic_kg": "0.6"},
    }
    with pytest.raises(ValidationError, match="cannot exceed total measured waste"):
        WasteCapture.model_validate(payload)
    with pytest.raises(ValidationError, match="cannot exceed total measured waste"):
        WastePreview.model_validate(payload)
