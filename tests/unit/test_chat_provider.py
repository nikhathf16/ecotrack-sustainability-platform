import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services.ai_provider import AIProviderUnavailable, DevelopmentMockProvider, OpenAICompatibleProvider


def test_openai_compatible_provider_sends_credentials_server_side(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "A generated answer"}}]}

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, headers, json):
            captured.update({"url": url, "headers": headers, "payload": json})
            return FakeResponse()

    monkeypatch.setattr("app.services.ai_provider.httpx.AsyncClient", FakeAsyncClient)
    settings = Settings(
        _env_file=None,
        database_url="sqlite://",
        ai_provider="openai_compatible",
        ai_api_key="unit-test-key",
        ai_base_url="https://provider.example/v1",
        ai_model="unit-test-model",
    )

    result = asyncio.run(
        OpenAICompatibleProvider(settings).complete([{"role": "user", "content": "Hello"}])
    )

    assert result == "A generated answer"
    assert captured["url"] == "https://provider.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer unit-test-key"
    assert captured["payload"]["model"] == "unit-test-model"
    assert captured["payload"]["messages"] == [{"role": "user", "content": "Hello"}]
    assert "tools" not in captured["payload"]
    assert "unit-test-key" not in result


def test_real_provider_requires_api_key():
    with pytest.raises(ValidationError, match="AI_API_KEY is required"):
        Settings(
            _env_file=None,
            database_url="sqlite://",
            ai_provider="openai_compatible",
            ai_api_key="",
        )


def test_development_mock_gives_owner_contextual_answers_without_claiming_savings():
    context = {
        "latest_assessment": {
            "period_start": "2027-01-01", "coverage_status": "partial",
            "known_emissions_kg_co2": "2.400000", "total_kg_co2": None,
            "domains": {"home_energy": {"known_emissions_kg_co2": 2.4, "activities": [
                {"activity_key": "grid_electricity_kwh", "amount": "200", "unit": "kWh", "status": "calculated"},
            ]}},
            "verified_factors": [{"source_name": "Synthetic verified source", "version": "v1", "activity_unit": "kWh",
                                  "emissions_unit": "kgCO2", "valid_from": "2026-04-01", "valid_to": "2027-03-31"}],
        },
        "saved_environmental_activity": {
            "transportation": {"by_activity": [{"quantity": "70", "unit": "vehicle_km", "activity_code": "road_vehicle"}]},
            "water": {"aggregation_status": "available", "total_litres": "90"},
            "waste": {"total_kg": "30", "recycled_kg": "5"},
        },
        "monthly_comparison": {"status": "compared", "previous_month": "2026-12-01", "current_month": "2027-01-01",
                               "categories": {"water": {"status": "compared", "direction": "lower_activity", "change": "-30", "unit": "L"},
                                              "transportation": {"status": "incomparable"}}},
        "recommendations": [{"title": "Separate waste", "status": "implemented"}],
    }
    provider = DevelopmentMockProvider()

    async def answer(question):
        return await provider.complete([
            {"role": "system", "content": f"Rules. Owner-scoped saved context for this user: {json.dumps(context)}"},
            {"role": "user", "content": question},
        ])

    footprint = asyncio.run(answer("What is my carbon footprint?"))
    assert "2.400000 kg CO2" in footprint
    assert "not a complete personal footprint" in footprint
    assert "CO2e" not in footprint
    water = asyncio.run(answer("How can I reduce water consumption?"))
    assert "90 L" in water and "emissions remain unavailable" in water
    electricity = asyncio.run(answer("How can I reduce my electricity consumption?"))
    assert "200 kWh" in electricity and "does not estimate savings or emissions reductions" in electricity
    method = asyncio.run(answer("How are my emissions calculated?"))
    assert "Synthetic verified source" in method and "valid 2026-04-01 through 2027-03-31" in method
    contributor = asyncio.run(answer("Which category contributes the most?"))
    assert "only category with quantified emissions" in contributor
    transport = asyncio.run(answer("How can I reduce transport emissions?"))
    assert "70 vehicle_km" in transport and "no fuel efficiency" in transport
    monthly = asyncio.run(answer("How has my activity changed between months?"))
    assert "2026-12-01" in monthly and "-30 L" in monthly and "incomparable" in monthly
    recommendations = asyncio.run(answer("Which recommendations have I implemented?"))
    assert "Separate waste (implemented)" in recommendations
    assert "no emissions benefit is estimated" in recommendations
    next_step = asyncio.run(answer("What should I improve next month?"))
    assert "Separate waste (implemented)" in next_step


