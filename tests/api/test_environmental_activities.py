from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.database import dependencies as database_dependencies
from app.environmental_contract.contract import TRANSPORTATION_ACTIVITY_CATALOG, TransportationActivityCode
from app.models.carbon import CarbonAssessment
from app.models.user import User
from app.schemas.environmental_activities import WaterCapture, WasteCapture
from app.services.environmental_activity_service import serialize_capture
from app.services.chat_service import _assessment_context


PASSWORD = "Sustainable1!"


def _csrf(client):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["data"]["csrf_token"]


def _register(client, email):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Test User", "email": email, "password": PASSWORD},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 201


def _headers(client, key="synthetic-key-0001"):
    return {"X-CSRF-Token": _csrf(client), "Idempotency-Key": key}


def _water_payload(**overrides):
    payload = {
        "period_start": "2026-05-01",
        "period_end": "2026-05-01",
        "period_type": "daily",
        "category": "bathing",
        "quantity": "42.5000",
        "unit": "L",
        "measurement_quality": "meter_reading",
    }
    return payload | overrides


def _waste_payload(**overrides):
    payload = {
        "activity_date": "2026-05-03",
        "category": "plastic",
        "quantity": "1.25",
        "unit": "kg",
        "treatment": "recycled",
        "measurement_quality": "direct_measurement",
    }
    return payload | overrides


def _transport_payload(**overrides):
    payload = {
        "activity_date": "2026-05-02",
        "answer": {
            "activity_code": "transportation.personal_road_vehicle_distance",
            "answer_status": "provided",
            "quantity": {"value": "12.5", "unit": "vehicle_km"},
            "measurement_quality": "direct_measurement",
            "attributes": {"vehicle_type": "car", "powertrain": "petrol"},
        },
    }
    return payload | overrides


@pytest.mark.parametrize("activity_code", [
    "transportation.road_fuel_consumed",
    "transportation.ev_charging_electricity",
    "transportation.public_intracity_bus_passenger_distance",
    "transportation.private_shared_bus_passenger_distance",
    "transportation.metro_mrts_passenger_distance",
    "transportation.indian_railways_passenger_distance",
    "transportation.domestic_aviation_passenger_distance",
    "transportation.international_aviation_passenger_distance",
    "transportation.taxi_ride_hailing_passenger_distance",
    "transportation.walking_distance",
    "transportation.cycling_distance",
])
def test_removed_transport_activity_codes_are_rejected(client, activity_code):
    _register(client, f"removed-{activity_code.rsplit('.', 1)[-1]}@example.com")
    definition = TRANSPORTATION_ACTIVITY_CATALOG[TransportationActivityCode(activity_code)]
    attribute_values = {
        "vehicle_type": "car", "fuel_type": "petrol",
        "service": definition.allowed_services[0] if definition.allowed_services else None,
        "charging_included_in_household_electricity": "unknown",
    }
    attributes = {key: value for key, value in attribute_values.items()
                  if key in definition.allowed_attribute_fields and value is not None}
    payload = _transport_payload(answer={
        "activity_code": activity_code,
        "answer_status": "provided",
        "quantity": {"value": "12", "unit": definition.allowed_units[0]},
        "measurement_quality": definition.measurement_quality_options[0].value,
        "attributes": attributes,
    }, mileage_km_per_litre="15")
    response = client.post("/api/v1/environmental-activities/transportation", json=payload,
                           headers=_headers(client, f"removed-{activity_code.rsplit('.', 1)[-1]}"))
    assert response.status_code == 422
    assert "detail" in response.json()


@pytest.mark.parametrize("vehicle_type", ["bus", "other_supported_vehicle", "unknown", "motorcycle", "van"])
def test_unsupported_road_vehicle_types_are_rejected(client, vehicle_type):
    _register(client, f"vehicle-{vehicle_type}@example.com")
    payload = _transport_payload(answer={
        "activity_code": "transportation.personal_road_vehicle_distance",
        "answer_status": "provided",
        "quantity": {"value": "12", "unit": "vehicle_km"},
        "measurement_quality": "direct_measurement",
        "attributes": {"vehicle_type": vehicle_type, "powertrain": "petrol"},
    }, mileage_km_per_litre="15")
    response = client.post("/api/v1/environmental-activities/transportation", json=payload,
                           headers=_headers(client, f"vehicle-{vehicle_type}"))
    assert response.status_code == 422


