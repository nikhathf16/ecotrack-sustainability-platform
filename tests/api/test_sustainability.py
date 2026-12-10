import copy
import pytest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from app.database import dependencies as database_dependencies
from app.models.carbon import CarbonAssessment, EmissionFactor
from app.models.user import User
from app.services.sustainability_service import _calculation_summary


PASSWORD = "Sustainable1!"


def _csrf(client):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["data"]["csrf_token"]


def _register(client, email="assessment@example.com", full_name="Test User"):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": full_name, "email": email, "password": PASSWORD},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 201


def _answers(**overrides):
    answers = {
        "electricity": {"status": "provided", "quantity": "120.2500", "unit": "kWh"},
        "transportation": {"status": "unknown"},
        "water": {"status": "not_applicable"},
        "waste": {"status": "provided", "quantity": "2.5000", "unit": "kg"},
    }
    return answers | overrides


def _assessment_payload(**overrides):
    return {
        "period_start": "2025-05-01",
        "period_end": "2025-05-31",
        "profile": {"household_size": 2, "general_location": "Pune region", "living_arrangement": "family"},
        "answers": _answers(),
        "habits": {
            "uses_led_lighting": "no",
            "public_transport_available": "unknown",
            "known_water_leak": "yes",
            "separates_waste": "no",
        },
    } | overrides


def _checkin_payload(month_start, **answer_overrides):
    answers = {
        "electricity": {"status": "unknown"},
        "transportation": {"status": "unknown"},
        "water": {"status": "provided", "quantity": "25.0000", "unit": "L"},
        "waste": {"status": "provided", "quantity": "4.0000", "unit": "kg"},
    } | answer_overrides
    return {
        "month_start": month_start,
        "answers": answers,
        "recommendation_statuses": {},
        "implementation_frequency": "sometimes",
        "obstacles": None,
        "progress_notes": "Synthetic progress note",
    }


def _add_electricity_factor():
    db = database_dependencies.SessionLocal()
    try:
        db.add(EmissionFactor(
            factor_code="grid_electricity_kwh",
            version="test-cea-period",
            domain="home_energy",
            factor_value=Decimal("0.5"),
            activity_unit="kWh",
            emissions_unit="kgCO2",
            geography="Synthetic test geography",
            reference_period="Synthetic test period",
            valid_from=date(2025, 1, 1),
            valid_to=date(2025, 12, 31),
            source_name="Synthetic test factor",
            source_url="https://example.invalid/test-factor",
            source_version="test-only",
            methodology="Synthetic test fixture",
            is_current=True,
        ))
        db.commit()
    finally:
        db.close()


def _add_cea_electricity_factor():
    """Use the exact CEA v22 fixture provenance for complete-total eligibility tests."""
    db = database_dependencies.SessionLocal()
    try:
        db.add(EmissionFactor(
            factor_code="grid_electricity_kwh",
            version="cea-v22.0-fy2025-26",
            domain="home_energy",
            factor_value=Decimal("0.675098683"),
            activity_unit="kWh",
            emissions_unit="kgCO2",
            geography="India unified grid",
            reference_period="FY 2025-26",
            valid_from=date(2025, 4, 1),
            valid_to=date(2026, 3, 31),
            source_name="Central Electricity Authority, CO2 Baseline Database Version 22.0",
            source_url="https://cea.nic.in/api/cdm-report-version/view-excel/en/83",
            source_version="22.0",
            methodology=(
                "Weighted average emission factor including renewable energy and "
                "grid-connected captive generation, adjusted for cross-border electricity transfers; "
                "0.675098683 tCO2/MWh converted to 0.675098683 kgCO2/kWh."
            ),
            is_current=True,
        ))
        db.commit()
    finally:
        db.close()


def _add_fuel_factor(fuel_type, factor_value, activity_unit="L", emissions_unit="kgCO2e"):
    """Insert a clearly synthetic, date-limited fixture factor for 2025 API tests."""
    db = database_dependencies.SessionLocal()
    try:
        db.add(EmissionFactor(
            factor_code=f"road_fuel_{fuel_type}_{'litre' if activity_unit == 'L' else 'kg'}",
            version=f"synthetic-test-{fuel_type}-2025",
            domain="transport", factor_value=Decimal(factor_value),
            activity_unit=activity_unit, emissions_unit=emissions_unit,
            geography="India (synthetic test only)", reference_period="Synthetic 2025 test interval",
            valid_from=date(2025, 1, 1), valid_to=date(2025, 12, 31),
            source_name="Smart Freight Centre India, India Default GHG Emission Values",
            source_url="https://smart-freight-centre-media.s3.amazonaws.com/documents/India_Default_GHG_Emission_Values_SFC_INDIA_v1_2.pdf",
            source_version="v1.0-May-2025",
            methodology="Published petrol WTW CO2e factor; test fixture assigns a synthetic date interval and is not production approval",
            is_current=True,
        ))
        db.commit()
    finally:
        db.close()


