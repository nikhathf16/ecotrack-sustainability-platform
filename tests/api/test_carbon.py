import pytest

from datetime import date
from decimal import Decimal
from uuid import UUID

from app.database import dependencies as database_dependencies
from app.models.carbon import CarbonAssessment, EmissionFactor
from app.models.user import User
from app.core.security import hash_password

PASSWORD = "Sustainable1!"


def get_csrf(client):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["data"]["csrf_token"]


def register_user(client, email):
    token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": email, "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    return response.json()["data"]["id"]


def add_electricity_factor(
    emissions_unit="kgCO2",
    version="cea-v22.0-fy2025-26",
    is_current=True,
):
    db = database_dependencies.SessionLocal()
    try:
        db.add(
            EmissionFactor(
                factor_code="grid_electricity_kwh",
                version=version,
                domain="home_energy",
                factor_value=Decimal("0.675098683"),
                activity_unit="kWh",
                emissions_unit=emissions_unit,
                geography="India unified grid",
                reference_period="FY 2025-26",
                valid_from=date(2025, 4, 1),
                valid_to=date(2026, 3, 31),
                source_name="Central Electricity Authority, CO2 Baseline Database Version 22.0",
                source_url="https://cea.nic.in/api/cdm-report-version/view-excel/en/83",
                source_version="22.0",
                methodology="Weighted average including renewable generation and captive injection.",
                is_current=is_current,
            )
        )
        db.commit()
    finally:
        db.close()


def test_factor_catalog_exposes_verified_source(client):
    add_electricity_factor()

    response = client.get("/api/v1/carbon/factors")

    assert response.status_code == 200
    factor = response.json()[0]
    assert factor["factor_code"] == "grid_electricity_kwh"
    assert factor["factor_value"] == "0.675098683"
    assert factor["emissions_unit"] == "kgCO2"
    assert factor["reference_period"] == "FY 2025-26"
    assert factor["valid_from"] == "2025-04-01"
    assert factor["valid_to"] == "2026-03-31"
    assert factor["source_version"] == "22.0"
    assert factor["source_url"].startswith("https://cea.nic.in/")
    assert factor["is_catalog_preferred"] is True
    assert factor["is_valid_for_period"] is False

    historical = client.get(
        "/api/v1/carbon/factors?period_start=2025-04-01&period_end=2026-03-31"
    )
    assert historical.status_code == 200
    assert historical.json()[0]["is_catalog_preferred"] is True
    assert historical.json()[0]["is_valid_for_period"] is True

    future = client.get(
        "/api/v1/carbon/factors?period_start=2026-04-01&period_end=2027-03-31"
    )
    assert future.status_code == 200
    assert future.json()[0]["is_catalog_preferred"] is True
    assert future.json()[0]["is_valid_for_period"] is False


def test_factor_api_requires_complete_ordered_period_parameters(client):
    add_electricity_factor()
    missing_end = client.get("/api/v1/carbon/factors?period_start=2025-04-01")
    reversed_period = client.get(
        "/api/v1/carbon/factors?period_start=2026-04-01&period_end=2025-04-01"
    )
    assert missing_end.status_code == 422
    assert reversed_period.status_code == 422