def test_transport_capture_uses_catalog_v2_and_is_idempotent(client):
    _register(client, "transport@example.com")
    catalog = client.get("/api/v1/environmental-activities/catalog")
    assert catalog.status_code == 200
    assert "no-store" in catalog.headers.get("cache-control", "")
    catalog_body = catalog.json()
    assert set(catalog_body) == {"transportation", "attribute_options", "measurement_quality"}
    assert set(catalog_body["attribute_options"]) == {
        "vehicle_type", "fuel_type", "powertrain", "hybrid_classification", "service",
        "charging_included_in_household_electricity",
    }
    assert all({
        "code", "display_name", "allowed_units", "allowed_attribute_fields",
        "required_attribute_fields", "allowed_services", "measurement_quality_options",
    } <= set(item) for item in catalog_body["transportation"])
    definitions = {item["code"]: item for item in catalog.json()["transportation"]}
    assert set(definitions) == {"transportation.personal_road_vehicle_distance"}
    assert catalog_body["attribute_options"]["vehicle_type"] == ["two_wheeler", "car"]
    assert definitions["transportation.personal_road_vehicle_distance"]["allowed_units"] == ["vehicle_km"]
    assert definitions["transportation.personal_road_vehicle_distance"]["allowed_attribute_fields"] == [
        "vehicle_type", "powertrain", "hybrid_classification",
    ]
    assert "direct_measurement" in definitions["transportation.personal_road_vehicle_distance"]["measurement_quality_options"]

    first = client.post(
        "/api/v1/environmental-activities/transportation",
        json=_transport_payload(mileage_km_per_litre="15"),
        headers=_headers(client),
    )
    repeated = client.post(
        "/api/v1/environmental-activities/transportation",
        json=_transport_payload(mileage_km_per_litre="15"),
        headers=_headers(client),
    )
    conflicting_retry = client.post(
        "/api/v1/environmental-activities/transportation",
        json=_transport_payload(mileage_km_per_litre="15", answer={
            "activity_code": "transportation.personal_road_vehicle_distance",
            "answer_status": "provided",
            "quantity": {"value": "99", "unit": "vehicle_km"},
            "measurement_quality": "direct_measurement",
            "attributes": {"vehicle_type": "car", "powertrain": "petrol"},
        }),
        headers=_headers(client),
    )
    assert first.status_code == repeated.status_code == 201
    assert conflicting_retry.status_code == 409
    assert first.json()["id"] == repeated.json()["id"]
    assert first.json()["payload"]["answer"]["quantity"] == {"value": "12.5", "unit": "vehicle_km"}
    assert first.json()["calculation_status"] == "estimated"
    assert first.json()["calculation_result"]["emissions"] == "2.454750"
    transport_summary = client.get("/api/v1/environmental-activities/summary").json()["transportation"]
    assert transport_summary["entry_count"] == 1
    assert transport_summary["monthly"]["2026-05"][0]["quantity"] == "12.5"


@pytest.mark.parametrize("mileage", [None, "0", "-2"])
def test_petrol_two_wheeler_distance_requires_positive_user_mileage(client, mileage):
    _register(client, f"mileage-invalid-{mileage}@example.com")
    payload = _transport_payload(
        answer={**_transport_payload()["answer"], "quantity": {"value": "78", "unit": "vehicle_km"},
               "attributes": {"vehicle_type": "two_wheeler", "powertrain": "petrol"}},
    )
    if mileage is not None:
        payload["mileage_km_per_litre"] = mileage
    response = client.post("/api/v1/environmental-activities/transportation", json=payload,
                           headers=_headers(client, f"mileage-invalid-{mileage}"))
    assert response.status_code == 422
    assert "mileage_km_per_litre" in str(response.json()["detail"])


def test_petrol_two_wheeler_capture_saves_estimated_fuel_emissions_and_provenance(client):
    _register(client, "mileage-estimate@example.com")
    payload = _transport_payload(
        activity_date="2026-05-02",
        answer={**_transport_payload()["answer"], "quantity": {"value": "78", "unit": "vehicle_km"},
               "attributes": {"vehicle_type": "two_wheeler", "powertrain": "petrol"}},
        mileage_km_per_litre="50",
    )
    saved = client.post("/api/v1/environmental-activities/transportation", json=payload,
                        headers=_headers(client, "mileage-estimate-valid"))
    assert saved.status_code == 201, saved.text
    body = saved.json()
    assert body["calculation_status"] == "estimated"
    result = body["calculation_result"]
    assert result["emissions"] == "4.595292"
    assert result["emissions_unit"] == "kgCO2e"
    assert result["activities"][0]["estimated_fuel_litres"] == "1.560000"
    assert result["activities"][0]["fuel_efficiency_km_per_litre"] == "50"
    assert "not measured fuel use" in result["activities"][0]["assumption"]
    assert result["activities"][0]["factor"]["source_version"] == "V1.0-May-2025; GLEC Framework v3.1"
    entry = client.get("/api/v1/environmental-activities/entries?module=transportation").json()["entries"][0]
    assert entry["calculation_result"] == result
    retry = client.post("/api/v1/environmental-activities/transportation", json=payload,
                        headers=_headers(client, "mileage-estimate-valid"))
    assert retry.status_code == 201
    assert retry.json()["id"] == body["id"]
    assert retry.json()["calculation_result"] == result

    prepublication = client.post(
        "/api/v1/environmental-activities/transportation",
        json=payload | {"activity_date": "2025-04-30"},
        headers=_headers(client, "mileage-factor-before-publication"),
    )
    assert prepublication.status_code == 201
    old_period_result = prepublication.json()["calculation_result"]
    assert prepublication.json()["calculation_status"] == "unavailable"
    assert old_period_result["reason"] == "no_fuel_factor_valid_for_selected_period"
    assert old_period_result["activities"][0]["estimated_fuel_litres"] == "1.560000"


