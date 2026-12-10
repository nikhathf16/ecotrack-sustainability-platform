from datetime import date, datetime, timezone
from decimal import Decimal

from app.models.carbon import CarbonAssessment
from app.models.chat import ChatMessage
from app.models.user import User
from app.services.chat_service import _assessment_context, _prompt_messages


def test_prompt_context_is_limited_to_requesting_users_assessment(db_session):
    owner = User(
        full_name="Owner User",
        email="owner@example.com",
        password_hash="hash",
        is_active=True,
    )
    other = User(
        full_name="Other User",
        email="other@example.com",
        password_hash="hash",
        is_active=True,
    )
    db_session.add_all([owner, other])
    db_session.flush()
    db_session.add_all(
        [
            CarbonAssessment(
                user_id=owner.id,
                period_start=date(2026, 1, 1),
                period_end=date(2026, 1, 31),
                activity_data=[],
                domain_results={
                    "home_energy": {
                        "status": "calculated",
                        "known_emissions_kg_co2": 67.5,
                        "activities": [
                            {
                                "factor": {
                                    "version": "verified-owner-factor",
                                    "value": 0.675,
                                    "activity_unit": "kWh",
                                    "emissions_unit": "kgCO2",
                                    "reference_period": "FY 2025-26",
                                    "source_name": "Verified owner source",
                                }
                            }
                        ],
                    }
                },
                total_kg_co2=None,
                coverage_status="partial",
            ),
            CarbonAssessment(
                user_id=other.id,
                period_start=date(2024, 1, 1),
                period_end=date(2024, 1, 31),
                activity_data=[],
                domain_results={
                    "home_energy": {
                        "status": "calculated",
                        "known_emissions_kg_co2": 999,
                        "activities": [
                            {
                                "factor": {
                                    "version": "verified-other-factor",
                                    "value": 1.25,
                                    "activity_unit": "kWh",
                                    "emissions_unit": "kgCO2",
                                    "reference_period": "FY 2024-25",
                                    "source_name": "Verified other source",
                                }
                            }
                        ],
                    }
                },
                total_kg_co2=Decimal("999"),
                coverage_status="complete",
            ),
            ChatMessage(user_id=owner.id, role="user", content="owner-only conversation"),
            ChatMessage(user_id=other.id, role="user", content="other-only conversation"),
        ]
    )
    db_session.commit()

    owner_prompt = _prompt_messages(db_session, owner, "owner follow-up")
    other_prompt = _prompt_messages(db_session, other, "other follow-up")
    owner_context = owner_prompt[0]["content"]
    other_context = other_prompt[0]["content"]
    owner_transcript = "\n".join(message["content"] for message in owner_prompt)
    other_transcript = "\n".join(message["content"] for message in other_prompt)

    assert "2026-01-01" in owner_context
    assert "verified-owner-factor" in owner_context
    assert "67.5" in owner_context
    assert "owner-only conversation" in owner_transcript
    assert "other-only conversation" not in owner_transcript
    assert "2024-01-01" not in owner_context
    assert "999" not in owner_context
    assert "2024-01-01" in other_context
    assert "verified-other-factor" in other_context
    assert "999" in other_context
    assert "other-only conversation" in other_transcript
    assert "owner-only conversation" not in other_transcript
    assert "2026-01-01" not in other_context
    assert "verified-owner-factor" not in other_context


def test_assistant_context_includes_only_owner_scoped_recommendation_progress(db_session):
    owner = User(
        full_name="Sustainability Owner", email="sustainability-owner@example.com",
        password_hash="hash", is_active=True,
    )
    other = User(
        full_name="Other Owner", email="sustainability-other@example.com",
        password_hash="hash", is_active=True,
    )
    db_session.add_all([owner, other])
    db_session.flush()
    recommendation_id = "synthetic-recommendation-owner-only"
    db_session.add_all([
        CarbonAssessment(
            user_id=owner.id,
            period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
            activity_data=[{"record_type": "personal_carbon_assessment", "recommendations": [{
                "id": recommendation_id, "title": "Consider LED lighting",
                "status": "not_started", "explanation": "LEDs are not currently used.",
                "trigger": "uses_led_lighting=no",
            }]}],
            domain_results={"capture_metadata": {"record_type": "personal_carbon_assessment"}},
            total_kg_co2=None, coverage_status="unavailable",
        ),
        CarbonAssessment(
            user_id=owner.id,
            period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
            activity_data=[{"record_type": "sustainability_recommendation_event", "recommendation_id": recommendation_id,
                            "update": {"status": "in_progress", "notes": "private note must not enter assistant context"}}],
            domain_results={"capture_metadata": {"record_type": "sustainability_recommendation_event"}},
            total_kg_co2=None, coverage_status="unavailable",
        ),
        CarbonAssessment(
            user_id=other.id,
            period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
            activity_data=[{"record_type": "personal_carbon_assessment", "recommendations": [{
                "id": "synthetic-other-recommendation", "title": "Other user's private recommendation",
                "status": "implemented", "explanation": "Private.", "trigger": "private",
            }]}],
            domain_results={"capture_metadata": {"record_type": "personal_carbon_assessment"}},
            total_kg_co2=None, coverage_status="unavailable",
        ),
    ])
    db_session.commit()

    context = _assessment_context(db_session, owner)
    assert context["recommendations"] == [{
        "title": "Consider LED lighting", "status": "in_progress",
        "explanation": "LEDs are not currently used.", "trigger": "uses_led_lighting=no",
    }]
    assert "private note must not enter assistant context" not in str(context)
    assert "Other user's private recommendation" not in str(context)