def test_assessment_calculates_only_verified_factor_and_persists(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    token = get_csrf(client)

    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "user_id": "00000000-0000-0000-0000-000000000001",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "100",
                    "unit": "kWh",
                },
                {
                    "domain": "transport",
                    "activity_key": "transport_km",
                    "amount": "50",
                    "unit": "km",
                },
            ],
        },
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["coverage_status"] == "partial"
    assert body["total_kg_co2"] is None
    assert body["known_emissions_kg_co2"] == "67.509868"
    assert body["domain_results"]["home_energy"]["emissions_kg_co2"] == 67.509868
    electricity = body["domain_results"]["home_energy"]["activities"][0]
    assert electricity["factor"]["version"] == "cea-v22.0-fy2025-26"
    assert electricity["factor"]["source_version"] == "22.0"
    assert body["domain_results"]["transport"]["status"] == "unavailable"
    assert body["domain_results"]["transport"]["activities"][0]["emissions_kg_co2"] is None
    assert body["domain_results"]["food"]["status"] == "not_provided"

    history = client.get("/api/v1/carbon/assessments")
    assert history.status_code == 200
    assert [item["id"] for item in history.json()] == [body["id"]]
    detail = client.get(f"/api/v1/carbon/assessments/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == body["id"]


def test_assessments_require_authentication_and_csrf(client):
    unauthenticated = client.get("/api/v1/carbon/assessments")
    assert unauthenticated.status_code == 401

    register_user(client, "aarav@example.com")
    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "10",
                    "unit": "kWh",
                }
            ],
        },
    )
    assert response.status_code == 403


def test_assessment_history_is_user_scoped(client):
    add_electricity_factor()
    owner_id = register_user(client, "owner@example.com")

    db = database_dependencies.SessionLocal()
    try:
        other_user = User(
            full_name="Other Person",
            email="other@example.com",
            password_hash=hash_password(PASSWORD),
            is_active=True,
        )
        db.add(other_user)
        db.commit()
        other_user_id = other_user.id
    finally:
        db.close()

    token = get_csrf(client)
    created = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "user_id": str(other_user_id),
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "10",
                    "unit": "kWh",
                }
            ],
        },
        headers={"X-CSRF-Token": token},
    )
    assert created.status_code == 201
    owner_assessment_id = created.json()["id"]

    db = database_dependencies.SessionLocal()
    try:
        stored_assessment = db.query(CarbonAssessment).filter(
            CarbonAssessment.id == UUID(owner_assessment_id)
        ).one()
        assert stored_assessment.user_id == UUID(owner_id)
    finally:
        db.close()

    token = get_csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert login.status_code == 200
    token = get_csrf(client)
    other_created = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "user_id": str(owner_id),
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "20",
                    "unit": "kWh",
                }
            ],
        },
        headers={"X-CSRF-Token": token},
    )
    assert other_created.status_code == 201
    other_assessment_id = other_created.json()["id"]

    assert client.get(f"/api/v1/carbon/assessments/{owner_assessment_id}").status_code == 404
    assert client.get(f"/api/v1/carbon/assessments/{other_assessment_id}").status_code == 200
    assert [item["id"] for item in client.get("/api/v1/carbon/assessments").json()] == [
        other_assessment_id
    ]
    assert client.get("/api/v1/carbon/summary").json()["assessment_count"] == 1

    token = get_csrf(client)
    owner_login = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert owner_login.status_code == 200
    assert client.get(f"/api/v1/carbon/assessments/{owner_assessment_id}").status_code == 200
    assert client.get(f"/api/v1/carbon/assessments/{other_assessment_id}").status_code == 404
    assert [item["id"] for item in client.get("/api/v1/carbon/assessments").json()] == [
        owner_assessment_id
    ]
    assert other_user_id != UUID(owner_id)


def test_assessment_rejects_reversed_period(client):
    register_user(client, "aarav@example.com")
    token = get_csrf(client)

    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": date(2026, 2, 1).isoformat(),
            "period_end": date(2026, 1, 1).isoformat(),
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "10",
                    "unit": "kWh",
                }
            ],
        },
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 422


def test_factor_with_wrong_activity_unit_is_unavailable(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    token = get_csrf(client)

    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "10",
                    "unit": "MWh",
                }
            ],
        },
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 201
    result = response.json()["domain_results"]["home_energy"]
    assert result["status"] == "unavailable"
    assert result["emissions_kg_co2"] is None


def test_factor_with_incompatible_emissions_unit_is_unavailable(client):
    add_electricity_factor(emissions_unit="kgCO2e")
    register_user(client, "aarav@example.com")
    token = get_csrf(client)

    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "10",
                    "unit": "kWh",
                }
            ],
        },
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 201
    result = response.json()["domain_results"]["home_energy"]
    assert result["status"] == "unavailable"
    assert result["emissions_kg_co2"] is None