def test_water_proxy_and_waste_calculations_are_saved_with_unavailable_reasons(client, monkeypatch):
    _register(client, "capture-category-calculations@example.com")
    from app.services import sustainability_service

    monkeypatch.setattr(sustainability_service, "calculate_electricity_decimal", lambda *_args: {
        "status": "calculated", "emissions_kg_co2": Decimal("0.123456"),
        "factor": {"source_name": "Synthetic test grid factor", "source_version": "test-only"},
    })
    water = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(water_system="bengaluru_centralized_2016_17", quantity="42.5000"),
        headers=_headers(client, "water-proxy-calculation"),
    )
    assert water.status_code == 201, water.text
    water_result = water.json()["calculation_result"]
    assert water.json()["calculation_status"] == "estimated"
    assert water_result["emissions"] == "0.123456"
    assert water_result["activities"][0]["water_energy_proxy_kwh"] == "0.083725"
    assert water_result["activities"][0]["factor"]["grid_factor"]["source_name"] == "Synthetic test grid factor"

    monkeypatch.setattr(sustainability_service, "calculate_electricity_decimal", lambda *_args: {
        "status": "unavailable", "reason": "no_electricity_factor_valid_for_selected_period",
    })
    unavailable_water = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(period_start="2026-05-02", period_end="2026-05-02", category="cooking",
                            water_system="bengaluru_centralized_2016_17", quantity="42.5000"),
        headers=_headers(client, "water-proxy-factor-unavailable"),
    )
    assert unavailable_water.status_code == 201
    assert unavailable_water.json()["calculation_status"] == "unavailable"
    assert unavailable_water.json()["calculation_reason"] == "no_electricity_factor_valid_for_selected_period"
    assert unavailable_water.json()["calculation_result"]["activities"][0]["water_energy_proxy_kwh"] == "0.083725"

    compost = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="organic_wet", treatment="composted", quantity="2.5"),
        headers=_headers(client, "waste-compost-supported"),
    )
    assert compost.status_code == 201, compost.text
    assert compost.json()["calculation_status"] == "estimated"
    assert compost.json()["calculation_result"]["emissions_unit"] == "kgCO2e"
    assert compost.json()["calculation_result"]["activities"][0]["factor"]["source_name"].startswith("2006 IPCC Guidelines")

    recycled = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="dry_recyclable", treatment="recycled", quantity="54",
                            waste_material_breakdown={"paper_kg": "1.2", "other_unclassified_kg": "0.5"}),
        headers=_headers(client, "waste-recycling-unsupported"),
    )
    assert recycled.status_code == 201, recycled.text
    assert recycled.json()["calculation_status"] == "unavailable"
    assert recycled.json()["calculation_reason"] == "no_supported_waste_category_treatment_method"
    assert recycled.json()["calculation_result"]["emissions"] is None
    waste_activity = recycled.json()["calculation_result"]["activities"][0]
    assert waste_activity["measured_material_kg"] == {"paper_kg": "1.2", "other_unclassified_kg": "0.5"}
    assert waste_activity["unallocated_material_kg"] == "52.3"
    assert "no factor is applied" in waste_activity["material_breakdown_note"].lower()


def test_water_kilolitre_capture_preserves_input_and_summarizes_in_litres(client):
    _register(client, "water-kilolitre@example.com")
    response = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(
            period_start="2026-06-01", period_end="2026-06-01", quantity="1.2500", unit="kL",
            category="ALL", water_system="bengaluru_centralized_2016_17",
        ),
        headers=_headers(client, "water-kilolitre-capture"),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["payload"]["quantity"] == "1.2500"
    assert body["payload"]["unit"] == "kL"
    assert body["calculation_result"]["activities"][0]["normalized_quantity_litres"] == "1250.0000"
    assert body["calculation_result"]["activities"][0]["water_energy_proxy_kwh"] == "2.462500"
    summary = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert summary["total_litres"] == "1250.0000"
    assert summary["whole_use_litres_by_period"]["2026-06-01..2026-06-01"] == "1250.0000"