def test_authenticated_dedicated_pages_and_active_navigation(client):
    _register(client)
    for path, active_page in (
        ("/dashboard", "overview"), ("/assessment", "assessment"),
        ("/recommendations", "recommendations"),
        ("/electricity", "electricity"), ("/transportation", "transportation"),
        ("/water", "water"), ("/waste", "waste"), ("/assistant", "assistant"),
        ("/history", "history"), ("/profile", "profile"), ("/checkin", "checkin"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert f'href="{path}" aria-current="page"' in response.text
        assert 'name="csrf_token"' in response.text
        if path == "/checkin":
            assert 'data-checkin-charts' in response.text
            assert '/static/js/monthly-chart-renderer.js' in response.text
        if path == "/recommendations":
            assert 'data-overview-recommendations' in response.text
            assert 'data-recommendation-progress' in response.text
            assert '/static/js/sustainability-overview.js' in response.text


def test_personal_assessment_uses_verified_electricity_and_keeps_scope_incomplete(client):
    _register(client)
    _add_electricity_factor()
    payload = _assessment_payload()
    response = client.post(
        "/api/v1/sustainability/assessments",
        json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-case-0001"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["coverage_status"] == "partial"
    assert body["total_kg_co2"] is None
    electricity = body["domain_results"]["home_energy"]["activities"][0]
    assert electricity["status"] == "calculated"
    assert electricity["factor"]["source_name"] == "Synthetic test factor"
    assert body["domain_results"]["transport"]["status"] == "unknown"
    assert body["domain_results"]["water"]["status"] == "not_applicable"
    assert body["recommendations"]
    assert all(item["expected_benefit"] is None for item in body["recommendations"])
    # Carbon API v1 keeps its original untagged calculator record set.
    assert client.get("/api/v1/carbon/assessments").json() == []
    assert client.get("/api/v1/sustainability/assessments/latest").json()["assessment"]["id"] == body["id"]
    history = client.get("/history")
    assert history.status_code == 200
    assert "Personal assessments" in history.text
    assert "2025-05-01 to 2025-05-31" in history.text


def test_latest_personal_assessment_uses_newest_saved_personal_snapshot_only(client):
    _register(client)
    db = database_dependencies.SessionLocal()
    try:
        user_id = db.query(User).filter(User.email == "assessment@example.com").one().id
        personal_old = CarbonAssessment(
            id=UUID(int=1),
            user_id=user_id,
            period_start=date(2025, 12, 1), period_end=date(2025, 12, 31),
            activity_data=[{
                "record_type": "personal_carbon_assessment",
                "answers": {"electricity": {"status": "provided", "quantity": "200", "unit": "kWh"}},
                "profile": {}, "recommendations": [],
            }],
            domain_results={"capture_metadata": {"record_type": "personal_carbon_assessment"}},
            total_kg_co2=None, coverage_status="partial",
            created_at=datetime(2025, 12, 31, 12, tzinfo=timezone.utc),
        )
        personal_latest = CarbonAssessment(
            id=UUID(int=2),
            user_id=user_id,
            period_start=date(2025, 12, 1), period_end=date(2025, 12, 31),
            activity_data=[{
                "record_type": "personal_carbon_assessment",
                "answers": {"electricity": {"status": "provided", "quantity": "200", "unit": "kWh"}},
                "profile": {}, "recommendations": [],
            }],
            domain_results={"capture_metadata": {"record_type": "personal_carbon_assessment"}},
            total_kg_co2=None, coverage_status="partial",
            # Same timestamp: UUID is the deterministic secondary selector.
            created_at=datetime(2025, 12, 31, 12, tzinfo=timezone.utc),
        )
        # A later Carbon API v1 record for the same month is a separate legacy
        # snapshot and must not displace the latest personal assessment.
        carbon_api = CarbonAssessment(
            user_id=user_id,
            period_start=date(2025, 12, 1), period_end=date(2025, 12, 31),
            activity_data=[{"domain": "home_energy", "activity_key": "grid_electricity_kwh", "amount": "233", "unit": "kWh"}],
            domain_results={"home_energy": {"status": "calculated", "activities": [{
                "activity_key": "grid_electricity_kwh", "amount": "233", "unit": "kWh",
                "status": "calculated", "emissions_kg_co2": "157.297993",
                "factor": {"value": "0.675098683"},
            }]}},
            total_kg_co2=Decimal("157.297993"), coverage_status="partial",
            created_at=datetime(2026, 1, 3, 12, tzinfo=timezone.utc),
        )
        db.add_all([personal_old, personal_latest, carbon_api])
        db.commit()
        latest_personal_id = personal_latest.id
    finally:
        db.close()

    latest = client.get("/api/v1/sustainability/assessments/latest")
    assert latest.status_code == 200
    assert latest.json()["assessment"]["id"] == str(latest_personal_id)
    assert latest.json()["assessment"]["answers"]["electricity"]["quantity"] == "200"

    db = database_dependencies.SessionLocal()
    try:
        assert db.query(CarbonAssessment).filter(CarbonAssessment.user_id == user_id).count() == 3
        assert {row.period_start for row in db.query(CarbonAssessment).filter(CarbonAssessment.user_id == user_id)} == {date(2025, 12, 1)}
    finally:
        db.close()


def test_assessment_submission_accepts_unknown_answers_and_blank_optional_fields(client):
    _register(client)
    payload = _assessment_payload(
        profile={"household_size": None, "general_location": None, "living_arrangement": "unknown"},
        answers={
            "electricity": {"status": "unknown"},
            "transportation": {"status": "unknown"},
            "water": {"status": "not_applicable"},
            "waste": {"status": "unknown"},
        },
        habits={
            "uses_led_lighting": "unknown", "public_transport_available": "unknown",
            "known_water_leak": "unknown", "separates_waste": "unknown",
        },
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-blank-optional-01"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["answers"]["electricity"] == {"status": "unknown"}
    assert body["answers"]["transportation"] == {"status": "unknown"}
    assert body["answers"]["water"] == {"status": "not_applicable"}
    assert body["answers"]["waste"] == {"status": "unknown"}
    assert body["total_kg_co2"] is None


def test_measured_road_fuel_is_rejected_as_a_removed_assessment_activity(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "10", "unit": "L",
            "activity_code": "transportation.road_fuel_consumed", "fuel_type": "petrol",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "removed-road-fuel-0001"},
    )
    assert response.status_code == 422
    assert "only personal road-vehicle distance" in response.text

def test_intracity_public_bus_activity_is_rejected_from_assessment(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "100", "unit": "passenger_km",
            "activity_code": "transportation.public_intracity_bus_passenger_distance",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "removed-bus-0000001"},
    )
    assert response.status_code == 422

def test_bengaluru_water_operational_energy_estimate_uses_period_valid_grid_factor(client):
    _register(client)
    _add_electricity_factor()
    payload = _assessment_payload(
        profile={"household_size": 2, "general_location": "Bengaluru", "living_arrangement": "family"},
        answers=_answers(
            electricity={"status": "unknown"}, transportation={"status": "unknown"},
            water={"status": "provided", "quantity": "1000", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
            waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "water-case-00000001"},
    )
    assert response.status_code == 201
    result = response.json()["domain_results"]["water"]
    assert result["status"] == "estimated"
    assert result["emissions"] == "0.985000"
    assert result["emissions_unit"] == "kgCO2"
    assert result["activities"][0]["factor"]["water_energy_intensity_kwh_per_kl"] == "1.97"
    assert response.json()["total_kg_co2"] is None


def test_partial_operational_co2_total_sums_same_period_electricity_and_water(client):
    _register(client)
    _add_cea_electricity_factor()
    payload = _assessment_payload(
        profile={"household_size": 2, "general_location": "Bengaluru", "living_arrangement": "family"},
        answers=_answers(
            electricity={"status": "provided", "quantity": "74", "unit": "kWh"},
            transportation={"status": "unknown"},
            water={"status": "provided", "quantity": "772.7366", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
            waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "partial-total-co2-0001"},
    )
    assert response.status_code == 201
    body = response.json()
    partial = body["calculation_summary"]["partial_total"]
    assert partial["status"] == "calculated"
    assert partial["value"] == "50.985000"
    assert partial["unit"] == "kgCO2"
    assert partial["unit"] != "kgCO2e"
    assert partial["period_start"] == "2025-05-01"
    assert partial["period_end"] == "2025-05-31"
    assert partial["included_categories"] == ["electricity", "water"]
    assert {item["category"] for item in partial["excluded_categories"]} == {"transportation", "waste"}
    combined = body["calculation_summary"]["combined_emissions_summary"]
    assert combined["status"] == "partial"
    assert combined["value"] == "50.985000"
    assert combined["unit"] == "kgCO2e"
    assert combined["included_categories"] == ["electricity", "water"]
    assert {item["category"] for item in combined["excluded_categories"]} == {"transportation", "waste"}
    assert all(item["conversion"] == "CO2 GWP100 = 1; numeric value preserved" for item in combined["category_contributions"])
    assert body["total_kg_co2"] is None
    assert body["calculation_summary"]["complete_footprint_status"] == "incomplete"
    complete = body["calculation_summary"]["complete_four_category_total"]
    assert complete["status"] == "unavailable"
    assert complete["value"] is None
    assert complete["unit"] == "kgCO2e"
    assert {item["category"] for item in complete["excluded_categories"]} == {
        "transportation", "water", "waste",
    }
    complete_reasons = {item["category"]: item["reason"] for item in complete["excluded_categories"]}
    assert complete_reasons["water"] == "historical_water_proxy_not_compatible_with_complete_four_category_total"
    assert complete["eligible_categories"] == ["electricity"]
    quantified = body["calculation_summary"]["total_quantified_emissions_estimate"]
    assert quantified["status"] == "partial"
    assert quantified["value"] == "50.985000"
    assert quantified["unit"] == "kgCO2e"
    assert quantified["included_categories"] == ["electricity", "water"]
    assert all(item["conversion"] == "GWP100(CO2)=1; numeric value preserved" for item in quantified["category_contributions"])
    assert quantified["is_complete_personal_footprint"] is False
    # The display subtotal is separate; it is not added to the compatible subset.
    assert quantified["value"] == combined["value"] == partial["value"]
    assert quantified["aggregation_method"] == "presentation_subtotal_of_saved_category_results_only"


def test_total_quantified_estimate_sums_same_period_saved_results_and_keeps_provenance():
    period = {"period_start": "2025-12-01", "period_end": "2025-12-31"}
    grid = {
        "source_name": "Central Electricity Authority, CO2 Baseline Database v22",
        "source_version": "22.0", "source_url": "https://example.invalid/cea",
        "version": "cea-v22", "emissions_unit": "kgCO2", "valid_from": "2025-04-01",
        "valid_to": "2026-03-31", "methodology": "grid generation operational CO2",
    }
    transport_factor = {"source_name": "Smart Freight Centre India", "version": "SFC India V1.0", "source_url": "https://example.invalid/sfc"}
    water_factor = {
        "water_source_name": "Bengaluru 2016/17 water-system study", "water_source_version": "2016-17-case-study",
        "grid_factor": grid,
    }
    waste_factor = {"source_name": "IPCC composting method", "source_version": "Volume 5 / AR6 GWP100"}
    results = {
        "home_energy": {"status": "calculated", "activities": [{"status": "calculated", "emissions_kg_co2": "135.019737", "factor": grid}]},
        "transport": {"status": "estimated", "emissions": "4.786792", "emissions_unit": "kgCO2e", "accounting_boundary": "road_fuel_well_to_wheel", **period, "activities": [{"status": "estimated", "factor": transport_factor}]},
        "water": {"status": "estimated", "emissions": "2.361981", "emissions_unit": "kgCO2", "accounting_boundary": "water_system_operational_electricity_historical_proxy", **period, "activities": [{"status": "estimated", "factor": water_factor}]},
        "waste": {"status": "estimated", "emissions": "3.801440", "emissions_unit": "kgCO2e", "coverage_status": "partial", "accounting_boundary": "waste_composting_direct_process_ghg", **period, "activities": [{"status": "estimated", "factor": waste_factor}]},
    }
    summary = _calculation_summary(results, date(2025, 12, 1), date(2025, 12, 31))
    quantified = summary["total_quantified_emissions_estimate"]
    assert quantified["value"] == "145.969950"
    assert quantified["unit"] == "kgCO2e"
    assert quantified["included_categories"] == ["electricity", "transportation", "water", "waste"]
    assert quantified["is_complete_personal_footprint"] is False
    assert {item["category"]: item["source_unit"] for item in quantified["category_contributions"]} == {
        "electricity": "kgCO2", "transportation": "kgCO2e", "water": "kgCO2", "waste": "kgCO2e",
    }
    assert quantified["category_contributions"][0]["factor_provenance"][0]["source_name"].startswith("Central Electricity Authority")
    assert any(source["source_name"] == "Bengaluru 2016/17 water-system study" for source in quantified["category_contributions"][2]["factor_provenance"])
    assert summary["combined_emissions_summary"]["value"] != quantified["value"]
    assert summary["complete_four_category_total"]["status"] == "unavailable"

    results["waste"]["period_start"] = "2026-01-01"
    mismatched = _calculation_summary(results, date(2025, 12, 1), date(2025, 12, 31))["total_quantified_emissions_estimate"]
    assert mismatched["value"] == "142.168510"
    assert {item["category"] for item in mismatched["excluded_categories"]} == {"waste"}

    results["transport"]["status"] = "unavailable"
    results["transport"]["reason"] = "no_fuel_factor_valid_for_selected_period"
    results["waste"]["status"] = "unavailable"
    results["waste"]["emissions"] = None
    missing = _calculation_summary(results, date(2025, 12, 1), date(2025, 12, 31))["total_quantified_emissions_estimate"]
    assert missing["value"] == "137.381718"
    assert {item["category"] for item in missing["excluded_categories"]} >= {"transportation", "waste"}

    without_source = copy.deepcopy(results)
    without_source["transport"]["status"] = "estimated"
    without_source["transport"]["emissions"] = "4.786792"
    without_source["transport"]["factor_provenance"] = None
    without_source["transport"]["activities"][0]["factor"] = {"accounting_boundary": "road_fuel_well_to_wheel"}
    provenance_check = _calculation_summary(without_source, date(2025, 12, 1), date(2025, 12, 31))["total_quantified_emissions_estimate"]
    assert "transportation" not in provenance_check["included_categories"]
    assert {item["category"]: item["reason"] for item in provenance_check["excluded_categories"]}["transportation"] == "factor_source_or_accounting_boundary_not_saved"


def test_legacy_assessment_response_adds_presentation_sum_without_changing_stored_snapshot(client):
    _register(client)
    _add_cea_electricity_factor()
    payload = _assessment_payload(profile={"household_size": 2, "general_location": "Bengaluru", "living_arrangement": "family"}, answers=_answers(
        electricity={"status": "provided", "quantity": "74", "unit": "kWh"},
        transportation={"status": "unknown"},
        water={"status": "provided", "quantity": "772.7366", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
        waste={"status": "unknown"},
    ))
    response = client.post("/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "legacy-quantified-0001"})
    assert response.status_code == 201, response.text
    assessment_id = response.json()["id"]
    assert response.json()["calculation_summary"]["total_quantified_emissions_estimate"]["value"] == "50.985000"

    db = database_dependencies.SessionLocal()
    try:
        row = db.get(CarbonAssessment, UUID(assessment_id))
        snapshot = copy.deepcopy(row.activity_data)
        snapshot[0]["calculation_summary"].pop("total_quantified_emissions_estimate")
        row.activity_data = snapshot
        db.commit()
    finally:
        db.close()

    latest = client.get("/api/v1/sustainability/assessments/latest").json()["assessment"]
    assert latest["calculation_summary"]["total_quantified_emissions_estimate"]["value"] == "50.985000"
    db = database_dependencies.SessionLocal()
    try:
        stored = db.get(CarbonAssessment, UUID(assessment_id))
        assert "total_quantified_emissions_estimate" not in stored.activity_data[0]["calculation_summary"]
    finally:
        db.close()


def test_partial_total_excludes_co2e_and_missing_categories_without_zero_filling(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={"status": "unknown"},
        water={"status": "not_applicable"},
        waste={"status": "provided", "quantity": "10", "unit": "kg", "waste_category": "organic_wet", "waste_treatment": "composted"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "partial-total-units-01"},
    )
    assert response.status_code == 201
    partial = response.json()["calculation_summary"]["partial_total"]
    assert partial["status"] == "unavailable"
    assert partial["value"] is None
    assert partial["included_categories"] == []
    assert {item["category"] for item in partial["excluded_categories"]} == {
        "electricity", "transportation", "water", "waste",
    }
    combined = response.json()["calculation_summary"]["combined_emissions_summary"]
    assert combined["status"] == "unavailable"
    assert combined["value"] is None
    assert combined["unit"] == "kgCO2e"
    assert combined["reason"] == "no_compatible_calculated_category_results"
    assert {item["category"] for item in combined["excluded_categories"]} >= {"transportation", "waste"}
    assert response.json()["total_kg_co2"] is None

def test_partial_total_rejects_different_period_and_nonmatching_units():
    factor = {
        "source_name": "Grid source", "source_version": "v1", "source_url": "https://example.invalid/grid",
        "version": "factor-v1", "value": "0.5", "activity_unit": "kWh",
        "geography": "Region X", "valid_from": "2025-01-01", "valid_to": "2025-12-31",
        "emissions_unit": "kgCO2", "methodology": "Grid generation emissions",
    }
    results = {
        "home_energy": {"status": "calculated", "activities": [{
            "status": "calculated", "emissions_kg_co2": "2", "factor": factor,
        }]},
        "water": {"status": "estimated", "metric": "co2", "emissions": "3", "emissions_unit": "kgCO2",
                  "period_start": "2025-04-01", "period_end": "2025-04-30",
                  "activities": [{"factor": {"grid_factor": factor}}]},
        "transport": {"status": "estimated", "metric": "co2e", "emissions": "4", "emissions_unit": "kgCO2e",
                       "activities": [{"factor": factor}]},
        "waste": {"status": "unknown"},
    }
    summary = _calculation_summary(results, date(2025, 5, 1), date(2025, 5, 31))
    partial = summary["partial_total"]
    assert partial["value"] == "2.000000"
    assert partial["included_categories"] == ["electricity"]
    reasons = {item["category"]: item["reason"] for item in partial["excluded_categories"]}
    assert reasons["water"] == "reporting_period_differs_from_assessment"
    assert reasons["transportation"] == "not_kgCO2_with_comparable_grid_factor_provenance"
    assert summary["assessment_period"] == {"start": "2025-05-01", "end": "2025-05-31"}


def test_complete_four_category_total_requires_all_same_period_recognized_boundaries():
    grid = {
        "source_name": "Central Electricity Authority, CO2 Baseline Database Version 22.0",
        "source_version": "22.0", "source_url": "https://example.invalid/cea", "version": "cea-v22",
        "value": "0.5", "activity_unit": "kWh", "emissions_unit": "kgCO2",
        "geography": "India unified grid", "valid_from": "2025-01-01", "valid_to": "2025-12-31",
        "methodology": "CEA weighted average generation factor",
    }
    period = {"period_start": "2025-05-01", "period_end": "2025-05-31"}
    results = {
        "home_energy": {"status": "calculated", "activities": [{
            "status": "calculated", "emissions_kg_co2": "1", "factor": grid,
        }]},
        "transport": {"status": "estimated", "emissions": "2", "emissions_unit": "kgCO2e",
                       "accounting_boundary": "road_fuel_well_to_wheel", **period,
                       "activities": [{"factor": {"accounting_boundary": "road_fuel_well_to_wheel"}}]},
        "water": {"status": "estimated", "emissions": "3", "emissions_unit": "kgCO2",
                  "accounting_boundary": "water_system_verified_supply_and_wastewater", **period,
                  "activities": [{"factor": {"grid_factor": grid}}]},
        "waste": {"status": "estimated", "emissions": "4", "emissions_unit": "kgCO2e",
                  "accounting_boundary": "waste_composting_direct_process_ghg", **period,
                  "activities": [{"factor": {"accounting_boundary": "waste_composting_direct_process_ghg"}}]},
    }
    summary = _calculation_summary(results, date(2025, 5, 1), date(2025, 5, 31))
    complete = summary["complete_four_category_total"]
    assert complete["status"] == "calculated"
    assert complete["value"] == "10.000000"
    assert complete["unit"] == "kgCO2e"
    assert complete["included_categories"] == ["electricity", "transportation", "water", "waste"]
    assert complete["excluded_categories"] == []

    results["waste"]["period_end"] = "2025-06-01"
    mismatched = _calculation_summary(results, date(2025, 5, 1), date(2025, 5, 31))["complete_four_category_total"]
    assert mismatched["status"] == "unavailable"
    assert mismatched["value"] is None
    assert mismatched["included_categories"] == []
    assert mismatched["eligible_categories"] == ["electricity", "transportation", "water"]
    assert {item["category"] for item in mismatched["excluded_categories"]} == {"waste"}


def test_four_category_total_stays_unavailable_without_explicit_common_boundary_provenance():
    factor = {
        "source_name": "Synthetic grid source", "source_version": "v1", "source_url": "https://example.invalid/grid",
        "version": "grid-v1", "value": "0.5", "activity_unit": "kWh", "emissions_unit": "kgCO2",
        "geography": "Synthetic region", "valid_from": "2025-01-01", "valid_to": "2025-12-31",
        "methodology": "Synthetic test only",
    }
    results = {
        "home_energy": {"status": "calculated", "activities": [{
            "status": "calculated", "emissions_kg_co2": "1", "factor": factor,
        }]},
        "transport": {"status": "estimated", "emissions": "2", "emissions_unit": "kgCO2",
                       "period_start": "2025-05-01", "period_end": "2025-05-31", "activities": [{"factor": factor}]},
        "water": {"status": "estimated", "emissions": "3", "emissions_unit": "kgCO2",
                  "period_start": "2025-05-01", "period_end": "2025-05-31", "activities": [{"factor": {"grid_factor": factor}}]},
        "waste": {"status": "estimated", "emissions": "4", "emissions_unit": "kgCO2",
                  "period_start": "2025-05-01", "period_end": "2025-05-31", "activities": [{"factor": factor}]},
    }
    summary = _calculation_summary(results, date(2025, 5, 1), date(2025, 5, 31))
    complete = summary["complete_four_category_total"]
    assert complete["status"] == "unavailable"
    assert complete["value"] is None
    assert complete["unit"] == "kgCO2e"
    assert complete["reason"] == "compatible_calculated_results_and_common_accounting_boundary_not_established"
    assert {item["category"] for item in complete["excluded_categories"]} == {
        "electricity", "transportation", "water", "waste",
    }
    assert summary["partial_total"]["value"] == "10.000000"


def test_bengaluru_water_estimate_is_unavailable_without_period_valid_grid_factor(client):
    _register(client)
    _add_electricity_factor()  # valid only through 2025; this April 2026 period is outside it
    payload = _assessment_payload(
        period_start="2026-04-01", period_end="2026-04-30",
        profile={"household_size": 2, "general_location": "Bengaluru", "living_arrangement": "family"},
        answers=_answers(
            electricity={"status": "unknown"}, transportation={"status": "unknown"},
            water={"status": "provided", "quantity": "1000", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
            waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "water-no-grid-factor-01"},
    )
    assert response.status_code == 201
    water = response.json()["domain_results"]["water"]
    assert water["status"] == "unavailable"
    assert water["emissions"] is None
    assert water["activities"][0]["reason"] == "no_factor_valid_for_period"


def test_april_2026_electricity_factor_outside_validity_is_unavailable_not_zero(client):
    _register(client)
    _add_electricity_factor()
    payload = _assessment_payload(
        period_start="2026-04-01", period_end="2026-04-30",
        answers=_answers(
            electricity={"status": "provided", "quantity": "245", "unit": "kWh"},
            transportation={"status": "unknown"}, water={"status": "unknown"}, waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "april-2026-grid-period-01"},
    )
    assert response.status_code == 201
    body = response.json()
    activity = body["domain_results"]["home_energy"]["activities"][0]
    assert activity["status"] == "unavailable"
    assert activity["reason"] == "no_factor_valid_for_period"
    assert body["known_emissions_kg_co2"] is None
    assert body["calculation_summary"]["partial_total"]["value"] is None
    assert body["calculation_summary"]["combined_emissions_summary"]["status"] == "unavailable"
    assert body["calculation_summary"]["combined_emissions_summary"]["value"] is None
    assert body["calculation_summary"]["combined_emissions_summary"]["reason"] == "no_compatible_calculated_category_results"
    assert body["total_kg_co2"] is None


def test_november_2026_keeps_only_unsupported_category_emissions_unavailable_and_snapshot_stable(client):
    _register(client)
    _add_electricity_factor()  # Synthetic fixture covers 2025 only; never carried forward.
    payload = _assessment_payload(
        period_start="2026-11-01", period_end="2026-11-30",
        profile={"household_size": 1, "general_location": "Bengaluru", "living_arrangement": "alone"},
        answers=_answers(
            electricity={"status": "provided", "quantity": "249.999", "unit": "kWh"},
            transportation={
                "status": "provided", "quantity": "78", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
            },
            water={"status": "provided", "quantity": "154", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
            waste={"status": "provided", "quantity": "54", "unit": "kg", "waste_category": "dry_recyclable", "waste_treatment": "recycled"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "november-2026-category-check"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["period_start"], body["period_end"]) == ("2026-11-01", "2026-11-30")

    electricity = body["domain_results"]["home_energy"]["activities"][0]
    assert electricity["status"] == "unavailable"
    assert electricity["reason"] == "no_factor_valid_for_period"
    assert electricity["emissions_kg_co2"] is None

    transport = body["domain_results"]["transport"]
    assert transport["status"] == "estimated"
    assert transport["emissions"] == "4.595292"
    assert transport["emissions_unit"] == "kgCO2e"
    assert transport["activities"][0]["estimated_fuel_litres"] == "1.560000"
    assert transport["activities"][0]["factor"]["factor_components"] == {
        "ttw_kg_co2e_per_litre": "2.232", "wtt_kg_co2e_per_litre": "0.7137",
        "wtw_kg_co2e_per_litre": "2.9457",
        "wtt_uplift_basis": "GLEC Framework v3.1 European TTW-to-WTW ratio",
    }
    assert transport["activities"][0]["factor"]["valid_from"] is None
    assert transport["activities"][0]["factor"]["valid_to"] is None
    assert transport["activities"][0]["factor"]["publication_date"] == "2025-05-01"

    water = body["domain_results"]["water"]
    assert water["status"] == "unavailable"
    assert water["reason"] == "no_factor_valid_for_period"
    water_activity = water["activities"][0]
    assert water_activity["water_energy_proxy_kwh"] == "0.303380"
    assert water_activity["factor"]["water_valid_from"] is None
    assert "not validated as current utility performance" in water_activity["factor"]["water_reference_period"]
    assert water["emissions"] is None

    waste = body["domain_results"]["waste"]
    assert waste["status"] == "unavailable"
    assert waste["reason"] == "no_supported_waste_category_treatment_method"
    assert waste["activities"][0]["amount"] == "54"
    assert waste["activities"][0]["unit"] == "kg"
    assert waste["emissions_kg_co2"] is None
    assert body["calculation_summary"]["complete_four_category_total"]["status"] == "unavailable"
    assert body["calculation_summary"]["complete_four_category_total"]["value"] is None
    indicative = body["calculation_summary"]["indicative_known_emissions_aggregate"]
    assert indicative["period_start"] == "2026-11-01"
    assert indicative["period_end"] == "2026-11-30"
    assert indicative["included_categories"] == ["transportation"]
    assert indicative["excluded_categories"] == [
        {"category": "electricity", "reason": "no_factor_valid_for_period"},
        {"category": "water", "reason": "no_factor_valid_for_period"},
        {"category": "waste", "reason": "no_supported_waste_category_treatment_method"},
    ]
    assert {item["category"] for item in body["calculation_summary"]["complete_four_category_total"]["excluded_categories"]} == {
        "electricity", "water", "waste",
    }
    assert body["calculation_summary"]["partial_total"]["value"] is None
    assert body["total_kg_co2"] is None

    # Reading the saved snapshot returns the stored result; it does not recalculate it.
    latest = client.get("/api/v1/sustainability/assessments/latest").json()["assessment"]
    assert latest["id"] == body["id"]
    assert latest["domain_results"] == body["domain_results"]
    assert latest["calculation_summary"] == body["calculation_summary"]
    assert latest["calculation_summary"]["indicative_known_emissions_aggregate"] == indicative
    assert latest["domain_results"]["waste"]["reason"] == "no_supported_waste_category_treatment_method"


def test_composted_organic_waste_uses_ipcc_defaults_without_avoided_credit(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"},
        waste={"status": "provided", "quantity": "10", "unit": "kg", "waste_category": "organic_wet", "waste_treatment": "composted"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "compost-case-000001"},
    )
    assert response.status_code == 201
    result = response.json()["domain_results"]["waste"]
    assert result["status"] == "estimated"
    assert result["emissions"] == "1.652800"
    assert result["emissions_unit"] == "kgCO2e"
    assert "No avoided-emissions" in result["activities"][0]["factor"]["assumption"]
    assert response.json()["total_kg_co2"] is None


def test_unsupported_water_and_waste_treatment_remain_unavailable_not_zero(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"},
        water={"status": "provided", "quantity": "500", "unit": "L"},
        waste={"status": "provided", "quantity": "3", "unit": "kg", "waste_category": "plastic", "waste_treatment": "recycled"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "unknown-method-0001"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["domain_results"]["water"]["status"] == "unavailable"
    assert body["domain_results"]["water"]["emissions_kg_co2"] is None
    assert body["domain_results"]["waste"]["status"] == "unavailable"
    assert body["domain_results"]["waste"]["emissions_kg_co2"] is None
    assert body["total_kg_co2"] is None


def test_ev_charging_activity_is_rejected_from_assessment(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "provided", "quantity": "250", "unit": "kWh"},
        transportation={
            "status": "provided", "quantity": "20", "unit": "kWh",
            "activity_code": "transportation.ev_charging_electricity",
            "ev_charging_in_household_electricity": "yes",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "removed-ev-capture-0001"},
    )
    assert response.status_code == 422

def test_external_ev_charging_activity_is_rejected_from_assessment(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "20", "unit": "kWh",
            "activity_code": "transportation.ev_charging_electricity",
            "ev_charging_in_household_electricity": "no",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "removed-ev-external-01"},
    )
    assert response.status_code == 422

def test_personal_vehicle_distance_without_vehicle_factor_is_not_guessed(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "60", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "road-distance-no-factor1"},
    )
    assert response.status_code == 201
    transport = response.json()["domain_results"]["transport"]
    assert transport["status"] == "unavailable"
    assert transport["activities"][0]["reason"] == "vehicle_fuel_or_type_not_supported_for_distance_estimate"
    assert transport["emissions_kg_co2"] is None
    latest = client.get("/api/v1/sustainability/assessments/latest")
    assert latest.status_code == 200
    saved_transport = latest.json()["assessment"]["domain_results"]["transport"]
    assert saved_transport["status"] == "unavailable"
    assert saved_transport["reason"] == "vehicle_fuel_or_type_not_supported_for_distance_estimate"
    assert saved_transport["emissions_kg_co2"] is None


def test_petrol_two_wheeler_uses_user_mileage_and_period_valid_factor(client):
    _register(client)
    _add_fuel_factor("petrol", "2.9457")
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "76", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "two-wheeler-user-mileage-01"},
    )
    assert response.status_code == 201, response.text
    result = response.json()["domain_results"]["transport"]
    activity = result["activities"][0]
    assert result["emissions"] == "4.477464"
    assert result["emissions_unit"] == "kgCO2e"
    assert activity["amount"] == "76"
    assert activity["estimated_fuel_litres"] == "1.520000"
    assert activity["fuel_efficiency_km_per_litre"] == "50"
    assert activity["fuel_efficiency_status"] == "user_supplied"
    assert activity["fuel_estimation_formula"] == "measured vehicle_km / user-supplied km_per_litre"
    assert activity["factor"]["valid_from"] == "2025-01-01"
    assert activity["factor"]["valid_to"] == "2025-12-31"
    assert "not measured fuel use" in activity["assumption"]


def test_petrol_two_wheeler_without_user_mileage_does_not_substitute_default(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "76", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "two-wheeler-no-default-01"},
    )
    assert response.status_code == 201
    transport = response.json()["domain_results"]["transport"]
    assert transport["status"] == "unavailable"
    assert transport["activities"][0]["reason"] == "user_supplied_fuel_efficiency_required_for_estimate"
    assert transport["activities"][0]["fuel_efficiency_km_per_litre"] is None
    assert transport["emissions"] is None


def test_petrol_two_wheeler_rejects_nonpositive_mileage_and_car_rejects_excessive_mileage(client):
    _register(client)
    for index, transport in enumerate((
        {
            "status": "provided", "quantity": "76", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "0",
        },
        {
            "status": "provided", "quantity": "76", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "-1",
        },
    )):
        payload = _assessment_payload(answers=_answers(
            electricity={"status": "unknown"}, transportation=transport,
            water={"status": "unknown"}, waste={"status": "unknown"},
        ))
        response = client.post(
            "/api/v1/sustainability/assessments", json=payload,
            headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": f"invalid-two-wheeler-mileage-{index}"},
        )
        assert response.status_code == 422

    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"},
        transportation={
            "status": "provided", "quantity": "76", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "car", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "100.001",
        },
        water={"status": "unknown"}, waste={"status": "unknown"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "misapplied-two-wheeler-mileage"},
    )
    assert response.status_code == 422


def test_petrol_car_distance_uses_user_mileage_and_sfc_components(client):
    _register(client)
    payload = _assessment_payload(
        period_start="2026-05-01", period_end="2026-05-31",
        answers=_answers(
            electricity={"status": "unknown"},
            transportation={
                "status": "provided", "quantity": "100", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "car", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "15",
            },
            water={"status": "unknown"}, waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "petrol-car-user-mileage-valid-01"},
    )
    assert response.status_code == 201, response.text
    result = response.json()["domain_results"]["transport"]
    activity = result["activities"][0]
    assert result["status"] == "estimated"
    assert result["emissions"] == "19.638000"
    assert result["emissions_unit"] == "kgCO2e"
    assert activity["estimated_fuel_litres"] == "6.666667"
    assert activity["fuel_efficiency_km_per_litre"] == "15"
    assert activity["fuel_efficiency_status"] == "user_supplied"
    assert activity["emissions_components"]["ttw_kg_co2e"] == "14.880000"
    assert activity["emissions_components"]["wtt_kg_co2e"] == "4.758000"
    assert activity["emissions_components"]["wtw_kg_co2e"] == "19.638000"
    assert activity["factor"]["value"] == "2.9457"
    assert activity["factor"]["valid_from"] is None
    assert activity["factor"]["valid_to"] is None
    assert activity["factor"]["source_name"] == "Smart Freight Centre India, India Default GHG Emission Values V1.0"
    assert "not measured fuel use" in activity["assumption"]


def test_petrol_car_distance_rejects_missing_nonpositive_invalid_and_unreasonable_mileage(client):
    _register(client)
    for index, mileage in enumerate((None, "0", "-1", "not-a-number", "100.001")):
        transportation = {
            "status": "provided", "quantity": "100", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "car", "fuel_type": "petrol",
        }
        if mileage is not None:
            transportation["fuel_efficiency_km_per_litre"] = mileage
        payload = _assessment_payload(answers=_answers(
            electricity={"status": "unknown"}, transportation=transportation,
            water={"status": "unknown"}, waste={"status": "unknown"},
        ))
        response = client.post(
            "/api/v1/sustainability/assessments", json=payload,
            headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": f"invalid-petrol-car-mileage-{index}"},
        )
        assert response.status_code == 422


def test_fuel_factor_must_cover_the_whole_selected_assessment_period(client):
    _register(client)
    _add_fuel_factor("petrol", "2.9457")
    payload = _assessment_payload(
        period_start="2024-04-01", period_end="2024-04-30",
        answers=_answers(
            electricity={"status": "unknown"},
            transportation={
                "status": "provided", "quantity": "76", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
            },
            water={"status": "unknown"}, waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "two-wheeler-invalid-period-01"},
    )
    assert response.status_code == 201
    transport = response.json()["domain_results"]["transport"]
    assert transport["status"] == "unavailable"
    assert transport["activities"][0]["estimated_fuel_litres"] == "1.520000"
    assert transport["activities"][0]["reason"] == "no_fuel_factor_valid_for_selected_period"
    assert transport["emissions"] is None


def test_sfc_petrol_factor_is_not_applied_before_its_publication_month(client):
    _register(client)
    payload = _assessment_payload(
        period_start="2025-04-01", period_end="2025-04-30",
        answers=_answers(
            electricity={"status": "unknown"},
            transportation={
                "status": "provided", "quantity": "78", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
            },
            water={"status": "unknown"}, waste={"status": "unknown"},
        ),
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "sfc-before-publication-01"},
    )
    assert response.status_code == 201
    result = response.json()["domain_results"]["transport"]
    assert result["status"] == "unavailable"
    assert result["reason"] == "no_fuel_factor_valid_for_selected_period"
    assert result["activities"][0]["estimated_fuel_litres"] == "1.560000"


def test_waste_material_breakdown_is_preserved_without_fabricating_unclassified_mass(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"},
        waste={"status": "provided", "quantity": "54", "unit": "kg", "waste_category": "dry_recyclable",
               "waste_treatment": "recycled", "waste_material_breakdown": {"paper_kg": "12", "plastic_kg": "8"}},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "waste-material-breakdown-01"},
    )
    assert response.status_code == 201, response.text
    waste = response.json()["domain_results"]["waste"]
    assert waste["status"] == "unavailable"
    activity = waste["activities"][0]
    assert activity["measured_material_kg"] == {"paper_kg": "12", "plastic_kg": "8"}
    assert activity["unallocated_material_kg"] == "34"
    assert "no factor is applied" in activity["material_breakdown_note"]
    assert response.json()["answers"]["waste"]["waste_material_breakdown"] == {"paper_kg": "12", "plastic_kg": "8"}


def test_waste_material_breakdown_cannot_exceed_measured_total(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"},
        waste={"status": "provided", "quantity": "20", "unit": "kg", "waste_category": "dry_recyclable",
               "waste_treatment": "recycled", "waste_material_breakdown": {"paper_kg": "12", "plastic_kg": "9"}},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "waste-material-over-total-01"},
    )
    assert response.status_code == 422
    assert "cannot exceed the measured total" in response.text


def test_material_specific_waste_uses_only_measured_compostable_organic_mass(client):
    _register(client)
    entries = [
        {"material": "organic_wet", "quantity_kg": "4", "treatment": "composting"},
        {"material": "paper_cardboard", "quantity_kg": "2", "treatment": "recycling"},
        {"material": "plastic", "quantity_kg": "1", "treatment": "landfill"},
        {"material": "glass", "quantity_kg": "1", "treatment": "incineration"},
        {"material": "metal", "quantity_kg": "1", "treatment": "unknown"},
    ]
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"},
        waste={"status": "provided", "quantity": "10", "unit": "kg", "waste_material_treatments": entries},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "material-treatment-partial-01"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    waste = body["domain_results"]["waste"]
    activity = waste["activities"][0]
    assert waste["status"] == "estimated"
    assert waste["emissions"] == "0.661120"
    assert waste["coverage_status"] == "partial"
    assert activity["calculated_quantity_kg"] == "4"
    assert activity["unquantified_quantity_kg"] == "6"
    assert activity["unallocated_material_kg"] == "1"
    assert activity["factor"]["source_name"].startswith("2006 IPCC Guidelines")
    by_treatment = {entry["treatment"]: entry for entry in activity["material_treatment_results"]}
    assert by_treatment["composting"]["status"] == "estimated"
    assert by_treatment["recycling"]["reason"] == "no_documented_household_recycling_process_factor_or_boundary"
    assert by_treatment["landfill"]["reason"] == "landfill_method_requires_site_and_historical_waste_stream_data"
    assert by_treatment["incineration"]["reason"] == "incineration_method_requires_facility_specific_process_and_gas_inputs"
    assert by_treatment["unknown"]["reason"] == "waste_treatment_not_recorded"
    assert body["answers"]["waste"]["waste_material_treatments"] == entries
    assert body["calculation_summary"]["category_results"]["waste"]["coverage_status"] == "partial"
    assert {item["category"] for item in body["calculation_summary"]["complete_four_category_total"]["excluded_categories"]} == {
        "electricity", "transportation", "water", "waste",
    }
    latest = client.get("/api/v1/sustainability/assessments/latest")
    assert latest.status_code == 200
    saved = latest.json()["assessment"]
    assert saved["answers"]["waste"]["waste_material_treatments"] == entries
    assert saved["domain_results"]["waste"]["emissions"] == "0.661120"


def test_material_specific_waste_without_supported_treatment_stays_unavailable(client):
    _register(client)
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"},
        waste={"status": "provided", "quantity": "3", "unit": "kg", "waste_material_treatments": [
            {"material": "plastic", "quantity_kg": "2", "treatment": "recycling"},
        ]},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "material-treatment-unavailable-01"},
    )
    assert response.status_code == 201, response.text
    waste = response.json()["domain_results"]["waste"]
    assert waste["status"] == "unavailable"
    assert waste["emissions"] is None
    assert waste["activities"][0]["material_treatment_results"][0]["reason"] == "no_documented_household_recycling_process_factor_or_boundary"
    assert waste["activities"][0]["unallocated_material_kg"] == "1"