def test_mock_environmental_summary_uses_period_scoped_measurements_and_three_grounded_recommendations():
    context = {
        "latest_personal_assessment": {
            "period_start": "2026-11-01", "period_end": "2026-11-30", "coverage_status": "partial",
            "known_emissions_kg_co2": "167.500000", "total_kg_co2": None,
            "answers": {
                "electricity": {"status": "provided", "quantity": "250.0000", "unit": "kWh"},
                "transportation": {"status": "provided", "quantity": "60", "unit": "vehicle_km", "activity_code": "road_vehicle"},
                "water": {"status": "provided", "quantity": "120", "unit": "L"},
                "waste": {"status": "provided", "quantity": "50", "unit": "kg"},
            },
            "domains": {
                "home_energy": {"status": "calculated", "activities": [{
                    "activity_key": "grid_electricity_kwh", "amount": "250", "unit": "kWh",
                    "status": "calculated", "emissions_kg_co2": "167.5",
                    "factor": {
                        "version": "factor-v1", "source_name": "Test source",
                        "methodology": "Test calculation method", "activity_unit": "kWh",
                        "emissions_unit": "kgCO2", "valid_from": "2026-04-01", "valid_to": "2027-03-31",
                    },
                }]},
                "transport": {"status": "unavailable", "activities": []},
                "water": {"status": "unavailable", "activities": []},
                "waste": {"status": "unavailable", "activities": []},
            },
        },
        "latest_monthly_progress": {
            "month_start": "2027-02-01",
            "answers": {"electricity": {"status": "provided", "quantity": "200", "unit": "kWh"}},
        },
        "recent_activity_records": [
            {"module": "water", "quantity": "90", "unit": "L", "category": "bathing", "period_start": "2027-01-01", "period_end": "2027-01-31"},
            {"module": "waste", "quantity": "30", "unit": "kg", "category": "paper", "treatment": "recycled", "period_start": "2027-01-04", "period_end": "2027-01-04"},
        ],
    }
    messages = [
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "Based on my saved assessments and activity records, summarize my environmental impact. Show calculated emissions separately from unavailable emissions. Give me three practical recommendations."},
    ]
    provider = DevelopmentMockProvider()
    result = asyncio.run(provider.complete(messages))

    assert provider.mode == "mock"
    assert result.startswith("[Development mock - not AI-generated]")
    for expected in (
        "250.0000 kWh", "60 vehicle_km", "120 L", "50 kg",
        "2026-11-01 to 2026-11-30", "90 L (bathing); period 2027-01-01 to 2027-01-31",
        "167.5 kg CO2", "factor-v1 from Test source", "kg CO2, not CO2e",
        "Unavailable calculations for measured categories: transportation, water, waste",
    ):
        assert expected in result
    assert "Separate monthly check-in (not a personal assessment): Electricity 200 kWh; month 2027-02-01" in result
    assert "Electricity: 200 kWh; assessment period" not in result
    assert "0 kg CO2" not in result
    recommendations = result.split("Three practical recommendations based on saved measurements:\n", 1)[1]
    numbered = [line for line in recommendations.splitlines() if line[:1].isdigit() and line[1:3] == ". "]
    assert len(numbered) == 3
    assert all("savings" not in line.lower() and "reductions" not in line.lower() for line in numbered)


def test_mock_summary_does_not_present_calculation_without_factor_provenance():
    context = {
        "latest_personal_assessment": {
            "period_start": "2026-11-01", "period_end": "2026-11-30",
            "coverage_status": "partial", "known_emissions_kg_co2": "0",
            "answers": {"electricity": {"status": "provided", "quantity": "250", "unit": "kWh"}},
            "domains": {"home_energy": {"status": "calculated", "activities": [{
                "amount": "250", "unit": "kWh", "status": "calculated",
                "emissions_kg_co2": "0", "factor": {"version": "unverified-only"},
            }]}},
        },
    }
    messages = [
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "Summarize my environmental impact"},
    ]

    result = asyncio.run(DevelopmentMockProvider().complete(messages))

    assert "250 kWh" in result
    assert "0 kg CO2" not in result
    assert "Calculation evidence is incomplete for: electricity" in result
    assert "Complete footprint total: unavailable" in result


