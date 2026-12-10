from datetime import date
from uuid import uuid4

from app.models.carbon import CarbonAssessment, EmissionFactor


PASSWORD = "Sustainable1!"


def _csrf(client):
    return client.get("/api/v1/auth/csrf").json()["data"]["csrf_token"]


def _register(client):
    email = f"preview-{uuid4()}@example.com"
    token = _csrf(client)
    response = client.post("/api/v1/auth/register", json={
        "full_name": "Preview User", "email": email, "password": PASSWORD,
    }, headers={"X-CSRF-Token": token})
    assert response.status_code == 201
    return email


def _factor(**overrides):
    return EmissionFactor(
        factor_code="grid_electricity_kwh", version=f"preview-{uuid4().hex[:8]}",
        domain="home_energy", factor_value="0.6812", activity_unit="kWh", emissions_unit="kgCO2",
        geography="India", reference_period="synthetic preview test period",
        valid_from=date(2026, 1, 1), valid_to=date(2026, 12, 31),
        source_name="Synthetic test-only source", source_url="https://example.invalid/test-only",
        source_version="test-only", methodology="Test fixture, not production factor data.",
        is_current=True, **overrides,
    )


def test_electricity_preview_uses_full_period_factor_and_does_not_persist(client, db_session):
    email = _register(client)
    db_session.add(_factor())
    db_session.commit()
    before = db_session.query(CarbonAssessment).count()
    headers = {"X-CSRF-Token": _csrf(client)}
    valid = client.post("/api/v1/carbon/preview/electricity", headers=headers, json={
        "amount": "250", "period_start": "2026-02-01", "period_end": "2026-02-28",
    })
    assert valid.status_code == 200, valid.text
    assert valid.json()["calculation_status"] == "calculated"
    assert valid.json()["emissions_kg_co2"] == "170.300000"
    assert valid.json()["factor"]["source_name"] == "Synthetic test-only source"

    outside_validity = client.post("/api/v1/carbon/preview/electricity", headers=headers, json={
        "amount": "250", "period_start": "2025-12-31", "period_end": "2026-01-01",
    })
    assert outside_validity.status_code == 200
    assert outside_validity.json()["calculation_status"] == "unavailable"
    assert outside_validity.json()["calculation_reason"] == "no_factor_valid_for_period"

    invalid_period = client.post("/api/v1/carbon/preview/electricity", headers=headers, json={
        "amount": "250", "period_start": "2026-02-28", "period_end": "2026-02-01",
    })
    assert invalid_period.status_code == 422
    assert db_session.query(CarbonAssessment).count() == before
    assert client.get("/api/v1/sustainability/recommendations").status_code == 200


def test_transport_preview_returns_estimates_and_requires_user_mileage_without_saving(client, db_session):
    _register(client)
    before = db_session.query(CarbonAssessment).count()
    headers = {"X-CSRF-Token": _csrf(client)}
    payload = {
        "activity_date": "2026-05-02", "mileage_km_per_litre": "50",
        "answer": {
            "activity_code": "transportation.personal_road_vehicle_distance", "answer_status": "provided",
            "quantity": {"value": "78", "unit": "vehicle_km"}, "measurement_quality": "direct_measurement",
            "attributes": {"vehicle_type": "two_wheeler", "powertrain": "petrol"},
        },
    }
    response = client.post("/api/v1/environmental-activities/preview/transportation", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()["calculation_result"]
    assert result["activities"][0]["estimated_fuel_litres"] == "1.560000"
    assert result["emissions"] == "4.595292"
    assert result["activities"][0]["emissions_components"]["ttw_kg_co2e"] == "3.481920"

    missing_mileage = dict(payload)
    del missing_mileage["mileage_km_per_litre"]
    rejected = client.post("/api/v1/environmental-activities/preview/transportation", headers=headers, json=missing_mileage)
    assert rejected.status_code == 422
    assert db_session.query(CarbonAssessment).count() == before


def test_water_preview_discloses_explicit_historical_proxy_and_does_not_save(client, db_session):
    _register(client)
    db_session.add(_factor())
    db_session.commit()
    before = db_session.query(CarbonAssessment).count()
    headers = {"X-CSRF-Token": _csrf(client)}
    payload = {
        "period_start": "2026-02-01", "period_end": "2026-02-28", "period_type": "monthly",
        "category": "ALL", "quantity": "42500.0000", "unit": "L", "measurement_quality": "meter_reading",
        "water_system": "bengaluru_centralized_2016_17",
    }
    response = client.post("/api/v1/environmental-activities/preview/water", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    activity = response.json()["calculation_result"]["activities"][0]
    assert activity["water_energy_proxy_kwh"] == "83.725000"
    assert activity["factor"]["water_source_version"] == "2016-17-case-study"
    assert activity["factor"]["grid_factor"]["source_name"] == "Synthetic test-only source"

    payload["water_system"] = "unknown"
    not_selected = client.post("/api/v1/environmental-activities/preview/water", headers=headers, json=payload)
    assert not_selected.status_code == 200
    assert not_selected.json()["calculation_status"] == "unavailable"
    assert db_session.query(CarbonAssessment).count() == before


def test_waste_preview_calculates_supported_compost_and_keeps_recycling_unavailable(client, db_session):
    _register(client)
    before = db_session.query(CarbonAssessment).count()
    headers = {"X-CSRF-Token": _csrf(client)}
    payload = {
        "activity_date": "2026-05-03", "category": "organic_wet", "quantity": "2.5", "unit": "kg",
        "treatment": "composted", "measurement_quality": "direct_measurement",
    }
    compost = client.post("/api/v1/environmental-activities/preview/waste", headers=headers, json=payload)
    assert compost.status_code == 200, compost.text
    assert compost.json()["calculation_status"] == "estimated"
    assert compost.json()["calculation_result"]["emissions_unit"] == "kgCO2e"

    payload.update(category="dry_recyclable", treatment="recycled")
    recycled = client.post("/api/v1/environmental-activities/preview/waste", headers=headers, json=payload)
    assert recycled.status_code == 200
    assert recycled.json()["calculation_status"] == "unavailable"
    assert recycled.json()["calculation_reason"] == "no_supported_waste_category_treatment_method"
    assert db_session.query(CarbonAssessment).count() == before


def test_preview_requires_authentication_and_csrf(client):
    unauthenticated = client.post("/api/v1/carbon/preview/electricity", json={
        "amount": "1", "period_start": "2026-01-01", "period_end": "2026-01-31",
    })
    assert unauthenticated.status_code in {401, 403}
    _register(client)
    no_csrf = client.post("/api/v1/carbon/preview/electricity", json={
        "amount": "1", "period_start": "2026-01-01", "period_end": "2026-01-31",
    })
    assert no_csrf.status_code == 403