def test_material_treatment_inputs_reject_overallocation_and_ineligible_composting(client):
    _register(client)
    base = _answers(electricity={"status": "unknown"}, transportation={"status": "unknown"}, water={"status": "unknown"})
    overallocated = _assessment_payload(answers=base | {"waste": {
        "status": "provided", "quantity": "2", "unit": "kg", "waste_material_treatments": [
            {"material": "paper_cardboard", "quantity_kg": "3", "treatment": "recycling"},
        ],
    }})
    response = client.post(
        "/api/v1/sustainability/assessments", json=overallocated,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "material-treatment-overallocated-01"},
    )
    assert response.status_code == 422
    assert "cannot exceed the measured total" in response.text

    invalid_compost = _assessment_payload(answers=base | {"waste": {
        "status": "provided", "quantity": "1", "unit": "kg", "waste_material_treatments": [
            {"material": "plastic", "quantity_kg": "1", "treatment": "composting"},
        ],
    }})
    response = client.post(
        "/api/v1/sustainability/assessments", json=invalid_compost,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "material-treatment-invalid-compost-01"},
    )
    assert response.status_code == 422
    assert "only supported for explicitly measured organic/wet waste" in response.text


def test_invalid_fuel_unit_and_water_benchmark_location_are_rejected(client):
    _register(client)
    wrong_fuel_unit = _assessment_payload(answers=_answers(
        transportation={
            "status": "provided", "quantity": "2", "unit": "L",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "car", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "15",
        },
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=wrong_fuel_unit,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "bad-fuel-unit-0001"},
    )
    assert response.status_code == 422

    wrong_location = _assessment_payload(answers=_answers(
        water={"status": "provided", "quantity": "100", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
    ))
    response = client.post(
        "/api/v1/sustainability/assessments", json=wrong_location,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "bad-water-place-0001"},
    )
    assert response.status_code == 422