def test_assistant_context_includes_saved_activity_and_monthly_comparison_without_private_notes(db_session):
    owner = User(full_name="Data Owner", email="data-owner@example.com", password_hash="hash", is_active=True)
    other = User(full_name="Foreign Owner", email="foreign-owner@example.com", password_hash="hash", is_active=True)
    db_session.add_all([owner, other])
    db_session.flush()
    for user, quantity in ((owner, "15.5000"), (other, "999.0000")):
        db_session.add(CarbonAssessment(
            user_id=user.id,
            period_start=date(2026, 12, 1), period_end=date(2026, 12, 1),
            activity_data=[{"record_type": "environmental_activity_capture", "module": "water", "payload": {
                "category": "bathing", "quantity": quantity, "period_type": "daily",
            }}],
            domain_results={"capture_metadata": {"record_type": "environmental_activity_capture", "module": "water"}},
            total_kg_co2=None, coverage_status="unavailable",
        ))
    answers_by_month = (
        (date(2026, 12, 1), {"electricity": ("290", "kWh"), "transportation": ("59.9978", "passenger_km"), "water": ("120", "L"), "waste": ("50", "kg")}),
        (date(2027, 1, 1), {"electricity": ("200", "kWh"), "transportation": ("70", "vehicle_km"), "water": ("90", "L"), "waste": ("30", "kg")}),
    )
    for month, values in answers_by_month:
        answers = {
            category: {"status": "provided", "quantity": quantity, "unit": unit,
                       **({"activity_code": "public_bus" if unit == "passenger_km" else "personal_vehicle"} if category == "transportation" else {})}
            for category, (quantity, unit) in values.items()
        }
        db_session.add(CarbonAssessment(
            user_id=owner.id,
            period_start=month, period_end=month.replace(day=28),
            activity_data=[{"record_type": "sustainability_monthly_checkin", "payload": {
                "answers": answers, "recommendation_statuses": {}, "implementation_frequency": "often",
                "obstacles": "private obstacle text", "progress_notes": "private note text",
            }}],
            domain_results={"capture_metadata": {"record_type": "sustainability_monthly_checkin"}},
            total_kg_co2=None, coverage_status="unavailable",
        ))
    db_session.add(CarbonAssessment(
        user_id=owner.id,
        period_start=date(2027, 1, 14), period_end=date(2027, 1, 14),
        activity_data=[{"record_type": "environmental_activity_capture", "module": "transportation", "payload": {
            "answer": {
                "activity_code": "transportation.personal_road_vehicle_distance",
                "quantity": {"value": "42.5", "unit": "vehicle_km"},
                "answer_status": "provided",
                "private_note": "PRIVATE ACTIVITY NOTE",
            },
            "provenance_note": "PRIVATE PROVENANCE NOTE",
        }}],
        domain_results={"capture_metadata": {"record_type": "environmental_activity_capture", "module": "transportation"}},
        total_kg_co2=None, coverage_status="unavailable",
    ))
    db_session.commit()

    context = _assessment_context(db_session, owner)
    assert context["saved_environmental_activity"]["water"]["by_category"] == {"bathing": "15.5000"}
    assert context["latest_monthly_progress"]["answers"]["electricity"]["quantity"] == "200"
    assert context["latest_monthly_progress"]["obstacles"] == "private obstacle text"
    assert context["latest_monthly_progress"]["progress_notes"] == "private note text"
    assert context["monthly_comparison"]["categories"]["water"]["change"] == "-30"
    assert context["monthly_comparison"]["categories"]["transportation"]["status"] == "incomparable"
    assert {
        key: context["recent_activity_records"][0][key]
        for key in ("module", "quantity", "unit", "period_start", "period_end")
    } == {
        "module": "transportation", "quantity": "42.5", "unit": "vehicle_km",
        "period_start": "2027-01-14", "period_end": "2027-01-14",
    }
    serialized = str(context)
    assert "999.0000" not in serialized
    assert "PRIVATE ACTIVITY NOTE" not in serialized
    assert "PRIVATE PROVENANCE NOTE" not in serialized
    prompt_text = " ".join(message["content"] for message in _prompt_messages(db_session, owner, "summarize my activity"))
    assert "private obstacle text" not in prompt_text
    assert "private note text" not in prompt_text