def test_transport_page_initializes_catalog_dependent_measurement_controls(client):
    _register(client, "transport-controls@example.com")
    page = client.get("/transportation")
    assert page.status_code == 200
    assert 'data-transport-code name="activity_code" required' in page.text
    assert 'data-transport-quantity name="quantity" type="number" min="0" step="0.0001" required disabled' in page.text
    assert 'data-transport-unit name="unit" required disabled' in page.text
    assert 'data-transport-quality name="measurement_quality" required disabled' in page.text
    assert 'data-transport-mileage name="mileage_km_per_litre" type="number" min="0.001"' in page.text
    assert "no default is substituted" in page.text
    assert "Select an activity to load its supported unit" in page.text
    assert 'data-transport-catalog-retry hidden' in page.text
    assert 'data-transport-catalog-error role="alert" hidden' in page.text
    assert page.text.index("/static/js/transportation-form-controls.js") < page.text.index("/static/js/environmental-activities.js")
    assert "transportation-form-controls.js?v=phase-2-12-transport-options" in page.text
    assert "environmental-activities.js?v=phase-2-12-transport-options" in page.text


def test_water_page_requires_explicit_historical_proxy_selection(client):
    _register(client, "water-proxy-page@example.com")
    page = client.get("/water")
    assert page.status_code == 200
    assert 'name="water_system"' in page.text
    assert 'value="unknown">Not selected' in page.text
    assert "historical 2016/17 benchmark, not current supplier performance" in page.text


def test_transport_zero_measurement_is_preserved_and_negative_is_rejected(client):
    _register(client, "transport-zero@example.com")
    zero = _transport_payload(answer={
        **_transport_payload()["answer"],
        "quantity": {"value": "0", "unit": "vehicle_km"},
    }, mileage_km_per_litre="15")
    saved = client.post(
        "/api/v1/environmental-activities/transportation", json=zero,
        headers=_headers(client),
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["calculation_result"]["emissions"] == "0.000000"
    summary = client.get("/api/v1/environmental-activities/summary").json()["transportation"]
    assert summary["by_activity"][0]["quantity"] == "0"

    negative = _transport_payload(answer={
        **_transport_payload()["answer"],
        "quantity": {"value": "-1", "unit": "vehicle_km"},
    }, mileage_km_per_litre="15")
    rejected = client.post(
        "/api/v1/environmental-activities/transportation", json=negative,
        headers=_headers(client, "transport-negative-value"),
    )
    assert rejected.status_code == 422
    assert "greater than or equal to 0" in str(rejected.json()["detail"])


@pytest.mark.parametrize("powertrain", ["petrol", "diesel", "battery_electric"])
def test_road_vehicle_non_hybrid_records_save_without_hybrid_classification(client, powertrain):
    _register(client, f"transport-{powertrain}@example.com")
    payload = _transport_payload(answer={
        "activity_code": "transportation.personal_road_vehicle_distance",
        "answer_status": "provided",
        "quantity": {"value": "60", "unit": "vehicle_km"},
        "measurement_quality": "receipt_or_invoice",
        "attributes": {"vehicle_type": "two_wheeler", "powertrain": powertrain},
    })
    if powertrain == "petrol":
        payload["mileage_km_per_litre"] = "50"
    saved = client.post(
        "/api/v1/environmental-activities/transportation", json=payload,
        headers=_headers(client, f"nonhybrid-{powertrain}"),
    )
    assert saved.status_code == 201
    assert saved.json()["payload"]["answer"]["attributes"].get("hybrid_classification") is None
    summary = client.get("/api/v1/environmental-activities/summary").json()["transportation"]
    assert summary["entry_count"] == 1
    assert summary["by_activity"][0]["quantity"] == "60"


def test_hybrid_road_vehicle_accepts_classification_and_petrol_rejects_it(client):
    _register(client, "transport-hybrid@example.com")
    hybrid = _transport_payload(answer={
        "activity_code": "transportation.personal_road_vehicle_distance",
        "answer_status": "provided",
        "quantity": {"value": "60", "unit": "vehicle_km"},
        "measurement_quality": "receipt_or_invoice",
        "attributes": {
            "vehicle_type": "two_wheeler", "powertrain": "hybrid",
            "hybrid_classification": "non_plug_in_hybrid",
        },
    })
    accepted = client.post(
        "/api/v1/environmental-activities/transportation", json=hybrid,
        headers=_headers(client, "hybrid-classification-valid"),
    )
    assert accepted.status_code == 201
    assert accepted.json()["payload"]["answer"]["attributes"]["hybrid_classification"] == "non_plug_in_hybrid"

    invalid = _transport_payload(answer={
        **hybrid["answer"],
        "attributes": {"vehicle_type": "two_wheeler", "powertrain": "petrol",
                       "hybrid_classification": "unknown"},
    })
    rejected = client.post(
        "/api/v1/environmental-activities/transportation", json=invalid,
        headers=_headers(client, "hybrid-classification-invalid"),
    )
    assert rejected.status_code == 422
    assert "hybrid classification is only valid for hybrid powertrains" in str(rejected.json()["detail"])


def test_water_all_is_persisted_as_whole_use_scope_and_conflicts_with_categories(client):
    _register(client, "water-all@example.com")
    first = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(category="bathing", quantity="42.5000"),
        headers=_headers(client),
    )
    second = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(category="cooking", quantity="75.2500"),
        headers=_headers(client, "water-all-category-two"),
    )
    assert first.status_code == second.status_code == 201
    whole_use = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(category="ALL"),
        headers=_headers(client, "water-all-not-category"),
    )
    assert whole_use.status_code == 201
    assert whole_use.json()["payload"]["category"] == "ALL"
    assert whole_use.json()["measurement_scope"] == "whole_use_total"
    entries = client.get("/api/v1/environmental-activities/entries?module=water").json()["entries"]
    assert {entry["payload"]["category"] for entry in entries} == {"ALL", "bathing", "cooking"}
    assert next(entry for entry in entries if entry["payload"]["category"] == "ALL")["measurement_scope"] == "whole_use_total"
    summary = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert summary["aggregation_status"] == "conflict"
    assert summary["aggregation_reason"] == "whole_use_and_category_overlap"
    assert summary["total_litres"] is None
    page = client.get("/water")
    assert page.status_code == 200
    capture_options = page.text.split('id="water-category"', 1)[1].split("</select>", 1)[0]
    summary_options = page.text.split('id="water-filter-category"', 1)[1].split("</select>", 1)[0]
    assert 'value="ALL"' in capture_options
    assert "whole-use total" in capture_options
    assert 'value="bathing"' in capture_options and 'value="cooking"' in capture_options
    assert 'value="ALL"' in summary_options
    assert "ALL categories" in summary_options
    history = client.get("/history").text
    assert "Whole-use total (ALL): 42.5000 L" in history
    assert "Water category: bathing · 42.5000 L" in history
    assert "Water category: cooking · 75.2500 L" in history
    _register(client, "water-all-other@example.com")
    assert client.get("/api/v1/environmental-activities/entries?module=water").json() == {"entries": []}