def test_personal_calculation_snapshots_remain_owner_scoped(client):
    _register(client, "calculator-owner-one@example.com")
    payload = _assessment_payload(answers=_answers(
        electricity={"status": "unknown"}, transportation={"status": "unknown"},
        water={"status": "unknown"}, waste={"status": "provided", "quantity": "10", "unit": "kg", "waste_category": "organic_wet", "waste_treatment": "composted"},
    ))
    created = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "owner-calc-assess-01"},
    )
    assert created.status_code == 201
    saved_result = created.json()["domain_results"]["waste"]["emissions"]
    assert saved_result == "1.652800"
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
    _register(client, "calculator-owner-two@example.com")
    latest = client.get("/api/v1/sustainability/assessments/latest").json()["assessment"]
    assert latest is None


def test_personal_assessment_idempotency_unknown_and_not_applicable_are_not_zero(client):
    _register(client)
    payload = _assessment_payload(answers={
        "electricity": {"status": "unknown"},
        "transportation": {"status": "not_applicable"},
        "water": {"status": "unknown"},
        "waste": {"status": "not_applicable"},
    })
    headers = {"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-case-0002"}
    first = client.post("/api/v1/sustainability/assessments", json=payload, headers=headers)
    second = client.post("/api/v1/sustainability/assessments", json=payload, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["domain_results"]["home_energy"]["status"] == "unknown"
    assert first.json()["domain_results"]["transport"]["status"] == "not_applicable"
    assert first.json()["total_kg_co2"] is None
    assert client.get("/api/v1/carbon/assessments").json() == []


def test_unknown_or_not_applicable_answers_do_not_generate_recommendations(client):
    _register(client)
    payload = _assessment_payload(
        answers={
            "electricity": {"status": "unknown"},
            "transportation": {"status": "not_applicable"},
            "water": {"status": "unknown"},
            "waste": {"status": "not_applicable"},
        },
        habits={
            "uses_led_lighting": "unknown",
            "public_transport_available": "not_applicable",
            "known_water_leak": "unknown",
            "separates_waste": "not_applicable",
        },
    )
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-no-triggers-01"},
    )
    assert response.status_code == 201
    assert response.json()["recommendations"] == []
    assert client.get("/api/v1/sustainability/recommendations").json()["recommendations"] == []