def test_domain_emissions_round_once_after_summing_activities(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    token = get_csrf(client)

    response = client.post(
        "/api/v1/carbon/assessments",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "0.0001",
                    "unit": "kWh",
                },
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "0.0001",
                    "unit": "kWh",
                },
            ],
        },
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 201
    result = response.json()["domain_results"]["home_energy"]
    assert result["emissions_kg_co2"] == 0.000135


def assessment_payload(period_start="2026-01-01", period_end="2026-01-31"):
    return {
        "period_start": period_start,
        "period_end": period_end,
        "activities": [
            {
                "domain": "home_energy",
                "activity_key": "grid_electricity_kwh",
                "amount": "100",
                "unit": "kWh",
            }
        ],
    }


@pytest.mark.parametrize(
    ("period_start", "period_end"),
    [
        ("2025-03-01", "2025-03-31"),
        ("2026-04-01", "2026-04-30"),
        ("2026-03-15", "2026-04-14"),
    ],
)
def test_factor_is_unavailable_outside_its_valid_period(client, period_start, period_end):
    add_electricity_factor()
    register_user(client, "aarav@example.com")

    response = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload(period_start, period_end),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["coverage_status"] == "unavailable"
    assert result["known_emissions_kg_co2"] is None
    assert result["total_kg_co2"] is None
    assert result["domain_results"]["home_energy"]["status"] == "unavailable"
    electricity = result["domain_results"]["home_energy"]["activities"][0]
    assert electricity["reason"] == "no_factor_valid_for_period"
    assert electricity["amount"] == "100"
    assert electricity["emissions_kg_co2"] is None


def test_factor_is_usable_through_last_valid_day_and_not_after(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")

    last_valid_day = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload("2026-03-31", "2026-03-31"),
    )
    first_invalid_day = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload("2026-04-01", "2026-04-01"),
    )

    assert last_valid_day.status_code == 200
    assert last_valid_day.json()["domain_results"]["home_energy"]["activities"][0]["status"] == "calculated"
    full_financial_year = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload("2025-04-01", "2026-03-31"),
    )
    assert full_financial_year.status_code == 200
    assert full_financial_year.json()["domain_results"]["home_energy"]["activities"][0]["status"] == "calculated"
    assert first_invalid_day.status_code == 200
    assert first_invalid_day.json()["domain_results"]["home_energy"]["activities"][0]["reason"] == "no_factor_valid_for_period"


def test_february_2026_250_kwh_calculation_remains_unchanged(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")

    response = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload("2026-02-01", "2026-02-28")
        | {"activities": [{
            "domain": "home_energy",
            "activity_key": "grid_electricity_kwh",
            "amount": "250",
            "unit": "kWh",
        }]},
    )

    assert response.status_code == 200
    activity = response.json()["domain_results"]["home_energy"]["activities"][0]
    assert activity["amount"] == "250"
    assert activity["status"] == "calculated"
    assert activity["emissions_kg_co2"] == 168.774671


def test_saved_historical_factor_snapshot_is_not_recalculated(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    token = get_csrf(client)
    created = client.post(
        "/api/v1/carbon/assessments",
        json=assessment_payload("2026-02-01", "2026-02-28")
        | {"activities": [{
            "domain": "home_energy",
            "activity_key": "grid_electricity_kwh",
            "amount": "250",
            "unit": "kWh",
        }]},
        headers={"X-CSRF-Token": token},
    )
    assert created.status_code == 201
    saved_factor = created.json()["domain_results"]["home_energy"]["activities"][0]["factor"]

    db = database_dependencies.SessionLocal()
    try:
        factor = db.query(EmissionFactor).filter_by(factor_code="grid_electricity_kwh").one()
        factor.factor_value = Decimal("0.7")
        db.commit()
    finally:
        db.close()

    history = client.get("/api/v1/carbon/assessments").json()[0]
    saved_activity = history["domain_results"]["home_energy"]["activities"][0]
    assert saved_activity["factor"] == saved_factor
    assert saved_activity["emissions_kg_co2"] == 168.774671


def test_historical_factor_version_is_selected_by_period(client):
    add_electricity_factor(is_current=False)
    register_user(client, "aarav@example.com")

    response = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload(),
    )

    assert response.status_code == 200
    result = response.json()
    activity = result["domain_results"]["home_energy"]["activities"][0]
    assert activity["status"] == "calculated"
    assert activity["factor"]["version"] == "cea-v22.0-fy2025-26"