@pytest.mark.parametrize("question", [
    "How to reduce electricity consumption?",
    "How can I reduce electricity consumption based on my latest personal assessment?",
])
def test_mock_electricity_advice_uses_latest_personal_assessment_not_monthly_checkin(question):
    context = {
        "latest_personal_assessment": {
            "period_start": "2026-06-01", "period_end": "2026-06-30",
            "answers": {"electricity": {"status": "provided", "quantity": "250", "unit": "kWh"}},
        },
        "latest_monthly_progress": {
            "month_start": "2026-02-01",
            "answers": {"electricity": {"status": "provided", "quantity": "200", "unit": "kWh"}},
        },
    }
    messages = [
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": question},
    ]
    result = asyncio.run(DevelopmentMockProvider().complete(messages))
    assert "250 kWh" in result and "2026-06-01 to 2026-06-30" in result
    assert "200 kWh" not in result
    for advice in ("AC use", "unused appliances", "standby power", "efficient appliance settings"):
        assert advice in result
    assert "does not estimate savings or emissions reductions" in result


def test_mock_summary_separates_historical_emissions_from_latest_unavailable_assessment():
    context = {
        "latest_personal_assessment": {
            "record_type": "personal_assessment",
            "period_start": "2026-06-01", "period_end": "2026-06-30",
            "coverage_status": "partial", "known_emissions_kg_co2": None, "total_kg_co2": None,
            "answers": {
                "electricity": {"status": "provided", "quantity": "250", "unit": "kWh"},
                "transportation": {"status": "unknown"}, "water": {"status": "unknown"}, "waste": {"status": "unknown"},
            },
            "domains": {
                "home_energy": {"status": "unavailable", "activities": [{
                    "activity_key": "grid_electricity_kwh", "amount": "250", "unit": "kWh",
                    "status": "unavailable", "emissions_kg_co2": None, "factor": None,
                }]},
                "transport": {"status": "unknown", "activities": []},
                "water": {"status": "unknown", "activities": []},
                "waste": {"status": "unknown", "activities": []},
            },
        },
        "historical_calculation_assessments": [{
            "record_type": "carbon_api_v1", "period_start": "2026-02-01", "period_end": "2026-02-28",
            "domains": {"home_energy": {"activities": [{
                "activity_key": "grid_electricity_kwh", "amount": "200", "unit": "kWh",
                "status": "calculated", "emissions_kg_co2": "135.019737",
                "factor": {
                    "version": "historical-v1", "source_name": "Historical verified source",
                    "methodology": "Recorded method", "activity_unit": "kWh", "emissions_unit": "kgCO2",
                    "valid_from": "2025-04-01", "valid_to": "2026-03-31",
                },
            }]}},
        }],
    }
    messages = [
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "Summarize my environmental impact"},
    ]

    result = asyncio.run(DevelopmentMockProvider().complete(messages))

    assert "Historical calculated emissions" in result
    assert "135.019737 kg CO2 (not CO2e)" in result
    assert "2026-02-01 to 2026-02-28" in result
    assert "Latest personal assessment has no calculated emissions for: electricity" in result
    assert "Complete footprint total: unavailable" in result
    assert "135.019737 kg CO2; period 2026-06-01" not in result
    recommendations = result.split("Three practical recommendations based on saved measurements:\n", 1)[1]
    assert sum(line[:1].isdigit() and line[1:3] == ". " for line in recommendations.splitlines()) == 3


