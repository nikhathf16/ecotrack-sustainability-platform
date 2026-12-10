from datetime import date
from uuid import uuid4
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models.user import User
from app.models.carbon import CarbonAssessment
from app.schemas.environmental_activities import (
    EnvironmentalActivityEntry,
    TransportationCapture,
    WaterCapture,
    WasteCapture,
)
from app.schemas.sustainability import AssessmentAnswers, CategoryAnswer
from app.services.environmental_activity_service import create_user_capture, serialize_capture
from app.services.sustainability_service import _calculation_summary, _waste_estimate, latest_saved_category_results


def _user(db_session):
    user = User(full_name="Capture Owner", email=f"capture-{uuid4()}@example.com", password_hash="test-hash")
    db_session.add(user)
    db_session.flush()
    return user


def _transport_payload(mileage="50", activity_date="2026-05-02", vehicle="two_wheeler", powertrain="petrol", quantity="78"):
    payload = {
        "activity_date": activity_date,
        "answer": {
            "activity_code": "transportation.personal_road_vehicle_distance",
            "answer_status": "provided",
            "quantity": {"value": quantity, "unit": "vehicle_km"},
            "measurement_quality": "direct_measurement",
            "attributes": {"vehicle_type": vehicle, "powertrain": powertrain},
        },
    }
    if mileage is not None:
        payload["mileage_km_per_litre"] = mileage
    return payload


def test_capture_mileage_validation_and_saved_transport_snapshot_are_exact(db_session):
    for mileage in (None, "0", "-1"):
        with pytest.raises(ValidationError):
            TransportationCapture.model_validate(_transport_payload(mileage))

    user = _user(db_session)
    payload = TransportationCapture.model_validate(_transport_payload())
    saved = create_user_capture(db_session, user, "transportation", "transport-capture-test-key", payload)
    result = serialize_capture(saved)
    assert EnvironmentalActivityEntry.model_validate(result).calculation_result == result["calculation_result"]
    assert result["calculation_status"] == "estimated"
    assert result["calculation_result"]["activities"][0]["estimated_fuel_litres"] == "1.560000"
    assert result["calculation_result"]["emissions"] == "4.595292"
    assert result["calculation_result"]["emissions_unit"] == "kgCO2e"
    assert result["calculation_result"]["activities"][0]["fuel_efficiency_status"] == "user_supplied"
    assert result["calculation_result"]["activities"][0]["emissions_components"] == {
        "ttw_kg_co2e": "3.481920", "wtt_kg_co2e": "1.113372", "wtw_kg_co2e": "4.595292",
        "fuel_quantity_litres": "1.56",
        "method": "estimated litres multiplied by source-published TTW/WTT/WTW factors; component sum verified against configured WTW factor",
    }

    repeated = create_user_capture(db_session, user, "transportation", "transport-capture-test-key", payload)
    assert serialize_capture(repeated)["id"] == result["id"]
    assert serialize_capture(repeated)["calculation_result"] == result["calculation_result"]


def test_transport_factor_publication_policy_does_not_backdate_the_estimate(db_session):
    user = _user(db_session)
    payload = TransportationCapture.model_validate(_transport_payload(activity_date="2025-04-30"))
    saved = create_user_capture(db_session, user, "transportation", "transport-prepublication-key", payload)
    result = serialize_capture(saved)
    assert result["calculation_status"] == "unavailable"
    assert result["calculation_reason"] == "no_fuel_factor_valid_for_selected_period"
    assert result["calculation_result"]["activities"][0]["estimated_fuel_litres"] == "1.560000"
    assert result["calculation_result"]["emissions"] is None