def test_dashboard_recommendation_flow_is_owner_scoped_and_checkins_are_not_transferred(client):
    _register(client, "checkin-owner-a@example.com", "Owner A")
    saved = client.post(
        "/api/v1/sustainability/checkins", json=_checkin_payload("2026-12-01"),
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert saved.status_code == 201
    assert len(client.get("/api/v1/sustainability/checkins").json()["checkins"]) == 1

    client.post("/logout", data={"csrf_token": _csrf(client)}, follow_redirects=False)
    _register(client, "checkin-owner-b@example.com", "Owner B")
    dashboard = client.get("/dashboard")
    history = client.get("/history")
    assert dashboard.status_code == history.status_code == 200
    assert "Welcome, Owner B" in dashboard.text
    assert "No monthly check-ins saved." in history.text
    assert client.get("/api/v1/sustainability/checkins").json()["checkins"] == []
    assert client.get("/api/v1/sustainability/recommendations").json()["recommendations"] == []


def test_profile_requires_authentication_and_shows_only_current_users_saved_data(client):
    anonymous = client.get("/profile", follow_redirects=False)
    assert anonymous.status_code == 303
    assert anonymous.headers["location"] == "/login"

    _register(client, "profile-owner-a@example.com", "Profile Owner A")
    response = client.post(
        "/api/v1/sustainability/assessments",
        json=_assessment_payload(profile={
            "household_size": 3,
            "general_location": "Owner A region marker",
            "living_arrangement": "family",
        }),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "profile-assessment-owner-a"},
    )
    assert response.status_code == 201
    owner_a_profile = client.get("/profile")
    assert owner_a_profile.status_code == 200
    assert "Profile Owner A" in owner_a_profile.text
    assert "profile-owner-a@example.com" in owner_a_profile.text
    assert "Owner A region marker" in owner_a_profile.text
    assert "Personal assessments: 1" in owner_a_profile.text

    logout = client.post(
        "/logout",
        data={"csrf_token": _csrf(client)},
        follow_redirects=False,
    )
    assert logout.status_code == 303
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "profile-owner-a@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert login.status_code == 200
    assert "Owner A region marker" in client.get("/profile").text

    _register(client, "profile-owner-b@example.com", "Profile Owner B")
    owner_b_profile = client.get("/profile")
    assert owner_b_profile.status_code == 200
    assert "Profile Owner B" in owner_b_profile.text
    assert "profile-owner-b@example.com" in owner_b_profile.text
    assert "Owner A region marker" not in owner_b_profile.text
    assert "Profile Owner A" not in owner_b_profile.text
    assert "Personal assessments: 0" in owner_b_profile.text