def test_mock_main_emissions_sources_lists_saved_category_results_without_ranking_or_merging():
    context = {
        "latest_personal_assessment": {
            "period_start": "2025-11-01", "period_end": "2025-11-30", "coverage_status": "partial",
            "total_kg_co2": None,
            "answers": {
                "electricity": {"status": "provided", "quantity": "168.774671", "unit": "kWh"},
                "transportation": {"status": "provided", "quantity": "78", "unit": "vehicle_km"},
                "water": {"status": "provided", "quantity": "154", "unit": "L"},
                "waste": {"status": "provided", "quantity": "54", "unit": "kg"},
            },
            "domains": {
                "home_energy": {"status": "calculated", "activities": [{
                    "status": "calculated", "amount": "168.774671", "unit": "kWh",
                    "emissions_kg_co2": "168.774671",
                    "factor": {"version": "CEA-v22", "source_name": "Central Electricity Authority",
                        "methodology": "Grid generation operational CO2", "activity_unit": "kWh",
                        "emissions_unit": "kgCO2", "valid_from": "2025-04-01", "valid_to": "2026-03-31"},
                }]},
                "transport": {"status": "estimated", "emissions": "4.595292", "emissions_unit": "kgCO2e",
                    "accounting_boundary": "road_fuel_well_to_wheel", "period_start": "2025-11-01", "period_end": "2025-11-30",
                    "activities": [{"status": "estimated", "amount": "78", "unit": "vehicle_km",
                        "emissions": "4.595292", "emissions_unit": "kgCO2e", "estimated_fuel_litres": "1.560000",
                        "fuel_efficiency_km_per_litre": "50", "fuel_efficiency_status": "user_supplied",
                        "factor": {"source_name": "Smart Freight Centre India", "source_version": "V1.0-May-2025",
                            "version": "sfc-petrol-v1", "methodology": "Published petrol WTW factor", "emissions_unit": "kgCO2e",
                            "application_period_policy": "Configured post-publication use policy."}}]},
                "water": {"status": "estimated", "emissions": "0.204811", "emissions_unit": "kgCO2",
                    "accounting_boundary": "water_system_operational_electricity_historical_proxy",
                    "period_start": "2025-11-01", "period_end": "2025-11-30", "activities": [{
                        "status": "estimated", "amount": "154", "unit": "L", "emissions": "0.204811", "emissions_unit": "kgCO2",
                        "water_energy_proxy_kwh": "0.303380", "accounting_boundary": "water_system_operational_electricity_historical_proxy",
                        "factor": {"water_source_name": "Bengaluru 2016/17 water-system study",
                            "water_reference_period": "2016/17 Bengaluru study, not current supplier performance",
                            "methodology": "Measured volume times historical energy intensity",
                            "accounting_boundary": "water_system_operational_electricity_historical_proxy",
                            "grid_factor": {"source_name": "Central Electricity Authority", "version": "CEA-v22"}},
                    }]},
                "waste": {"status": "estimated", "emissions": "1.652800", "emissions_unit": "kgCO2e",
                    "coverage_status": "partial", "accounting_boundary": "waste_composting_direct_process_ghg",
                    "period_start": "2025-11-01", "period_end": "2025-11-30", "activities": [{
                        "status": "estimated", "amount": "54", "unit": "kg", "emissions": "1.652800", "emissions_unit": "kgCO2e",
                        "calculated_quantity_kg": "10", "unquantified_quantity_kg": "44",
                        "material_treatment_results": [{"material": "plastic", "quantity_kg": "3", "treatment": "recycling", "status": "unavailable"}],
                        "factor": {"source_name": "IPCC compost method", "version": "IPCC-2006-AR6",
                            "methodology": "Direct compost process emissions", "assumption": "Global default; not site-specific."},
                    }]},
            },
        },
    }
    messages = [
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "What are my main sources of emissions?"},
    ]

    result = asyncio.run(DevelopmentMockProvider().complete(messages))

    assert result.startswith("[Development mock - not AI-generated]")
    for expected in (
        "2025-11-01 to 2025-11-30", "Electricity: 168.774671 kg CO2 (calculated)",
        "factor CEA-v22 from Central Electricity Authority", "Transportation: 4.595292 kg CO2e (estimated)",
        "estimated fuel use 1.560000 L", "user-supplied mileage 50 km/L", "Smart Freight Centre India",
        "Water: 0.204811 kg CO2 (estimated) — historical water proxy estimate", "historical proxy energy 0.303380 kWh",
        "Bengaluru 2016/17 water-system study", "Waste: 1.652800 kg CO2e (estimated)",
        "based on 10 kg of explicitly supported waste treatment", "44 kg remains unquantified",
        "unquantified entries: 3 kg plastic with recycling treatment", "Complete footprint total: unavailable",
        "not ranked or added together", "not a complete footprint",
    ):
        assert expected in result
    assert "largest category" not in result.lower()
    assert "Combined total:" not in result
    assert "Three practical recommendations" not in result


def test_mock_emissions_sources_explains_unavailable_and_missing_data_without_zero_filling():
    context = {
        "latest_personal_assessment": {
            "period_start": "2026-04-01", "period_end": "2026-04-30", "coverage_status": "partial",
            "answers": {
                "electricity": {"status": "unknown"},
                "transportation": {"status": "provided", "quantity": "78", "unit": "vehicle_km"},
                "water": {"status": "provided", "quantity": "154", "unit": "L"},
                "waste": {"status": "provided", "quantity": "54", "unit": "kg"},
            },
            "domains": {
                "home_energy": {"status": "unknown", "activities": []},
                "transport": {"status": "unavailable", "reason": "no_fuel_factor_valid_for_selected_period", "activities": []},
                "water": {"status": "unavailable", "reason": "water_system_boundary_not_selected_or_not_supported", "activities": []},
                "waste": {"status": "unavailable", "reason": "no_supported_waste_category_treatment_method", "activities": []},
            },
        },
    }
    result = asyncio.run(DevelopmentMockProvider().complete([
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "What are my main sources of emissions?"},
    ]))
    assert "Electricity: emissions unavailable because the measurement is unknown" in result
    assert "Transportation: emissions unavailable — no configured fuel factor is eligible for this reporting period." in result
    assert "Water: emissions unavailable — a supported water-system boundary was not selected." in result
    assert "Waste: emissions unavailable — no supported emissions method is configured for the recorded waste treatment." in result
    assert "Complete footprint total: unavailable" in result
    assert "unavailable values are not zero" in result
    assert "0 kg CO2" not in result