def test_unsupported_vehicle_keeps_activity_but_does_not_guess_emissions(db_session):
    user = _user(db_session)
    payload_data = _transport_payload(mileage=None)
    payload_data["answer"]["attributes"] = {"vehicle_type": "car", "powertrain": "diesel"}
    payload = TransportationCapture.model_validate(payload_data)
    result = serialize_capture(create_user_capture(db_session, user, "transportation", "transport-car-no-guess", payload))
    assert result["calculation_status"] == "unavailable"
    assert result["calculation_reason"] == "vehicle_fuel_or_type_not_supported_for_distance_estimate"
    assert result["calculation_result"]["emissions"] is None
    assert result["payload"]["answer"]["quantity"]["value"] == "78"

    payload_data = _transport_payload(mileage=None, activity_date="2026-05-03")
    payload_data["answer"]["attributes"] = {"vehicle_type": "two_wheeler", "powertrain": "diesel"}
    unsupported_fuel = TransportationCapture.model_validate(payload_data)
    second = serialize_capture(create_user_capture(db_session, user, "transportation", "transport-two-wheel-diesel", unsupported_fuel))
    assert second["calculation_status"] == "unavailable"
    assert second["calculation_reason"] == "vehicle_fuel_or_type_not_supported_for_distance_estimate"
    assert second["calculation_result"]["emissions"] is None


def test_petrol_car_capture_uses_user_mileage_and_saves_source_factor_components(db_session):
    user = _user(db_session)
    payload = TransportationCapture.model_validate(_transport_payload(
        mileage="15", vehicle="car", activity_date="2026-05-02", quantity="100",
    ))
    saved = create_user_capture(db_session, user, "transportation", "petrol-car-capture-calculation", payload)
    result = serialize_capture(saved)
    activity = result["calculation_result"]["activities"][0]
    assert result["calculation_status"] == "estimated"
    assert activity["estimated_fuel_litres"] == "6.666667"
    assert activity["fuel_efficiency_km_per_litre"] == "15"
    assert activity["fuel_efficiency_status"] == "user_supplied"
    assert result["calculation_result"]["emissions"] == "19.638000"
    assert activity["emissions_components"] == {
        "ttw_kg_co2e": "14.880000", "wtt_kg_co2e": "4.758000", "wtw_kg_co2e": "19.638000",
        "fuel_quantity_litres": "6.666666666666666666666666667",
        "method": "estimated litres multiplied by source-published TTW/WTT/WTW factors; component sum verified against configured WTW factor",
    }
    assert activity["factor"]["source_name"] == "Smart Freight Centre India, India Default GHG Emission Values V1.0"
    assert activity["factor"]["valid_from"] is None
    assert activity["factor"]["valid_to"] is None
    assert "not measured fuel use" in activity["assumption"]


def test_petrol_car_capture_requires_positive_reasonable_user_mileage(db_session):
    for mileage in (None, "0", "-1", "not-a-number", "100.001"):
        with pytest.raises(ValidationError):
            TransportationCapture.model_validate(_transport_payload(mileage=mileage, vehicle="car"))


def test_zero_petrol_car_distance_is_preserved_with_explicit_mileage(db_session):
    user = _user(db_session)
    payload = TransportationCapture.model_validate(_transport_payload(
        mileage="15", vehicle="car", activity_date="2026-05-02", quantity="0",
    ))
    row = create_user_capture(db_session, user, "transportation", "zero-petrol-car-distance", payload)
    result = serialize_capture(row)
    assert result["payload"]["answer"]["quantity"]["value"] == "0"
    assert result["calculation_status"] == "estimated"
    assert result["calculation_result"]["emissions"] == "0.000000"
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        TransportationCapture.model_validate(_transport_payload(
            mileage="15", vehicle="car", quantity="-1",
        ))


def test_removed_measured_petrol_fuel_activity_is_rejected_at_the_capture_contract():
    with pytest.raises(ValidationError, match="only personal road vehicle distance is supported"):
        TransportationCapture.model_validate({
            "activity_date": "2026-05-02",
            "answer": {
                "activity_code": "transportation.road_fuel_consumed", "answer_status": "provided",
                "quantity": {"value": "1.5", "unit": "L"}, "measurement_quality": "receipt_or_invoice",
                "attributes": {"vehicle_type": "car", "fuel_type": "petrol"},
            },
        })


def test_personal_assessment_schema_requires_reasonable_mileage_for_petrol_car():
    base = {
        "electricity": {"status": "unknown"},
        "transportation": {
            "status": "provided", "quantity": "100", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
            "vehicle_type": "car", "fuel_type": "petrol",
        },
        "water": {"status": "unknown"}, "waste": {"status": "unknown"},
    }
    with pytest.raises(ValidationError, match="user-supplied mileage is required"):
        AssessmentAnswers.model_validate(base)
    for mileage in ("0", "-1", "100.001", "not-a-number"):
        payload = {**base, "transportation": {**base["transportation"], "fuel_efficiency_km_per_litre": mileage}}
        with pytest.raises(ValidationError):
            AssessmentAnswers.model_validate(payload)
    valid = {**base, "transportation": {**base["transportation"], "fuel_efficiency_km_per_litre": "15"}}
    answers = AssessmentAnswers.model_validate(valid)
    assert answers.transportation.fuel_efficiency_km_per_litre == Decimal("15")