def test_water_all_standalone_preserves_quantity_without_counting_as_category(client):
    _register(client, "water-whole-owner@example.com")
    saved = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(category="ALL", quantity="117.7500"),
        headers=_headers(client),
    )
    assert saved.status_code == 201
    assert saved.json()["payload"]["quantity"] == "117.7500"
    summary = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert summary["aggregation_status"] == "available"
    assert summary["total_litres"] == "117.7500"
    assert summary["by_category"] == {}
    assert summary["whole_use_litres_by_period"] == {"2026-05-01..2026-05-01": "117.7500"}


def test_transport_rejects_fuel_unit_mismatch(client):
    _register(client, "fuel@example.com")
    payload = _transport_payload(answer={
        "activity_code": "transportation.road_fuel_consumed",
        "answer_status": "provided",
        "quantity": {"value": "2", "unit": "kg"},
        "measurement_quality": "direct_measurement",
        "attributes": {"fuel_type": "petrol"},
    })
    response = client.post(
        "/api/v1/environmental-activities/transportation", json=payload, headers=_headers(client)
    )
    assert response.status_code == 422


def test_removed_measured_petrol_fuel_activity_is_rejected_without_creating_a_record(client):
    _register(client, "measured-petrol-fuel@example.com")
    payload = _transport_payload(answer={
        "activity_code": "transportation.road_fuel_consumed",
        "answer_status": "provided",
        "quantity": {"value": "1.5", "unit": "L"},
        "measurement_quality": "receipt_or_invoice",
        "attributes": {"vehicle_type": "car", "fuel_type": "petrol"},
    })
    payload.pop("mileage_km_per_litre", None)
    response = client.post(
        "/api/v1/environmental-activities/transportation", json=payload,
        headers=_headers(client, "measured-petrol-fuel-no-mileage"),
    )
    assert response.status_code == 422
    assert client.get("/api/v1/environmental-activities/entries?module=transportation").json() == {"entries": []}


def test_transport_rejects_missing_or_invalid_measured_quantity_clearly(client):
    _register(client, "transport-validation@example.com")
    missing = _transport_payload(answer={
        "activity_code": "transportation.personal_road_vehicle_distance",
        "answer_status": "provided",
        "measurement_quality": "direct_measurement",
        "attributes": {"vehicle_type": "car", "powertrain": "petrol"},
    })
    response = client.post(
        "/api/v1/environmental-activities/transportation", json=missing,
        headers=_headers(client),
    )
    assert response.status_code == 422
    assert "provided transportation answers require a quantity" in str(response.json()["detail"])

    invalid = _transport_payload(answer={
        **_transport_payload()["answer"],
        "quantity": {"value": "NaN", "unit": "vehicle_km"},
    })
    invalid_response = client.post(
        "/api/v1/environmental-activities/transportation", json=invalid,
        headers=_headers(client, "transport-invalid-quantity"),
    )
    assert invalid_response.status_code == 422