def test_profile_server_rendered_empty_state_is_visible_without_saved_assessments(client):
    _register(client, "profile-empty@example.com", "Profile Empty")

    response = client.get("/profile")

    assert response.status_code == 200
    assert "My Profile" in response.text
    assert "Latest saved category results" in response.text
    assert "No saved electricity calculation is available for this account." in response.text
    assert "No saved transportation calculation is available for this account." in response.text
    assert "No saved water calculation is available for this account." in response.text
    assert "No saved waste calculation is available for this account." in response.text
    assert "No personal assessment results are saved." in response.text


def test_profile_and_history_render_saved_category_estimates_and_partial_total(client):
    _register(client, "saved-results-owner@example.com", "Saved Results Owner")
    _add_cea_electricity_factor()
    payload = _assessment_payload(
        period_start="2025-11-01", period_end="2025-11-30",
        profile={"household_size": 1, "general_location": "Bengaluru", "living_arrangement": "alone"},
        answers=_answers(
            electricity={"status": "provided", "quantity": "250", "unit": "kWh"},
            transportation={
                "status": "provided", "quantity": "78", "unit": "vehicle_km",
                "activity_code": "transportation.personal_road_vehicle_distance",
                "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
            },
            water={"status": "provided", "quantity": "154", "unit": "L", "water_system": "bengaluru_centralized_2016_17"},
            waste={"status": "provided", "quantity": "54", "unit": "kg", "waste_category": "dry_recyclable", "waste_treatment": "recycled"},
        ),
    )
    created = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "profile-history-results-2025"},
    )
    assert created.status_code == 201, created.text
    snapshot = created.json()
    assert snapshot["domain_results"]["transport"]["emissions"] == "4.595292"
    assert snapshot["domain_results"]["water"]["emissions"] == "0.204811"
    assert snapshot["calculation_summary"]["combined_emissions_summary"]["value"] == "168.979482"
    assert snapshot["calculation_summary"]["complete_four_category_total"]["status"] == "unavailable"
    transport_exclusion = next(
        item for item in snapshot["calculation_summary"]["combined_emissions_summary"]["excluded_categories"]
        if item["category"] == "transportation"
    )
    rendered_transport_exclusion = (
        f"transportation ({transport_exclusion['reason']})"
    )

    profile = client.get("/profile")
    history = client.get("/history")
    for page in (profile, history):
        assert page.status_code == 200
        assert "Estimated · 4.595292 kg CO2e" in page.text
        assert "Estimated historical water proxy" in page.text
        assert "0.204811 kg CO2" in page.text
        assert "Estimated fuel consumption: 1.560000 L" in page.text
        assert "Waste emissions:</strong>" in page.text
        assert "no_supported_waste_category_treatment_method" in page.text
        assert "Complete four-category total:</strong> Unavailable" in page.text
        assert "Compatible partial subtotal:</strong> 168.979482 kg CO2e" in page.text
        assert rendered_transport_exclusion in page.text
        assert "A complete personal footprint is unavailable while transportation, water or waste calculations lack verified applicable factors and methods." not in page.text
        assert "Source: Smart Freight Centre India, India Default GHG Emission Values V1.0" in page.text
        assert "Personal assessment · 2025-11-01 to 2025-11-30" in page.text
        assert "Saved " in page.text

    for category in ("electricity", "transportation", "water", "waste"):
        assert f'data-latest-category="{category}"' in profile.text
    assert "Latest saved category results" in profile.text
    assert "Latest saved personal assessment snapshot" in profile.text
    assert "Latest complete personal assessment snapshot" not in profile.text
    assert "Source: Energy Sensitive Urban Water Planning in Developing Countries: Bengaluru 2016/17 case study" in profile.text
    assert "4.595292 kg CO2e" in profile.text
    assert "0.204811 kg CO2" in profile.text
    assert "no_supported_waste_category_treatment_method" in profile.text