def test_legacy_saved_car_snapshot_without_mileage_is_returned_without_recalculation(db_session):
    import copy

    user = _user(db_session)
    saved_snapshot = {
        "transport": {
            "status": "unavailable", "reason": "vehicle_fuel_or_type_not_supported_for_distance_estimate",
            "emissions": None, "emissions_unit": None,
            "activities": [{
                "activity_key": "transportation.personal_road_vehicle_distance", "amount": "100",
                "unit": "vehicle_km", "status": "unavailable",
                "reason": "vehicle_fuel_or_type_not_supported_for_distance_estimate", "emissions": None, "factor": None,
            }],
        },
        "capture_metadata": {"record_type": "personal_carbon_assessment"},
    }
    original = copy.deepcopy(saved_snapshot)
    row = CarbonAssessment(
        user_id=user.id, period_start=date(2026, 5, 1), period_end=date(2026, 5, 31),
        activity_data=[{
            "record_type": "personal_carbon_assessment",
            "answers": {"transportation": {"status": "provided", "quantity": "100", "unit": "vehicle_km",
                "vehicle_type": "car", "fuel_type": "petrol"}},
        }],
        domain_results=saved_snapshot, coverage_status="unavailable",
    )
    db_session.add(row)
    db_session.flush()

    latest = latest_saved_category_results(db_session, user)["transportation"]
    assert latest["status"] == "unavailable"
    assert latest["activity"].get("estimated_fuel_litres") is None
    assert latest["reason"] == "vehicle_fuel_or_type_not_supported_for_distance_estimate"
    assert row.domain_results == original


def test_water_proxy_snapshot_preserves_energy_and_unavailable_factor_reason(db_session):
    from app.services import sustainability_service

    user = _user(db_session)
    payload = WaterCapture.model_validate({
        "period_start": "2026-05-01", "period_end": "2026-05-01", "period_type": "daily",
        "category": "bathing", "quantity": "42.5000", "unit": "L",
        "measurement_quality": "meter_reading", "water_system": "bengaluru_centralized_2016_17",
    })
    saved = create_user_capture(db_session, user, "water", "water-proxy-snapshot-key", payload)
    result = serialize_capture(saved)
    assert result["calculation_status"] == "unavailable"
    assert result["calculation_result"]["activities"][0]["water_energy_proxy_kwh"] == "0.083725"
    proxy_source = result["calculation_result"]["activities"][0]["factor"]
    assert proxy_source["water_source_version"] == "2016-17-case-study"
    assert proxy_source["water_source_url"] == "https://opus.lib.uts.edu.au/handle/10453/142340"
    assert proxy_source["water_source_author"] == "Reba Paul"
    assert proxy_source["water_source_publisher"] == "University of Technology Sydney, Institute for Sustainable Futures"
    assert proxy_source["water_source_publication_year"] == 2020
    assert result["calculation_reason"]

    unselected = WaterCapture.model_validate({
        "period_start": "2026-05-02", "period_end": "2026-05-02", "period_type": "daily",
        "category": "cooking", "quantity": "42.5000", "unit": "L", "measurement_quality": "meter_reading",
    })
    second = create_user_capture(db_session, user, "water", "water-unselected-snapshot-key", unselected)
    assert serialize_capture(second)["calculation_reason"] == "water_system_boundary_not_selected_or_not_supported"