def test_legacy_transport_shapes_are_owner_scoped_and_summary_safe(client):
    _register(client, "legacy-transport-owner@example.com")
    db = database_dependencies.SessionLocal()
    try:
        owner = db.query(User).filter_by(email="legacy-transport-owner@example.com").one()
        other = User(
            full_name="Other User", email="legacy-transport-other@example.com",
            password_hash="synthetic-hash", is_active=True,
        )
        db.add(other)
        db.flush()
        for user, quantity in ((owner, "18.250"), (other, "999")):
            db.add(CarbonAssessment(
                user_id=user.id,
                period_start=date(2026, 5, 2), period_end=date(2026, 5, 2),
                activity_data=[{"record_type": "environmental_activity_capture", "module": "transportation",
                                "payload": {"activity_date": "2026-05-02", "answer": {
                                            "activity_code": "transportation.personal_road_vehicle_distance",
                                            "answer_status": "provided",
                                            "quantity": {"value": quantity, "unit": "vehicle_km"},
                                            "measurement_quality": "direct_measurement",
                                            "attributes": {"vehicle_type": "car", "powertrain": "petrol"}}}}],
                domain_results={"capture_metadata": {"record_type": "environmental_activity_capture",
                                                      "module": "transportation"}},
                total_kg_co2=None, coverage_status="unavailable",
            ))
        db.add(CarbonAssessment(
            user_id=owner.id,
            period_start=date(2026, 5, 4), period_end=date(2026, 5, 4),
            activity_data=[{"record_type": "environmental_activity_capture", "module": "transportation",
                            "payload": {"activity_date": "2026-05-04", "answer": {
                                "activity_code": "transportation.public_intracity_bus_passenger_distance",
                                "answer_status": "unknown", "quantity": None,
                            }}}],
            domain_results={"capture_metadata": {"record_type": "environmental_activity_capture",
                                                  "module": "transportation"}},
            total_kg_co2=None, coverage_status="unavailable",
        ))
        db.commit()
    finally:
        db.close()

    summary = client.get("/api/v1/environmental-activities/summary")
    assert summary.status_code == 200
    transport = summary.json()["transportation"]
    assert transport["by_activity"] == [{
        "activity_code": "transportation.personal_road_vehicle_distance",
        "unit": "vehicle_km", "measurement_quality": "direct_measurement", "quantity": "18.250",
    }]
    assert transport["entry_count"] == 1
    assert transport["unmeasured_entry_count"] == 0
    assert "999" not in str(transport)


def test_capture_serialization_handles_current_and_legacy_calculation_metadata():
    owner_id = uuid4()
    shared = {
        "id": uuid4(),
        "user_id": owner_id,
        "period_start": date(2026, 5, 1),
        "period_end": date(2026, 5, 1),
        "activity_data": [{"module": "water", "payload": {"quantity": "42.5000", "unit": "L"}}],
        "total_kg_co2": None,
        "coverage_status": "unavailable",
    }
    current = CarbonAssessment(
        **shared,
        domain_results={"capture_metadata": {
            "record_type": "environmental_activity_capture", "module": "water",
            "calculation_status": "unavailable", "calculation_reason": "no_approved_factor_or_method",
        }},
    )
    legacy = CarbonAssessment(
        **shared,
        domain_results={"capture_metadata": {"record_type": "environmental_activity_capture", "module": "water"}},
    )

    for row in (current, legacy):
        serialized = serialize_capture(row)
        assert serialized["module"] == "water"
        assert serialized["period_start"] == "2026-05-01"
        assert serialized["period_end"] == "2026-05-01"
        assert serialized["payload"]["quantity"] == "42.5000"
        assert serialized["payload"]["unit"] == "L"
        assert serialized["calculation_status"] == "unavailable"
        assert serialized["calculation_reason"] == "no_approved_factor_or_method"


def test_water_daily_and_monthly_validation_and_overlap(client):
    _register(client, "water@example.com")
    daily = client.post("/api/v1/environmental-activities/water", json=_water_payload(), headers=_headers(client))
    assert daily.status_code == 201
    overlap = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(
            period_start="2026-05-01", period_end="2026-05-31", period_type="monthly", quantity="200"
        ),
        headers=_headers(client, "synthetic-key-0002"),
    )
    assert overlap.status_code == 409
    invalid = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(period_end="2026-05-02"),
        headers=_headers(client, "synthetic-key-0003"),
    )
    assert invalid.status_code == 422
    monthly = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(
            period_start="2026-05-01", period_end="2026-05-31", period_type="monthly",
            category="cooking", quantity="75",
        ),
        headers=_headers(client, "synthetic-key-0005"),
    )
    assert monthly.status_code == 201
    summary = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert summary["entry_count"] == 2
    assert summary["total_litres"] == "117.5000"
    assert summary["by_category"] == {"bathing": "42.5000", "cooking": "75"}
    assert summary["daily_recorded_litres_by_month"]["2026-05"] == "42.5000"
    assert summary["full_month_readings_litres_by_month"]["2026-05"] == "75"
    missing_unit = _water_payload()
    missing_unit.pop("unit")
    missing = client.post(
        "/api/v1/environmental-activities/water", json=missing_unit,
        headers=_headers(client, "synthetic-key-0004"),
    )
    assert missing.status_code == 422