def test_repeated_assessments_deduplicate_recommendations_without_losing_status_history(client):
    _register(client, "deduplicate-recommendations@example.com")
    payload = _assessment_payload(
        answers=_answers(transportation={
            "status": "provided", "quantity": "78", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
        }),
        habits={
            "uses_led_lighting": "unknown", "public_transport_available": "yes",
            "known_water_leak": "unknown", "separates_waste": "unknown",
        },
    )
    submissions = []
    for index in range(5):
        response = client.post(
            "/api/v1/sustainability/assessments", json=payload,
            headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": f"repeat-public-transit-{index}"},
        )
        assert response.status_code == 201, response.text
        submissions.append(response.json())

    recommendation_ids = [item["recommendations"][0]["id"] for item in submissions]
    assert len(set(recommendation_ids)) == 1

    # Model the older per-assessment UUID scheme in isolated test data to verify
    # existing duplicate snapshots are deduplicated in the active list only.
    db = database_dependencies.SessionLocal()
    try:
        rows = db.query(CarbonAssessment).filter(
            CarbonAssessment.id.in_([UUID(item["id"]) for item in submissions[:4]])
        ).all()
        for row in rows:
            saved = [dict(part) for part in row.activity_data]
            recommendation = dict(saved[0]["recommendations"][0])
            recommendation["id"] = str(uuid5(
                NAMESPACE_URL,
                f"ecotrack:recommendation:{row.user_id}:{row.id}:public_transport",
            ))
            saved[0]["recommendations"] = [recommendation]
            row.activity_data = saved
        db.commit()
    finally:
        db.close()

    listed = client.get("/api/v1/sustainability/recommendations").json()["recommendations"]
    assert len(listed) == 1
    recommendation = listed[0]
    assert recommendation["code"] == "public_transport"
    update = client.post(
        f"/api/v1/sustainability/recommendations/{recommendation['id']}",
        json={"status": "in_progress", "implementation_start_date": "2025-05-15"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "dedup-status-event-001"},
    )
    assert update.status_code == 200

    repeated = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "repeat-public-transit-5"},
    )
    assert repeated.status_code == 201
    current = client.get("/api/v1/sustainability/recommendations").json()["recommendations"]
    assert len(current) == 1
    assert current[0]["id"] == recommendation["id"]
    assert current[0]["status"] == "in_progress"
    events = client.get("/api/v1/sustainability/recommendations/history").json()["events"]
    assert len(events) == 1
    assert events[0]["update"]["status"] == "in_progress"


def test_personal_recommendations_use_recorded_answers_and_preserve_implemented_status(client):
    _register(client, "personalized-recommendations@example.com")
    answers = _answers(
        transportation={
            "status": "provided", "quantity": "42", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "two_wheeler", "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "48",
        },
        water={"status": "provided", "quantity": "115", "unit": "L"},
        waste={
            "status": "provided", "quantity": "8", "unit": "kg",
            "waste_material_treatments": [{"material": "paper_cardboard", "quantity_kg": "2", "treatment": "unknown"}],
        },
    )
    habits = {"uses_led_lighting": "no", "public_transport_available": "yes", "known_water_leak": "yes", "separates_waste": "unknown"}
    payload = _assessment_payload(answers=answers, habits=habits)
    first = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "personalized-evidence-0001"},
    )
    assert first.status_code == 201, first.text
    recommendations = first.json()["recommendations"]
    by_code = {item["code"]: item for item in recommendations}
    assert {"led_lighting", "public_transport", "water_leak", "confirm_recycling_route"}.issubset(by_code)
    assert "42" in by_code["public_transport"]["explanation"]
    assert "115" in by_code["water_leak"]["explanation"] or "known water leak" in by_code["water_leak"]["explanation"].lower()
    assert "2 kg paper cardboard" in by_code["confirm_recycling_route"]["explanation"]
    assert all(item["expected_benefit"] is None for item in recommendations)
    assert all(item["priority"] in {"high", "normal", "low"} for item in recommendations)

    recommendation = by_code["water_leak"]
    implemented = client.post(
        f"/api/v1/sustainability/recommendations/{recommendation['id']}",
        json={"status": "implemented", "implementation_start_date": "2026-12-01", "completion_date": "2026-12-05"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "implemented-leak-rec-0001"},
    )
    assert implemented.status_code == 200, implemented.text

    repeated = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "personalized-evidence-0002"},
    )
    assert repeated.status_code == 201, repeated.text
    current = client.get("/api/v1/sustainability/recommendations").json()["recommendations"]
    assert len({item["code"] for item in current}) == len(current)
    current_leak = next(item for item in current if item["code"] == "water_leak")
    assert current_leak["status"] == "implemented"
    history = client.get("/api/v1/sustainability/recommendations/history").json()["events"]
    assert len(history) == 1
    assert history[0]["update"]["status"] == "implemented"


def test_increasing_monthly_electricity_and_water_recommendations_require_comparable_trends(client):
    _register(client, "trend-recommendations@example.com")
    for month, electricity, water in (("2026-12-01", "200", "90"), ("2027-01-01", "240", "105")):
        response = client.post(
            "/api/v1/sustainability/checkins",
            json=_checkin_payload(month,
                electricity={"status": "provided", "quantity": electricity, "unit": "kWh"},
                water={"status": "provided", "quantity": water, "unit": "L"}),
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert response.status_code == 201, response.text
    assessment_response = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(habits={
            "uses_led_lighting": "unknown", "public_transport_available": "unknown",
            "known_water_leak": "unknown", "separates_waste": "unknown",
        }),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "monthly-trend-rec-0001"},
    )
    assert assessment_response.status_code == 201, assessment_response.text
    recs = {item["code"]: item for item in assessment_response.json()["recommendations"]}
    assert "electricity_increase" in recs
    assert "200 kWh in 2026-12 to 240 kWh in 2027-01" in recs["electricity_increase"]["explanation"]
    assert "water_increase" in recs
    assert "90 L in 2026-12 to 105 L in 2027-01" in recs["water_increase"]["explanation"]
    assert all(item["expected_benefit"] is None for item in recs.values())


def test_dashboard_empty_recommendation_state_exposes_assessment_path(client):
    _register(client)
    dashboard = client.get("/dashboard")
    assert 'data-overview-recommendations' in dashboard.text
    assert 'data-recommendation-progress' in dashboard.text
    assert '/static/js/sustainability-overview.js' in dashboard.text
    assert 'href="/recommendations">View all recommendations</a>' in dashboard.text
    assert client.get("/api/v1/sustainability/recommendations").json()["recommendations"] == []


def test_assessment_success_results_panel_links_to_dedicated_recommendations_page(client):
    _register(client)
    assessment_page = client.get("/assessment")
    assert assessment_page.status_code == 200
    assert 'data-assessment-results hidden' in assessment_page.text
    assert 'href="/recommendations">View recommendations</a>' in assessment_page.text


def test_saved_recommendations_are_persisted_and_idempotent_for_assessment_replay(client):
    _register(client)
    assessment = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-dashboard-01"},
    )
    assert assessment.status_code == 201
    recommendation_ids = {item["id"] for item in assessment.json()["recommendations"]}
    listing = client.get("/api/v1/sustainability/recommendations").json()["recommendations"]
    assert {item["id"] for item in listing} == recommendation_ids
    assert all(item["status"] == "not_started" for item in listing)
    replay = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-dashboard-01"},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == assessment.json()["id"]
    assert {item["id"] for item in client.get("/api/v1/sustainability/recommendations").json()["recommendations"]} == recommendation_ids


