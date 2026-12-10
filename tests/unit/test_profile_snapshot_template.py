from types import SimpleNamespace

import pytest

from app.web.routes import templates


@pytest.mark.parametrize("factor_value", [None, "legacy-factor-value", []])
def test_profile_snapshot_renders_legacy_optional_factor_metadata(factor_value):
    snapshot = SimpleNamespace(
        activity_data=[{"answers": {}, "calculation_summary": {}}],
        domain_results={
            "transport": {
                "status": "unavailable",
                "emissions": None,
                "emissions_unit": "kgCO2e",
                "activities": [{"status": "unavailable", "factor": factor_value}],
            },
            "water": {
                "status": "unavailable",
                "emissions": None,
                "emissions_unit": "kgCO2",
                "activities": [{"status": "unavailable", "factor": factor_value}],
            },
            "waste": {"status": "unavailable", "activities": []},
        },
        period_start="2025-11-01",
        period_end="2025-11-30",
        coverage_status="partial",
        known_emissions_kg_co2=None,
    )

    html = templates.get_template("_personal_assessment_snapshot.html").module.render_personal_assessment_snapshot(snapshot)

    assert "Transportation emissions:</strong>" in html
    assert "Water emissions:</strong>" in html
    assert "Unavailable" in html
    assert "Source: None" not in html
    assert "kg CO2e" not in html
    assert "Complete four-category total:</strong> Unavailable." in html


def test_profile_snapshot_shows_saved_transport_factor_source_when_present():
    snapshot = SimpleNamespace(
        activity_data=[{"answers": {}, "calculation_summary": {}}],
        domain_results={
            "transport": {
                "status": "estimated",
                "emissions": "4.5",
                "emissions_unit": "kgCO2e",
                "activities": [{"status": "estimated", "factor": {
                    "source_name": "Saved transport source", "source_version": "V1",
                }}],
            },
        },
        period_start="2025-11-01",
        period_end="2025-11-30",
        coverage_status="partial",
        known_emissions_kg_co2=None,
    )

    html = templates.get_template("_personal_assessment_snapshot.html").module.render_personal_assessment_snapshot(snapshot)

    assert "Source: Saved transport source · V1." in html
    assert "Estimated · 4.5 kg CO2e" in html


@pytest.mark.parametrize("factor_value", [None, "legacy-factor-value", []])
def test_profile_page_renders_capture_with_null_or_malformed_calculated_factor(factor_value):
    profile_context = {
        "request": None,
        "csrf_token": "test-token",
        "current_user": SimpleNamespace(
            full_name="Legacy Snapshot Owner",
            email="legacy-snapshot@example.com",
            created_at="2025-01-01",
        ),
        "active_page": "profile",
        "profile_data": {},
        "latest_category_results": {},
        "latest_personal_assessment": None,
        "carbon_assessments": [],
        "personal_assessments": [],
        "checkins": [],
        "monthly_comparison": {"status": "not_enough_data", "comparisons": {}},
        "recommendations": [],
        "recommendation_history": [],
        "activity_records": [{
            "module": "transportation",
            "period_start": "2025-11-01",
            "period_end": "2025-11-30",
            "measurement_scope": None,
            "payload": {
                "answer": {
                    "activity_code": "transportation.personal_road_vehicle_distance",
                    "quantity": {"value": "78", "unit": "vehicle_km"},
                },
            },
            "calculation_result": {
                "emissions": None,
                "emissions_unit": "kgCO2e",
                "activities": [{"status": "unavailable", "factor": factor_value}],
            },
            "calculation_status": "unavailable",
            "calculation_reason": "legacy_factor_metadata_missing",
        }],
    }

    html = templates.get_template("profile.html").render(profile_context)

    assert "My Profile" in html
    assert "78 vehicle_km" in html
    assert "legacy_factor_metadata_missing" in html
    assert "Source: None" not in html
    assert "Saved calculation:</strong> Unavailable" in html