def test_water_unit_and_estimate_policy(client):
    _register(client, "water-units@example.com")
    wrong_unit = client.post(
        "/api/v1/environmental-activities/water", json=_water_payload(unit="m3"), headers=_headers(client)
    )
    estimate = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(measurement_quality="user_estimate"),
        headers=_headers(client, "synthetic-key-0002"),
    )
    assert wrong_unit.status_code == 422
    assert estimate.status_code == 422


def test_water_summary_withholds_totals_for_overlapping_persisted_periods(client):
    _register(client, "water-overlap@example.com")
    daily = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(),
        headers=_headers(client),
    )
    assert daily.status_code == 201

    db = database_dependencies.SessionLocal()
    try:
        original = db.query(CarbonAssessment).one()
        db.add(CarbonAssessment(
            id=uuid4(),
            user_id=original.user_id,
            period_start=date(2026, 5, 1),
            period_end=date(2026, 5, 31),
            activity_data=[{
                "record_type": "environmental_activity_capture",
                "contract_version": "environmental-activity-capture.1",
                "module": "water",
                "payload": {
                    "period_start": "2026-05-01", "period_end": "2026-05-31",
                    "period_type": "monthly", "category": "bathing", "quantity": "200",
                    "unit": "L", "measurement_quality": "meter_reading",
                },
            }],
            domain_results={"capture_metadata": {
                "record_type": "environmental_activity_capture", "module": "water",
                "calculation_status": "unavailable",
                "calculation_reason": "no_approved_factor_or_method",
            }},
            total_kg_co2=None,
            coverage_status="unavailable",
        ))
        db.commit()
    finally:
        db.close()

    water = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert water["entry_count"] == 2
    assert water["aggregation_status"] == "conflict"
    assert water["total_litres"] is None
    assert water["by_category"] == {}
    assert water["daily_recorded_litres_by_month"] == {}
    assert water["full_month_readings_litres_by_month"] == {}


def test_waste_categories_treatment_and_summaries(client):
    _register(client, "waste@example.com")
    recycled = client.post("/api/v1/environmental-activities/waste", json=_waste_payload(), headers=_headers(client))
    composted = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="organic_wet", treatment="composted", quantity="0"),
        headers=_headers(client, "synthetic-key-0002"),
    )
    disposed = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="paper", treatment="disposed", quantity="2"),
        headers=_headers(client, "synthetic-key-0004"),
    )
    reused = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="e_waste", treatment="reused", quantity="3"),
        headers=_headers(client, "synthetic-key-0005"),
    )
    unknown = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="dry_recyclable", treatment="unknown", quantity="4"),
        headers=_headers(client, "synthetic-key-0006"),
    )
    assert all(response.status_code == 201 for response in (recycled, composted, disposed, reused, unknown))
    summary = client.get("/api/v1/environmental-activities/summary").json()["waste"]
    assert summary["entry_count"] == 5
    assert summary["total_kg"] == "10.25"
    assert summary["recycled_kg"] == "1.25"
    invalid = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(category="paper", treatment="composted"),
        headers=_headers(client, "synthetic-key-0003"),
    )
    assert invalid.status_code == 422


def test_legacy_display_treatment_recycled_is_counted_without_claiming_benefits(client):
    _register(client, "legacy-waste@example.com")
    db = database_dependencies.SessionLocal()
    try:
        owner = db.query(User).filter_by(email="legacy-waste@example.com").one()
        db.add(CarbonAssessment(
            user_id=owner.id, period_start=date(2026, 5, 3), period_end=date(2026, 5, 3),
            activity_data=[{"record_type": "environmental_activity_capture", "module": "waste",
                            "payload": {"activity_date": "2026-05-03", "category": "Plastic",
                                        "quantity": "50", "unit": "kg", "treatment": "Recycled"}}],
            domain_results={"capture_metadata": {"record_type": "environmental_activity_capture", "module": "waste"}},
            total_kg_co2=None, coverage_status="unavailable",
        ))
        db.commit()
    finally:
        db.close()
    waste = client.get("/api/v1/environmental-activities/summary").json()["waste"]
    assert waste["total_kg"] == "50"
    assert waste["recycled_kg"] == "50"
    assert "benefit" not in str(waste).lower()


