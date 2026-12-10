from datetime import date
import pytest
from pydantic import ValidationError

from app.schemas.sustainability import AssessmentAnswers
from app.services.sustainability_service import _waste_estimate


def _waste_answer(waste: dict):
    answers = AssessmentAnswers.model_validate({
        "electricity": {"status": "unknown"},
        "transportation": {"status": "unknown"},
        "water": {"status": "unknown"},
        "waste": waste,
    })
    return answers.waste


def test_material_treatments_estimate_only_explicit_composted_organic_mass():
    answer = _waste_answer({
        "status": "provided", "quantity": "10", "unit": "kg",
        "waste_material_treatments": [
            {"material": "organic_wet", "quantity_kg": "4", "treatment": "composting"},
            {"material": "paper_cardboard", "quantity_kg": "2", "treatment": "recycling"},
            {"material": "plastic", "quantity_kg": "1", "treatment": "landfill"},
            {"material": "glass", "quantity_kg": "1", "treatment": "incineration"},
            {"material": "metal", "quantity_kg": "1", "treatment": "unknown"},
        ],
    })

    result = _waste_estimate(date(2025, 9, 1), date(2025, 9, 30), answer)
    activity = result["activities"][0]

    assert result["status"] == "estimated"
    assert result["emissions"] == "0.661120"
    assert result["metric"] == "co2e"
    assert activity["calculated_quantity_kg"] == "4"
    assert activity["unquantified_quantity_kg"] == "6"
    assert activity["unallocated_material_kg"] == "1"
    assert activity["coverage_status"] == "partial"
    assert activity["factor"]["source_name"].startswith("2006 IPCC Guidelines")
    assert activity["factor"]["valid_from"] is None
    assert activity["factor"]["valid_to"] is None
    assert activity["factor"]["source_publication_year"] == "2006"
    assert activity["factor"]["corrigendum_publication_date"] == "2015-07"
    assert activity["factor"]["gwp_errata_publication_date"] == "2025-10-07"
    details = {row["material"]: row for row in activity["material_treatment_results"]}
    assert details["paper_cardboard"]["reason"] == "no_documented_household_recycling_process_factor_or_boundary"
    assert details["plastic"]["reason"] == "landfill_method_requires_site_and_historical_waste_stream_data"
    assert details["glass"]["reason"] == "incineration_method_requires_facility_specific_process_and_gas_inputs"
    assert details["metal"]["reason"] == "waste_treatment_not_recorded"


def test_unsupported_material_treatments_are_unavailable_not_zero():
    answer = _waste_answer({
        "status": "provided", "quantity": "3", "unit": "kg",
        "waste_material_treatments": [
            {"material": "plastic", "quantity_kg": "2", "treatment": "recycling"},
        ],
    })

    result = _waste_estimate(date(2025, 9, 1), date(2025, 9, 30), answer)
    assert result["status"] == "unavailable"
    assert result["emissions"] is None
    assert result["activities"][0]["unallocated_material_kg"] == "1"


@pytest.mark.parametrize("entries", [
    [{"material": "paper_cardboard", "quantity_kg": "3", "treatment": "recycling"}],
])
def test_material_treatment_mass_cannot_exceed_measured_waste(entries):
    with pytest.raises(ValidationError, match="cannot exceed the measured total"):
        _waste_answer({
            "status": "provided", "quantity": "2", "unit": "kg",
            "waste_material_treatments": entries,
        })


def test_composting_is_rejected_for_nonorganic_materials():
    with pytest.raises(ValidationError, match="only supported for explicitly measured organic/wet waste"):
        _waste_answer({
            "status": "provided", "quantity": "1", "unit": "kg",
            "waste_material_treatments": [
                {"material": "plastic", "quantity_kg": "1", "treatment": "composting"},
            ],
        })