def test_missing_factor_returns_unavailable_instead_of_zero(client):
    register_user(client, "aarav@example.com")
    response = client.post(
        "/api/v1/carbon/calculate",
        json=assessment_payload(),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["coverage_status"] == "unavailable"
    assert result["known_emissions_kg_co2"] is None
    electricity = result["domain_results"]["home_energy"]["activities"][0]
    assert electricity["reason"] == "no_factor_valid_for_period"
    assert electricity["amount"] == "100"
    assert electricity["emissions_kg_co2"] is None


def test_multiple_electricity_entries_sum_before_rounding(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    response = client.post(
        "/api/v1/carbon/calculate",
        json={
            "period_start": "2026-01-01",
            "period_end": "2026-01-31",
            "activities": [
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "40",
                    "unit": "kWh",
                },
                {
                    "domain": "home_energy",
                    "activity_key": "grid_electricity_kwh",
                    "amount": "60",
                    "unit": "kWh",
                },
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["domain_results"]["home_energy"]["emissions_kg_co2"] == 67.509868


def test_calculate_endpoint_is_authenticated_and_does_not_persist(client):
    add_electricity_factor()
    assert client.post("/api/v1/carbon/calculate", json=assessment_payload()).status_code == 401

    register_user(client, "aarav@example.com")
    response = client.post("/api/v1/carbon/calculate", json=assessment_payload())

    assert response.status_code == 200
    assert response.json()["domain_results"]["home_energy"]["emissions_kg_co2"] == 67.509868
    assert response.json()["total_kg_co2"] is None
    assert client.get("/api/v1/carbon/assessments").json() == []


def test_negative_activity_is_rejected(client):
    register_user(client, "aarav@example.com")
    token = get_csrf(client)
    payload = assessment_payload()
    payload["activities"][0]["amount"] = "-1"

    response = client.post(
        "/api/v1/carbon/assessments",
        json=payload,
        headers={"X-CSRF-Token": token},
    )

    assert response.status_code == 422


def test_summary_distinguishes_known_emissions_from_incomplete_total(client):
    add_electricity_factor()
    register_user(client, "aarav@example.com")
    token = get_csrf(client)
    created = client.post(
        "/api/v1/carbon/assessments",
        json=assessment_payload(),
        headers={"X-CSRF-Token": token},
    )
    assert created.status_code == 201

    summary = client.get("/api/v1/carbon/summary")

    assert summary.status_code == 200
    body = summary.json()
    assert body["assessment_count"] == 1
    assert body["coverage_status"] == "partial"
    assert body["known_emissions_kg_co2"] == "67.509868"
    assert body["total_kg_co2"] is None
    assert "contributions" not in body
    assert body["latest_assessment"]["id"] == created.json()["id"]


def test_summary_and_assessment_detail_require_authentication(client):
    assert client.get("/api/v1/carbon/summary").status_code == 401
    assert (
        client.get("/api/v1/carbon/assessments/00000000-0000-0000-0000-000000000001").status_code
        == 401
    )


def test_dashboard_discloses_co2_only_and_partial_factor_coverage(client):
    register_user(client, "aarav@example.com")

    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "kg CO2, not CO2e" in response.text
    assert "When factor coverage is incomplete, the complete footprint remains unavailable." in response.text