def test_waste_supported_compost_and_unsupported_recycling_save_truthful_snapshots(db_session):
    user = _user(db_session)
    compost = WasteCapture.model_validate({
        "activity_date": "2026-05-03", "category": "organic_wet", "quantity": "2.5", "unit": "kg",
        "treatment": "composted", "measurement_quality": "direct_measurement",
    })
    calculated = serialize_capture(create_user_capture(db_session, user, "waste", "waste-compost-snapshot-key", compost))
    assert calculated["calculation_status"] == "estimated"
    assert calculated["calculation_result"]["emissions_unit"] == "kgCO2e"
    compost_result = calculated["calculation_result"]
    compost_factor = compost_result["activities"][0]["factor"]
    assert compost_result["emissions"] == "0.413200"
    assert compost_factor["ch4_kg_per_kg_wet_waste"] == "0.004"
    assert compost_factor["n2o_kg_per_kg_wet_waste"] == "0.00024"
    assert compost_factor["gwp100_ch4_non_fossil_ar6_errata_2025"] == "25.3"
    assert compost_factor["gwp100_n2o_ar6_errata_2025"] == "267"
    assert compost_factor["valid_from"] is None

    recycled = WasteCapture.model_validate({
        "activity_date": "2026-05-04", "category": "dry_recyclable", "quantity": "54", "unit": "kg",
        "treatment": "recycled", "measurement_quality": "direct_measurement",
    })
    unavailable = serialize_capture(create_user_capture(db_session, user, "waste", "waste-recycled-snapshot-key", recycled))
    assert unavailable["calculation_status"] == "unavailable"
    assert unavailable["calculation_reason"] == "no_supported_waste_category_treatment_method"
    assert unavailable["calculation_result"]["emissions"] is None


def test_compost_estimate_uses_only_measured_organic_mass_and_marks_incomplete_scope():
    answer = CategoryAnswer.model_validate({
        "status": "provided", "quantity": "10", "unit": "kg",
        "waste_category": "organic_wet", "waste_treatment": "composted",
        "waste_material_breakdown": {
            "organic_wet_kg": "4", "paper_kg": "2", "other_unclassified_kg": "1",
        },
    })
    waste = _waste_estimate(date(2026, 5, 1), date(2026, 5, 31), answer)
    activity = waste["activities"][0]

    assert waste["status"] == "estimated"
    assert waste["coverage_status"] == "partial"
    assert waste["emissions"] == "0.661120"
    assert activity["calculated_quantity_kg"] == "4"
    assert activity["unquantified_quantity_kg"] == "6"
    assert activity["unallocated_material_kg"] == "3"
    factor = activity["factor"]
    assert "60% moisture" not in factor["assumption"]
    assert "not India- or household-specific" in factor["assumption"]

    grid = {
        "source_name": "Central Electricity Authority test factor", "source_version": "v1",
        "source_url": "https://example.invalid/cea", "version": "v1", "value": "0.5",
        "activity_unit": "kWh", "emissions_unit": "kgCO2", "geography": "India",
        "valid_from": "2026-01-01", "valid_to": "2026-12-31", "methodology": "test",
    }
    period = {"period_start": "2026-05-01", "period_end": "2026-05-31"}
    summary = _calculation_summary({
        "home_energy": {"status": "calculated", "activities": [{"status": "calculated", "emissions_kg_co2": "1", "factor": grid}]},
        "transport": {"status": "estimated", "metric": "co2e", "emissions": "2", "emissions_unit": "kgCO2e",
                       "accounting_boundary": "road_fuel_well_to_wheel", **period, "activities": [{"factor": {}}]},
        "water": {"status": "estimated", "metric": "co2e", "emissions": "3", "emissions_unit": "kgCO2e",
                  "accounting_boundary": "water_system_verified_supply_and_wastewater", **period, "activities": [{"factor": {}}]},
        "waste": waste,
    }, date(2026, 5, 1), date(2026, 5, 31))["complete_four_category_total"]
    assert summary["status"] == "unavailable"
    assert summary["value"] is None
    assert summary["eligible_categories"] == ["electricity", "transportation", "water"]
    assert {item["category"]: item["reason"] for item in summary["excluded_categories"]}["waste"] == "category_scope_partially_quantified"
    assert summary["reason"] == "one_or_more_categories_partially_quantified"


def test_compost_estimate_is_unavailable_when_breakdown_has_no_measured_organic_mass():
    answer = CategoryAnswer.model_validate({
        "status": "provided", "quantity": "5", "unit": "kg",
        "waste_category": "organic_wet", "waste_treatment": "composted",
        "waste_material_breakdown": {"paper_kg": "1"},
    })
    waste = _waste_estimate(date(2026, 5, 1), date(2026, 5, 31), answer)

    assert waste["status"] == "unavailable"
    assert waste["emissions"] is None
    assert waste["reason"] == "no_measured_organic_wet_mass_available_for_composting_method"
    assert waste["activities"][0]["unquantified_quantity_kg"] == "5"