def test_capture_requires_authenticated_owner_csrf_and_idempotency_key(client):
    assert client.get("/api/v1/environmental-activities/entries").status_code == 401
    _register(client, "security@example.com")
    no_csrf = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(), headers={"Idempotency-Key": "synthetic-key-0001"},
    )
    no_key = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(), headers={"X-CSRF-Token": _csrf(client)},
    )
    assert no_csrf.status_code == 403
    assert no_key.status_code == 400


def test_missing_data_is_null_and_explicit_zero_is_preserved(client):
    _register(client, "zero-water@example.com")
    summary = client.get("/api/v1/environmental-activities/summary").json()
    assert summary["water"]["total_litres"] is None
    assert summary["waste"]["total_kg"] is None
    assert summary["waste"]["recycled_kg"] is None

    saved = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(quantity="0"),
        headers=_headers(client),
    )
    assert saved.status_code == 201
    assert saved.json()["payload"]["quantity"] == "0"
    summary = client.get("/api/v1/environmental-activities/summary").json()["water"]
    assert summary["entry_count"] == 1
    assert summary["total_litres"] == "0"


def test_client_cannot_supply_owner_fields(client):
    _register(client, "owner-input@example.com")
    response = client.post(
        "/api/v1/environmental-activities/water",
        json=_water_payload(user_id="00000000-0000-0000-0000-000000000001"),
        headers=_headers(client),
    )
    assert response.status_code == 422


def test_capture_is_user_scoped_and_not_exposed_as_carbon_history(client):
    _register(client, "owner@example.com")
    saved = client.post(
        "/api/v1/environmental-activities/water", json=_water_payload(), headers=_headers(client)
    )
    assert saved.status_code == 201
    assert client.get(f"/api/v1/carbon/assessments/{saved.json()['id']}").status_code == 404
    assert client.get("/api/v1/carbon/assessments").json() == []
    assert client.get("/api/v1/carbon/summary").json()["assessment_count"] == 0

    db = database_dependencies.SessionLocal()
    try:
        owner = db.query(User).filter(User.email == "owner@example.com").one()
        context = _assessment_context(db, owner)
        assert context is not None
        assert context["saved_environmental_activity"]["water"]["by_category"] == {"bathing": "42.5000"}
        assert context["saved_environmental_activity"]["water"]["total_litres"] == "42.5000"
    finally:
        db.close()

    _register(client, "other@example.com")
    assert client.get("/api/v1/environmental-activities/entries").json() == {"entries": []}

    db = database_dependencies.SessionLocal()
    try:
        rows = db.query(CarbonAssessment).all()
        assert len(rows) == 1
        assert rows[0].total_kg_co2 is None
        assert rows[0].coverage_status == "unavailable"
        other = db.query(User).filter(User.email == "other@example.com").one()
        assert _assessment_context(db, other) is None
    finally:
        db.close()


def test_existing_carbon_history_remains_visible_after_activity_capture(client):
    _register(client, "history-preserved@example.com")
    assessment = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [{
                "domain": "home_energy", "activity_key": "grid_electricity_kwh",
                "amount": "10", "unit": "kWh",
            }],
        },
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert assessment.status_code == 201
    capture = client.post(
        "/api/v1/environmental-activities/waste",
        json=_waste_payload(),
        headers=_headers(client),
    )
    assert capture.status_code == 201
    history = client.get("/api/v1/carbon/assessments").json()
    summary = client.get("/api/v1/carbon/summary").json()
    assert len(history) == 1
    assert history[0]["id"] == assessment.json()["id"]
    assert summary["assessment_count"] == 1


def test_dashboard_links_to_dedicated_activity_pages_without_sample_statistics(client):
    _register(client, "dashboard-activity@example.com")
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "Transportation" in response.text
    assert "Water consumption" in response.text
    assert "Waste management" in response.text
    assert 'href="/transportation"' in response.text
    assert 'href="/water"' in response.text
    assert 'href="/waste"' in response.text
    assert 'data-transport-form' not in response.text
    assert 'data-water-form' not in response.text
    assert 'data-waste-form' not in response.text
    assert 'src="/static/js/environmental-activities.js"' in response.text
    assert "Loading saved activity" in response.text
    assert "0 kg CO2e avoided" not in response.text
    for path, heading, form_selector in (
        ("/transportation", "Transportation", "data-transport-form"),
        ("/water", "Water consumption", "data-water-form"),
        ("/waste", "Waste management", "data-waste-form"),
    ):
        page = client.get(path)
        assert page.status_code == 200
        assert heading in page.text
        assert form_selector in page.text


@pytest.mark.parametrize(
    "payload",
    [
        _water_payload(quantity="-1"),
        _waste_payload(quantity="NaN"),
        _waste_payload(unit="L"),
    ],
)
def test_invalid_quantities_and_units_rejected_by_contract(payload):
    is_water = "period_type" in payload
    with pytest.raises(ValidationError):
        (WaterCapture if is_water else WasteCapture).model_validate(payload)