def test_mock_environmental_progress_summarizes_latest_checkin_and_recommendation_statuses_without_faking_trends():
    context = {
        "latest_monthly_progress": {
            "month_start": "2027-01-01",
            "answers": {
                "electricity": {"status": "provided", "quantity": "200", "unit": "kWh"},
                "transportation": {"status": "provided", "quantity": "70", "unit": "vehicle_km", "activity_code": "personal_road_vehicle"},
                "water": {"status": "unknown"},
                "waste": {"status": "provided", "quantity": "30", "unit": "kg"},
            },
        },
        "monthly_comparison": {"status": "not_enough_data"},
        "recommendations": [
            {"title": "Review electricity use", "status": "in_progress", "explanation": "January reading was saved."},
            {"title": "Separate waste by material", "status": "implemented", "explanation": "User recorded completion."},
        ],
    }
    result = asyncio.run(DevelopmentMockProvider().complete([
        {"role": "system", "content": f"Owner-scoped saved context for this user: {json.dumps(context)}"},
        {"role": "user", "content": "Summarize my environmental progress"},
    ]))
    assert "Latest saved monthly check-in: 2027-01-01" in result
    assert "Electricity: 200 kWh; check-in month 2027-01-01" in result
    assert "Transportation: 70 vehicle_km (personal_road_vehicle)" in result
    assert "Water: recorded as unknown" in result and "not treated as zero" in result
    assert "Waste: 30 kg" in result
    assert "Review electricity use: in progress" in result
    assert "Separate waste by material: implemented" in result
    assert "Month-to-month trends cannot yet be established" in result
    assert "No carbon reductions or savings are inferred" in result


def test_mock_environmental_progress_without_saved_records_reports_empty_state():
    result = asyncio.run(DevelopmentMockProvider().complete([
        {"role": "system", "content": "Owner-scoped saved context for this user: {}"},
        {"role": "user", "content": "Summarize my environmental progress"},
    ]))
    assert "No saved monthly check-in or personal assessment" in result
    assert "No saved recommendations" in result
    assert "Month-to-month trends cannot yet be established" in result
    assert "0 kg" not in result


@pytest.mark.parametrize("base_url", ["http://provider.example/v1", "https://"])
def test_real_provider_rejects_invalid_or_insecure_base_url(base_url):
    with pytest.raises(ValidationError, match="AI_BASE_URL must use HTTPS"):
        Settings(
            _env_file=None,
            database_url="sqlite://",
            ai_provider="openai_compatible",
            ai_api_key="unit-test-key",
            ai_base_url=base_url,
        )


@pytest.mark.parametrize(
    "failure",
    ["timeout", "unauthorized", "rate_limited", "malformed", "empty"],
)
def test_real_provider_normalizes_upstream_failures(monkeypatch, failure):
    class FakeResponse:
        def __init__(self, request):
            self.request = request
            self.status_code = 401 if failure == "unauthorized" else 429

        def raise_for_status(self):
            if failure in {"unauthorized", "rate_limited"}:
                response = httpx.Response(self.status_code, request=self.request)
                raise httpx.HTTPStatusError(
                    "simulated provider response",
                    request=self.request,
                    response=response,
                )

        def json(self):
            if failure == "malformed":
                return {"unexpected": True}
            if failure == "empty":
                return {"choices": [{"message": {"content": " "}}]}
            return {"choices": [{"message": {"content": "answer"}}]}

    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, headers, json):
            request = httpx.Request("POST", url)
            if failure == "timeout":
                raise httpx.ReadTimeout("simulated timeout", request=request)
            return FakeResponse(request)

    monkeypatch.setattr("app.services.ai_provider.httpx.AsyncClient", FakeAsyncClient)
    settings = Settings(
        _env_file=None,
        database_url="sqlite://",
        ai_provider="openai_compatible",
        ai_api_key="unit-test-key",
        ai_base_url="https://provider.example/v1",
        ai_model="unit-test-model",
    )

    with pytest.raises(AIProviderUnavailable):
        asyncio.run(
            OpenAICompatibleProvider(settings).complete(
                [{"role": "user", "content": "Hello"}]
            )
        )
