from datetime import date

from app.services.sustainability_service import _calculation_summary


PERIOD = {"period_start": "2025-09-01", "period_end": "2025-09-30"}
GRID_FACTOR = {
    "source_name": "CEA test factor",
    "source_version": "test-v1",
    "source_url": "https://example.invalid/cea",
    "version": "test-v1",
    "value": "0.5",
    "activity_unit": "kWh",
    "emissions_unit": "kgCO2",
    "geography": "India",
    "valid_from": "2025-01-01",
    "valid_to": "2025-12-31",
    "methodology": "Synthetic test factor",
}


def _results(*, electricity="10", transportation="2", water="3", waste="4", water_boundary="water_system_operational_electricity_historical_proxy"):
    return {
        "home_energy": {"status": "calculated", "activities": [{
            "status": "calculated", "emissions_kg_co2": electricity, "factor": GRID_FACTOR,
        }]},
        "transport": {"status": "estimated", "metric": "co2e", "emissions": transportation,
                       "emissions_unit": "kgCO2e", **PERIOD, "accounting_boundary": "road_fuel_well_to_wheel",
                       "activities": [{"factor": {"source_name": "Fuel source"}}]},
        "water": {"status": "estimated", "metric": "co2", "emissions": water,
                  "emissions_unit": "kgCO2", **PERIOD, "accounting_boundary": water_boundary,
                  "activities": [{"factor": {"grid_factor": GRID_FACTOR}}]},
        "waste": {"status": "estimated", "metric": "co2e", "emissions": waste,
                  "emissions_unit": "kgCO2e", **PERIOD,
                  "accounting_boundary": "waste_composting_direct_process_ghg",
                  "activities": [{"factor": {"source_name": "Waste source"}}]},
    }


def _summary(results):
    return _calculation_summary(results, date(2025, 9, 1), date(2025, 9, 30))


def test_indicative_aggregate_reports_all_four_saved_values_without_changing_strict_gate():
    summary = _summary(_results())
    indicative = summary["indicative_known_emissions_aggregate"]

    assert indicative["status"] == "all_categories_reported"
    assert indicative["value"] == "19.000000"
    assert indicative["unit"] == "mixed_kg_CO2_and_kg_CO2e"
    assert indicative["included_categories"] == ["electricity", "transportation", "water", "waste"]
    assert indicative["excluded_categories"] == []
    assert summary["complete_four_category_total"]["status"] == "unavailable"
    assert "not standardized kgCO2e" in indicative["basis"]
    water = next(item for item in indicative["category_contributions"] if item["category"] == "water")
    assert water["disclosure"].startswith("Historical Bengaluru 2016/17 water-energy proxy")


def test_indicative_aggregate_excludes_one_unavailable_category_and_keeps_strict_total_unavailable():
    results = _results()
    results["waste"] = {"status": "unavailable", "reason": "no_supported_waste_category_treatment_method",
                        "activities": [{"reason": "no_supported_waste_category_treatment_method"}]}
    indicative = _summary(results)["indicative_known_emissions_aggregate"]

    assert indicative["status"] == "partial"
    assert indicative["value"] == "15.000000"
    assert indicative["included_categories"] == ["electricity", "transportation", "water"]
    assert indicative["excluded_categories"] == [{
        "category": "waste", "reason": "no_supported_waste_category_treatment_method",
    }]


def test_indicative_aggregate_excludes_multiple_categories_and_never_fills_null_with_zero():
    results = _results(transportation=None, water=None, waste=None)
    results["transport"]["emissions"] = None
    results["water"]["emissions"] = None
    results["waste"]["emissions"] = None
    indicative = _summary(results)["indicative_known_emissions_aggregate"]

    assert indicative["value"] == "10.000000"
    assert indicative["included_categories"] == ["electricity"]
    assert {item["category"] for item in indicative["excluded_categories"]} == {
        "transportation", "water", "waste",
    }
    assert all(item["reason"] == "calculated_value_missing_or_invalid" for item in indicative["excluded_categories"])


def test_indicative_aggregate_does_not_mix_results_from_a_different_reporting_period():
    results = _results()
    results["transport"]["period_start"] = "2025-08-01"
    indicative = _summary(results)["indicative_known_emissions_aggregate"]

    assert indicative["value"] == "17.000000"
    assert "transportation" not in indicative["included_categories"]
    assert {item["category"]: item["reason"] for item in indicative["excluded_categories"]}["transportation"] == "reporting_period_differs_from_assessment"


def test_september_2025_indicative_aggregate_preserves_mixed_metrics_and_compatible_subtotal():
    results = _results(electricity="172.150164", transportation="3.780315", water="2.050774", waste=None)
    results["transport"]["emissions_unit"] = "kgCO2e"
    results["water"]["emissions_unit"] = "kgCO2"
    results["waste"] = {"status": "unavailable", "reason": "no_supported_waste_category_treatment_method",
                        "activities": [{"reason": "no_supported_waste_category_treatment_method"}]}
    summary = _summary(results)
    indicative = summary["indicative_known_emissions_aggregate"]

    assert indicative["value"] == "177.981253"
    assert indicative["unit"] == "mixed_kg_CO2_and_kg_CO2e"
    assert indicative["status"] == "partial"
    assert indicative["included_categories"] == ["electricity", "transportation", "water"]
    assert indicative["excluded_categories"] == [{
        "category": "waste", "reason": "no_supported_waste_category_treatment_method",
    }]
    assert summary["partial_total"]["value"] == "174.200938"
    assert summary["partial_total"]["unit"] == "kgCO2"
    assert summary["complete_four_category_total"]["status"] == "unavailable"