def test_assistant_uses_latest_personal_assessment_for_footprint_context(db_session):
    owner = User(full_name="Latest Owner", email="latest-owner@example.com", password_hash="hash", is_active=True)
    db_session.add(owner)
    db_session.flush()
    db_session.add_all([
        CarbonAssessment(
            user_id=owner.id, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
            activity_data=[{"domain": "home_energy", "activity_key": "grid_electricity_kwh", "amount": "100", "unit": "kWh"}],
            domain_results={"home_energy": {"status": "calculated", "known_emissions_kg_co2": 1,
                "activities": [{"activity_key": "grid_electricity_kwh", "amount": "100", "unit": "kWh",
                    "status": "calculated", "emissions_kg_co2": "1.000000",
                    "factor": {"value": "0.01", "version": "old", "activity_unit": "kWh",
                        "emissions_unit": "kgCO2", "source_name": "Older verified source",
                        "methodology": "Recorded method", "valid_from": "2026-04-01", "valid_to": "2027-03-31"}}]}},
            total_kg_co2=None, coverage_status="partial", created_at=datetime(2026, 10, 31, tzinfo=timezone.utc),
        ),
        CarbonAssessment(
            user_id=owner.id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            activity_data=[{"record_type": "personal_carbon_assessment", "answers": {
                "electricity": {"status": "provided", "quantity": "250", "unit": "kWh"},
            }, "profile": {"general_location": "PRIVATE PROFILE LOCATION", "household_size": 30}}],
            domain_results={"capture_metadata": {"record_type": "personal_carbon_assessment"},
                "home_energy": {"status": "calculated", "known_emissions_kg_co2": 2.5,
                    "activities": [{"activity_key": "grid_electricity_kwh", "amount": "250", "unit": "kWh",
                        "status": "calculated", "emissions_kg_co2": 2.5,
                        "factor": {"value": "0.01", "version": "current", "emissions_unit": "kgCO2"}}]}},
            total_kg_co2=None, coverage_status="partial", created_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        ),
        CarbonAssessment(
            user_id=owner.id, period_start=date(2027, 2, 1), period_end=date(2027, 2, 28),
            activity_data=[{"record_type": "sustainability_monthly_checkin", "payload": {"answers": {
                "electricity": {"status": "provided", "quantity": "200", "unit": "kWh"},
                "transportation": {"status": "unknown"}, "water": {"status": "unknown"}, "waste": {"status": "unknown"},
            }, "recommendation_statuses": {}, "implementation_frequency": "unknown"}}],
            domain_results={"capture_metadata": {"record_type": "sustainability_monthly_checkin"}},
            total_kg_co2=None, coverage_status="unavailable", created_at=datetime(2027, 2, 28, tzinfo=timezone.utc),
        ),
    ])
    db_session.commit()

    context = _assessment_context(db_session, owner)
    assert context["latest_assessment"]["record_type"] == "personal_assessment"
    assert context["latest_assessment"]["known_emissions_kg_co2"] == "2.500000"
    assert context["latest_personal_assessment"]["answers"]["electricity"]["quantity"] == "250"
    assert context["latest_personal_assessment"]["period_start"] == "2026-11-01"
    assert any(
        item["period_start"] == "2026-10-01"
        and item["domains"]["home_energy"]["activities"][0]["emissions_kg_co2"] == "1.000000"
        for item in context["historical_calculation_assessments"]
    )
    assert context["latest_monthly_progress"]["answers"]["electricity"]["quantity"] == "200"
    assert context["latest_monthly_progress"]["month_start"] == "2027-02-01"
    assert context["latest_monthly_progress"]["obstacles"] is None
    assert context["latest_monthly_progress"]["progress_notes"] is None
    assert "PRIVATE PROFILE LOCATION" not in str(context)