def test_partial_compost_material_breakdown_is_saved_without_counting_unclassified_mass(db_session):
    user = _user(db_session)
    payload = WasteCapture.model_validate({
        "activity_date": "2026-05-03", "category": "organic_wet", "quantity": "10", "unit": "kg",
        "treatment": "composted", "measurement_quality": "direct_measurement",
        "waste_material_breakdown": {
            "organic_wet_kg": "4", "paper_kg": "2", "other_unclassified_kg": "1",
        },
    })
    saved = create_user_capture(db_session, user, "waste", "partial-compost-material-breakdown", payload)
    result = serialize_capture(saved)

    assert result["calculation_status"] == "estimated"
    activity = result["calculation_result"]["activities"][0]
    assert result["calculation_result"]["emissions"] == "0.661120"
    assert result["calculation_result"]["coverage_status"] == "partial"
    assert activity["calculated_quantity_kg"] == "4"
    assert activity["unquantified_quantity_kg"] == "6"
    assert activity["measured_material_kg"]["other_unclassified_kg"] == "1"
    assert activity["unallocated_material_kg"] == "3"


def test_profile_category_selection_prefers_latest_saved_capture_without_recalculating(db_session):
    user = _user(db_session)
    baseline = CarbonAssessment(
        user_id=user.id,
        period_start=date(2025, 11, 1),
        period_end=date(2025, 11, 30),
        activity_data=[{
            "record_type": "personal_carbon_assessment",
            "answers": {
                "electricity": {"status": "provided", "quantity": "250", "unit": "kWh"},
                "transportation": {"status": "provided", "quantity": "78", "unit": "vehicle_km"},
                "water": {"status": "provided", "quantity": "154", "unit": "L"},
                "waste": {"status": "provided", "quantity": "54", "unit": "kg"},
            },
        }],
        domain_results={
            "home_energy": {"status": "calculated", "emissions_kg_co2": "100", "activities": [{"amount": "250", "unit": "kWh", "status": "calculated", "factor": {"source_name": "CEA test source"}}]},
            "transport": {"status": "unavailable", "reason": "old_transport_reason", "activities": [{"amount": "78", "unit": "vehicle_km", "status": "unavailable", "reason": "old_transport_reason"}]},
            "water": {"status": "unavailable", "reason": "old_water_reason", "activities": [{"amount": "154", "unit": "L", "status": "unavailable", "reason": "old_water_reason"}]},
            "waste": {"status": "unavailable", "reason": "no_supported_waste_category_treatment_method", "activities": [{"amount": "54", "unit": "kg", "status": "unavailable", "reason": "no_supported_waste_category_treatment_method"}]},
        },
        coverage_status="partial",
        created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    db_session.add(baseline)
    db_session.commit()

    transport = TransportationCapture.model_validate(_transport_payload())
    transport_row = create_user_capture(db_session, user, "transportation", "profile-latest-transport-capture", transport)
    transport_row.created_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
    db_session.commit()

    # A later check-in is not a category calculation and must not replace the
    # last saved category snapshot shown in Profile.
    db_session.add(CarbonAssessment(
        user_id=user.id,
        period_start=date(2027, 1, 1),
        period_end=date(2027, 1, 31),
        activity_data=[{"record_type": "sustainability_monthly_checkin", "answers": {"transportation": {"quantity": "999", "unit": "vehicle_km"}}}],
        domain_results={},
        coverage_status="partial",
        created_at=datetime(2027, 2, 1, tzinfo=timezone.utc),
    ))
    db_session.commit()

    latest = latest_saved_category_results(db_session, user)
    assert set(latest) == {"electricity", "transportation", "water", "waste"}
    assert latest["electricity"]["quantity"] == "250"
    assert latest["electricity"]["emissions"] == "100"
    assert latest["transportation"]["period_start"] == "2026-05-02"
    assert latest["transportation"]["quantity"] == "78"
    assert latest["transportation"]["emissions"] == "4.595292"
    assert latest["water"]["period_start"] == "2025-11-01"
    assert latest["waste"]["reason"] == "no_supported_waste_category_treatment_method"