def test_recommendations_page_requires_authentication(client):
    response = client.get("/recommendations", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.parametrize("vehicle_type", ["two_wheeler", "car"])
def test_personal_assessment_accepts_only_supported_road_vehicles(client, vehicle_type):
    _register(client, f"assessment-road-{vehicle_type}@example.com")
    transportation = {
        "status": "provided", "quantity": "78", "unit": "vehicle_km",
        "activity_code": "transportation.personal_road_vehicle_distance",
        "vehicle_type": vehicle_type, "fuel_type": "petrol", "fuel_efficiency_km_per_litre": "50",
    }
    response = client.post(
        "/api/v1/sustainability/assessments",
        json=_assessment_payload(answers=_answers(transportation=transportation)),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": f"road-vehicle-{vehicle_type}-0001"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["answers"]["transportation"]["activity_code"] == "transportation.personal_road_vehicle_distance"
    assert response.json()["answers"]["transportation"]["vehicle_type"] == vehicle_type


@pytest.mark.parametrize("activity_code,quantity,unit,attributes", [
    ("transportation.road_fuel_consumed", "1.5", "L", {"fuel_type": "petrol"}),
    ("transportation.ev_charging_electricity", "20", "kWh", {"ev_charging_in_household_electricity": "no"}),
    ("transportation.public_intracity_bus_passenger_distance", "10", "passenger_km", {}),
    ("transportation.private_shared_bus_passenger_distance", "10", "passenger_km", {}),
    ("transportation.metro_mrts_passenger_distance", "10", "passenger_km", {}),
    ("transportation.indian_railways_passenger_distance", "10", "passenger_km", {}),
    ("transportation.domestic_aviation_passenger_distance", "10", "passenger_km", {}),
    ("transportation.international_aviation_passenger_distance", "10", "passenger_km", {}),
    ("transportation.taxi_ride_hailing_passenger_distance", "10", "passenger_km", {}),
    ("transportation.walking_distance", "10", "km", {}),
    ("transportation.cycling_distance", "10", "km", {}),
])
def test_personal_assessment_rejects_all_removed_transport_activities(client, activity_code, quantity, unit, attributes):
    _register(client, f"assessment-removed-{activity_code.rsplit('.', 1)[-1]}@example.com")
    transportation = {"status": "provided", "quantity": quantity, "unit": unit,
                      "activity_code": activity_code, **attributes}
    response = client.post(
        "/api/v1/sustainability/assessments",
        json=_assessment_payload(answers=_answers(transportation=transportation)),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": f"removed-assess-{activity_code.rsplit('.', 1)[-1]}"},
    )
    assert response.status_code == 422


def test_personal_assessment_csrf_and_transport_unit_validation(client):
    _register(client)
    payload = _assessment_payload()
    assert client.post("/api/v1/sustainability/assessments", json=payload).status_code == 403
    payload["answers"]["transportation"] = {
        "status": "provided", "quantity": "3", "unit": "L",
        "activity_code": "transportation.metro_mrts_passenger_distance",
    }
    response = client.post(
        "/api/v1/sustainability/assessments", json=payload,
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-case-0003"},
    )
    assert response.status_code == 422


def test_recommendation_status_updates_are_append_only_and_owner_scoped(client):
    _register(client)
    assessment = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-case-0004"},
    ).json()
    recommendation = assessment["recommendations"][0]
    response = client.post(
        f"/api/v1/sustainability/recommendations/{recommendation['id']}",
        json={"status": "in_progress", "implementation_start_date": "2025-06-01", "notes": "Started"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "recommendation-event-0001"},
    )
    assert response.status_code == 200
    current = next(item for item in client.get("/api/v1/sustainability/recommendations").json()["recommendations"] if item["id"] == recommendation["id"])
    assert current["status"] == "in_progress"
    second = client.post(
        f"/api/v1/sustainability/recommendations/{recommendation['id']}",
        json={"status": "implemented", "implementation_start_date": "2025-06-01", "completion_date": "2025-06-20", "notes": "Completed"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "recommendation-event-0003"},
    )
    assert second.status_code == 200
    # A fresh collection request, as on page reload, must return the last saved event.
    current = next(item for item in client.get("/api/v1/sustainability/recommendations").json()["recommendations"] if item["id"] == recommendation["id"])
    assert current["status"] == "implemented"
    events = client.get("/api/v1/sustainability/recommendations/history").json()["events"]
    assert len(events) == 2
    assert {event["update"]["status"] for event in events} == {"in_progress", "implemented"}
    for path in ("/profile", "/history"):
        page = client.get(path)
        assert page.status_code == 200
        assert recommendation["title"] in page.text
        assert f'data-recommendation-history-id="{recommendation["id"]}"' in page.text
        assert page.text.count(f'data-recommendation-history-id="{recommendation["id"]}"') == 1
        assert "Current status:</strong> Implemented" in page.text
        assert "Status: In Progress." in page.text
        assert "Status: Implemented." in page.text
        for event in events:
            assert event["created_at"] in page.text
    assert client.get("/api/v1/carbon/assessments").json() == []

    client.post("/logout", data={"csrf_token": _csrf(client)}, follow_redirects=False)
    login = client.post(
        "/api/v1/auth/login", json={"email": "assessment@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert login.status_code == 200
    current = next(item for item in client.get("/api/v1/sustainability/recommendations").json()["recommendations"] if item["id"] == recommendation["id"])
    assert current["status"] == "implemented"


def test_recommendation_status_update_requires_authentication(client):
    response = client.post(
        "/api/v1/sustainability/recommendations/00000000-0000-0000-0000-000000000001",
        json={"status": "in_progress"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "recommendation-event-unauth"},
    )
    assert response.status_code == 401


def test_recommendation_status_update_enforces_csrf_and_status_enum(client):
    _register(client)
    assessment = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-status-0001"},
    ).json()
    recommendation_id = assessment["recommendations"][0]["id"]
    url = f"/api/v1/sustainability/recommendations/{recommendation_id}"
    key = "recommendation-event-validation-01"
    assert client.post(url, json={"status": "in_progress"}, headers={"Idempotency-Key": key}).status_code == 403
    invalid = client.post(
        url, json={"status": "saved"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": key},
    )
    assert invalid.status_code == 422


def test_recommendation_status_save_failure_is_exposed_to_user(client):
    source = (Path(__file__).resolve().parents[2] / "app/static/js/sustainability-overview.js").read_text(encoding="utf-8")
    assert 'status.addEventListener("change", saveStatus)' in source
    assert 'feedback.setAttribute("role", "alert")' in source
    assert 'Status was not saved:' in source


def test_recommendation_reference_from_another_user_is_not_disclosed(client):
    _register(client, "owner-one@example.com")
    assessment = client.post(
        "/api/v1/sustainability/assessments", json=_assessment_payload(),
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "assessment-case-0005"},
    ).json()
    recommendation_id = assessment["recommendations"][0]["id"]
    client.post("/logout", data={"csrf_token": _csrf(client)}, follow_redirects=False)
    _register(client, "owner-two@example.com")
    page = client.get("/recommendations")
    assert page.status_code == 200
    assert client.get("/api/v1/sustainability/recommendations").json()["recommendations"] == []
    response = client.post(
        f"/api/v1/sustainability/recommendations/{recommendation_id}",
        json={"status": "in_progress"},
        headers={"X-CSRF-Token": _csrf(client), "Idempotency-Key": "recommendation-event-0002"},
    )
    assert response.status_code == 404


def test_monthly_checkins_are_immutable_and_compare_compatible_months(client):
    _register(client)
    first_payload = _checkin_payload("2026-01-01")
    first = client.post("/api/v1/sustainability/checkins", json=first_payload, headers={"X-CSRF-Token": _csrf(client)})
    replay = client.post("/api/v1/sustainability/checkins", json=first_payload, headers={"X-CSRF-Token": _csrf(client)})
    assert first.status_code == replay.status_code == 201
    assert first.json()["id"] == replay.json()["id"]
    conflicting = client.post(
        "/api/v1/sustainability/checkins",
        json=_checkin_payload("2026-01-01", water={"status": "provided", "quantity": "26", "unit": "L"}),
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert conflicting.status_code == 409
    second = client.post(
        "/api/v1/sustainability/checkins", json=_checkin_payload("2026-02-01"),
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert second.status_code == 201
    comparison = client.get("/api/v1/sustainability/checkins/comparison").json()
    assert comparison["status"] == "compared"
    assert comparison["comparisons"]["water"]["change"] == "0.0000"
    assert comparison["comparisons"]["electricity_emissions"]["status"] == "missing_data"
    assert comparison["comparisons"]["recommendation_implementation_rate"]["status"] == "not_applicable"
    assert len(client.get("/api/v1/sustainability/checkins").json()["checkins"]) == 2
    assert client.get("/api/v1/carbon/assessments").json() == []


def test_monthly_comparison_api_accepts_only_personal_road_vehicle_transport(client):
    _register(client)
    december = _checkin_payload("2026-12-01", **{
        "electricity": {"status": "provided", "quantity": "290", "unit": "kWh"},
        "transportation": {"status": "provided", "quantity": "59.9978", "unit": "vehicle_km",
                           "activity_code": "transportation.personal_road_vehicle_distance", "vehicle_type": "car"},
        "water": {"status": "provided", "quantity": "120", "unit": "L"},
        "waste": {"status": "provided", "quantity": "50", "unit": "kg"},
    })
    january = _checkin_payload("2027-01-01", **{
        "electricity": {"status": "provided", "quantity": "200", "unit": "kWh"},
        "transportation": {"status": "provided", "quantity": "70", "unit": "vehicle_km",
                           "activity_code": "transportation.personal_road_vehicle_distance", "vehicle_type": "car"},
        "water": {"status": "provided", "quantity": "90", "unit": "L"},
        "waste": {"status": "provided", "quantity": "30", "unit": "kg"},
    })
    for payload in (december, january):
        response = client.post(
            "/api/v1/sustainability/checkins", json=payload,
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert response.status_code == 201

    response = client.get("/api/v1/sustainability/checkins/comparison")
    assert response.status_code == 200
    body = response.json()
    assert [point["quantity"] for point in body["chart_series"]["electricity"]] == ["290", "200"]
    assert [point["quantity"] for point in body["chart_series"]["water"]] == ["120", "90"]
    assert [point["quantity"] for point in body["chart_series"]["waste"]] == ["50", "30"]
    assert [point["quantity"] for point in body["chart_series"]["transportation"]] == ["59.9978", "70"]
    assert body["comparisons"]["transportation"]["status"] == "compared"
    assert body["comparisons"]["transportation"]["change"] == "10.0022"

def test_monthly_history_reads_historical_months_and_legacy_marker_without_cross_account_leak(client):
    _register(client, "monthly-owner@example.com")
    created = {}
    for month, quantity in (("2026-03-01", "180"), ("2026-12-01", "290"), ("2027-01-01", "200")):
        response = client.post(
            "/api/v1/sustainability/checkins",
            json=_checkin_payload(month, electricity={"status": "provided", "quantity": quantity, "unit": "kWh"}),
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert response.status_code == 201, response.text
        created[month] = response.json()["id"]

    # Model a previously saved snapshot that predates the duplicated JSON
    # record_type query marker and nested payload wrapper.
    db = database_dependencies.SessionLocal()
    try:
        row = db.get(CarbonAssessment, UUID(created["2026-12-01"]))
        saved = copy.deepcopy(row.activity_data[0])
        payload = saved.pop("payload")
        saved.update(payload)
        row.activity_data = [saved]
        results = dict(row.domain_results)
        results.pop("capture_metadata", None)
        row.domain_results = results
        db.commit()
    finally:
        db.close()

    checkins = client.get("/api/v1/sustainability/checkins").json()["checkins"]
    by_month = {item["month_start"]: item for item in checkins}
    assert set(by_month) == {"2026-03-01", "2026-12-01", "2027-01-01"}
    assert by_month["2026-12-01"]["answers"]["electricity"]["quantity"] == "290"
    assert by_month["2027-01-01"]["answers"]["electricity"]["quantity"] == "200"
    assert by_month["2026-03-01"]["answers"]["electricity"]["quantity"] == "180"

    db = database_dependencies.SessionLocal()
    try:
        stored = db.get(CarbonAssessment, UUID(created["2026-12-01"]))
        assert "payload" not in stored.activity_data[0]
        assert "capture_metadata" not in stored.domain_results
    finally:
        db.close()

    client.post("/logout", data={"csrf_token": _csrf(client)}, follow_redirects=False)
    _register(client, "monthly-other-owner@example.com")
    assert client.get("/api/v1/sustainability/checkins").json()["checkins"] == []
