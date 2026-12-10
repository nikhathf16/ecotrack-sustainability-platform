from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.environmental_contract.contract import (
    ACTIVITY_CATALOG,
    ACTIVITY_CATALOG_VERSION,
    ACTIVE_COVERAGE_SCOPE,
    CONTRACT_VERSION,
    INSTRUMENT_VERSION,
    ActivityAnswer,
    ActivityCode,
    ActivityResult,
    ActivityUnit,
    AnswerStatus,
    CalculationStatus,
    DisposalPathway,
    EnvironmentalAssessment,
    EnvironmentalModule,
    MeasurementQuality,
    ResultMetric,
    ResultUnit,
    ACTIVE_TRANSPORTATION_COVERAGE_SCOPE,
    TRANSPORT_ACTIVITY_CATALOG_VERSION,
    TRANSPORT_INSTRUMENT_VERSION,
    TRANSPORTATION_ACTIVITY_CATALOG,
    ChargingElectricityInclusion,
    HybridClassification,
    PublicTransportService,
    RoadFuelType,
    RoadVehicleType,
    TransportationActivityAnswer,
    TransportationActivityCode,
    TransportationActivityResult,
    TransportationQuestionnaire,
    VehiclePowertrain,
    calculate_coverage,
    calculate_transportation_coverage,
    result_without_approved_factor,
    transportation_result_not_calculated,
)


def provided(code, value="1", unit=None, pathway=None):
    definition = ACTIVITY_CATALOG[code]
    payload = {
        "activity_code": code,
        "answer_status": AnswerStatus.PROVIDED,
        "quantity": {"value": value, "unit": unit or definition.allowed_units[0]},
        "measurement_quality": MeasurementQuality.USER_ESTIMATE,
    }
    if pathway is not None:
        payload["pathway"] = pathway
    elif definition.pathway_required:
        payload["pathway"] = definition.allowed_pathways[0]
    return ActivityAnswer(**payload)


def test_eight_modules_and_activity_codes_are_explicit():
    assert len(EnvironmentalModule) == 8
    assert len(ACTIVITY_CATALOG) == len(ActivityCode)
    assert {definition.module for definition in ACTIVITY_CATALOG.values()} == set(EnvironmentalModule)
    assert all(not definition.approved_calculation_method for definition in ACTIVITY_CATALOG.values())


def test_contract_versions_are_explicit_and_owner_scope_is_individual_only():
    assessment = EnvironmentalAssessment(
        reporting_period={"start": "2026-01-01", "end": "2026-12-31"},
        answers=[provided(ActivityCode.ENERGY_ELECTRICITY)],
    )
    assert assessment.contract_version == CONTRACT_VERSION
    assert assessment.instrument_version == INSTRUMENT_VERSION
    assert assessment.activity_catalog_version == "ecotrack-activity-catalog.1"
    assert assessment.coverage_scope_version == ACTIVE_COVERAGE_SCOPE.version
    assert assessment.owner.type == "individual"
    with pytest.raises(ValidationError):
        EnvironmentalAssessment(
            reporting_period={"start": "2026-01-01", "end": "2026-12-31"},
            answers=[provided(ActivityCode.ENERGY_ELECTRICITY)],
            owner={"type": "individual", "user_id": "client-controlled"},
        )


def test_valid_activity_code_and_activity_unit_are_accepted():
    answer = provided(ActivityCode.ENERGY_ELECTRICITY, "5.25", ActivityUnit.KWH)
    assert answer.quantity.value == Decimal("5.25")


def test_every_catalog_activity_accepts_an_allowed_unit_and_required_pathway():
    for code, definition in ACTIVITY_CATALOG.items():
        answer = provided(code, unit=definition.allowed_units[0])
        assert answer.activity_code == code
        if definition.pathway_required:
            assert answer.pathway in definition.allowed_pathways


def test_unknown_activity_code_and_invalid_unit_are_rejected():
    with pytest.raises(ValidationError):
        ActivityAnswer(
            activity_code="energy.magic_power",
            answer_status="provided",
            quantity={"value": "2", "unit": "kWh"},
            measurement_quality="user_estimate",
        )
    with pytest.raises(ValidationError, match="unit is not allowed"):
        provided(ActivityCode.ENERGY_ELECTRICITY, unit=ActivityUnit.LITRE)


def test_negative_quantity_is_rejected_and_zero_is_a_provided_quantity():
    with pytest.raises(ValidationError):
        provided(ActivityCode.ENERGY_ELECTRICITY, "-0.1")
    zero = provided(ActivityCode.ENERGY_ELECTRICITY, "0")
    assert zero.answer_status == AnswerStatus.PROVIDED
    assert zero.quantity.value == Decimal("0")


@pytest.mark.parametrize(
    "status",
    [AnswerStatus.UNKNOWN, AnswerStatus.SKIPPED, AnswerStatus.NOT_APPLICABLE, AnswerStatus.NOT_MEASURED],
)
def test_nonprovided_answers_remain_distinct_and_have_no_zero_quantity(status):
    answer = ActivityAnswer(activity_code=ActivityCode.ENERGY_ELECTRICITY, answer_status=status)
    assert answer.answer_status == status
    assert answer.quantity is None


def test_pathway_is_required_and_controlled_when_definition_requires_it():
    with pytest.raises(ValidationError, match="requires a disposal or treatment pathway"):
        ActivityAnswer(
            activity_code=ActivityCode.PACKAGING_PLASTIC,
            answer_status="provided",
            quantity={"value": "2", "unit": "kg"},
            measurement_quality="direct_measurement",
        )
    with pytest.raises(ValidationError, match="pathway is not allowed"):
        provided(
            ActivityCode.PACKAGING_PLASTIC,
            pathway=DisposalPathway.HOME_COMPOST,
        )


def test_missing_approved_factor_is_unavailable_without_emissions_value():
    result = result_without_approved_factor(ActivityCode.ENERGY_ELECTRICITY)
    assert result.status == CalculationStatus.UNAVAILABLE
    assert result.value is None
    assert result.factor_snapshot is None
    assert result.reason == "no_approved_factor_or_method"
    with pytest.raises(ValidationError, match="no approved calculation method"):
        ActivityResult(
            activity_code=ActivityCode.FOOD_DISCARDED,
            status="calculated",
            metric="co2e",
            value="0",
            unit="kgCO2e",
            factor_snapshot={"factor_code": "invented"},
        )


def test_metrics_are_typed_and_no_cross_metric_total_is_defined(monkeypatch):
    assert ResultMetric.CO2 != ResultMetric.CO2E
    assert ResultMetric.WATER_VOLUME != ResultMetric.WASTE_MASS
    assert ResultMetric.ACTIVITY_QUANTITY not in (ResultMetric.CO2, ResultMetric.CO2E)
    definition = ACTIVITY_CATALOG[ActivityCode.ENERGY_ELECTRICITY]
    monkeypatch.setitem(
        ACTIVITY_CATALOG,
        ActivityCode.ENERGY_ELECTRICITY,
        definition.model_copy(update={"approved_calculation_method": True}),
    )
    with pytest.raises(ValidationError, match="result unit does not match"):
        ActivityResult(
            activity_code=ActivityCode.ENERGY_ELECTRICITY,
            status="calculated",
            metric=ResultMetric.CO2E,
            value="1",
            unit=ResultUnit.KG_CO2,
            factor_snapshot={"factor_code": "grid_electricity_kwh"},
        )


def test_coverage_uses_versioned_required_activity_set_not_module_presence():
    required = (
        ActivityCode.ENERGY_ELECTRICITY,
        ActivityCode.ENERGY_COOKING_FUEL,
    )
    from app.environmental_contract.contract import CoverageScope

    scope = CoverageScope(required_activity_codes=required)
    coverage = calculate_coverage([provided(ActivityCode.ENERGY_ELECTRICITY)], scope=scope)
    energy = coverage.modules[EnvironmentalModule.ENERGY]
    assert coverage.scope_version == "household-capture-scope.1"
    assert coverage.required_activity_count == 2
    assert coverage.provided_activity_count == 1
    assert coverage.status == "partial"
    assert energy.required_activity_count == 2
    assert energy.status == "partial"
    assert energy.unavailable_calculation_count == 0


def test_coverage_can_be_complete_only_for_every_item_in_its_named_scope():
    complete_answers = [provided(code) for code in ACTIVE_COVERAGE_SCOPE.required_activity_codes]
    complete = calculate_coverage(complete_answers)
    assert complete.status == "complete"
    assert all(
        module_coverage.status == "complete"
        for module_coverage in complete.modules.values()
    )
    incomplete = calculate_coverage(complete_answers[:-1])
    assert incomplete.status == "partial"


def test_coverage_counts_answer_states_and_unavailable_calculation_separately():
    answers = [
        provided(ActivityCode.ENERGY_ELECTRICITY),
        ActivityAnswer(activity_code=ActivityCode.ENERGY_COOKING_FUEL, answer_status="unknown"),
        ActivityAnswer(activity_code=ActivityCode.TRANSPORT_PERSONAL_DISTANCE, answer_status="skipped"),
        ActivityAnswer(activity_code=ActivityCode.TRANSPORT_PUBLIC_DISTANCE, answer_status="not_applicable"),
    ]
    unavailable = result_without_approved_factor(ActivityCode.ENERGY_ELECTRICITY)
    coverage = calculate_coverage(answers, [unavailable])
    assert coverage.required_activity_count == len(ACTIVE_COVERAGE_SCOPE.required_activity_codes)
    assert coverage.provided_activity_count == 1
    assert coverage.unknown_activity_count == 1
    assert coverage.skipped_activity_count == 1
    assert coverage.not_applicable_activity_count == 1
    assert coverage.unavailable_calculation_count == 1
    assert coverage.modules[EnvironmentalModule.ENERGY].unavailable_calculation_count == 1
    assert "not footprint" in coverage.meaning


def test_assessment_rejects_duplicate_codes_and_invalid_period():
    with pytest.raises(ValidationError, match="may appear only once"):
        EnvironmentalAssessment(
            reporting_period={"start": "2026-01-01", "end": "2026-12-31"},
            answers=[provided(ActivityCode.ENERGY_ELECTRICITY), provided(ActivityCode.ENERGY_ELECTRICITY)],
        )
    with pytest.raises(ValidationError, match="must not precede"):
        EnvironmentalAssessment(
            reporting_period={"start": "2026-12-31", "end": "2026-01-01"},
            answers=[provided(ActivityCode.ENERGY_ELECTRICITY)],
        )


def transport_provided(code, value="1", unit=None, quality=MeasurementQuality.USER_ESTIMATE, **attributes):
    definition = TRANSPORTATION_ACTIVITY_CATALOG[code]
    if unit is None:
        unit = definition.allowed_units[0]
    return TransportationActivityAnswer(
        activity_code=code,
        answer_status=AnswerStatus.PROVIDED,
        quantity={"value": value, "unit": unit},
        measurement_quality=quality,
        attributes=attributes,
    )


def test_transport_catalog_is_additive_versioned_and_all_calculations_disabled():
    assert TRANSPORT_ACTIVITY_CATALOG_VERSION == "ecotrack-activity-catalog.2"
    assert TRANSPORT_INSTRUMENT_VERSION == "transport-activity-capture.1"
    assert ACTIVITY_CATALOG_VERSION == "ecotrack-activity-catalog.1"
    assert ACTIVITY_CATALOG[ActivityCode.TRANSPORT_PERSONAL_DISTANCE].allowed_units == (
        ActivityUnit.VEHICLE_KILOMETRE,
    )
    assert ACTIVITY_CATALOG[ActivityCode.TRANSPORT_PUBLIC_DISTANCE].allowed_units == (
        ActivityUnit.PASSENGER_KILOMETRE,
    )
    assert len(TRANSPORTATION_ACTIVITY_CATALOG) == 12
    assert all(not item.approved_calculation_method for item in TRANSPORTATION_ACTIVITY_CATALOG.values())
    assert set(ACTIVE_TRANSPORTATION_COVERAGE_SCOPE.required_activity_codes) == set(TransportationActivityCode)


def test_transport_activity_units_are_strictly_separated():
    personal = TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE
    bus = TransportationActivityCode.PUBLIC_INTRACITY_BUS_PASSENGER_DISTANCE
    fuel = TransportationActivityCode.ROAD_FUEL_CONSUMED
    ev = TransportationActivityCode.EV_CHARGING_ELECTRICITY
    with pytest.raises(ValidationError, match="unit is not allowed"):
        transport_provided(personal, unit=ActivityUnit.PASSENGER_KILOMETRE)
    with pytest.raises(ValidationError, match="unit is not allowed"):
        transport_provided(bus, unit=ActivityUnit.VEHICLE_KILOMETRE, service=PublicTransportService.INTRACITY_PUBLIC_BUS)
    with pytest.raises(ValidationError, match="unit is not allowed"):
        transport_provided(fuel, unit=ActivityUnit.KILOGRAM, fuel_type=RoadFuelType.PETROL)
    with pytest.raises(ValidationError, match="unit is not allowed"):
        transport_provided(ev, unit=ActivityUnit.VEHICLE_KILOMETRE, charging_included_in_household_electricity=ChargingElectricityInclusion.UNKNOWN)


def test_transport_fuel_units_match_explicit_fuel_type_without_conversion():
    code = TransportationActivityCode.ROAD_FUEL_CONSUMED
    assert transport_provided(code, unit=ActivityUnit.LITRE, fuel_type=RoadFuelType.PETROL).quantity.unit == ActivityUnit.LITRE
    assert transport_provided(code, unit=ActivityUnit.LITRE, fuel_type=RoadFuelType.DIESEL).quantity.unit == ActivityUnit.LITRE
    assert transport_provided(code, unit=ActivityUnit.KILOGRAM, fuel_type=RoadFuelType.CNG).quantity.unit == ActivityUnit.KILOGRAM
    with pytest.raises(ValidationError, match="unit is not allowed.*fuel_type"):
        transport_provided(code, unit=ActivityUnit.LITRE, fuel_type=RoadFuelType.CNG)


def test_transport_nonnegative_precision_and_zero_observation():
    code = TransportationActivityCode.WALKING_DISTANCE
    zero = transport_provided(code, value="0.0000", unit=ActivityUnit.KILOMETRE)
    assert zero.quantity.value == Decimal("0.0000")
    with pytest.raises(ValidationError):
        transport_provided(code, value="-0.01", unit=ActivityUnit.KILOMETRE)
    with pytest.raises(ValidationError):
        transport_provided(code, value="1.12345", unit=ActivityUnit.KILOMETRE)


def test_transport_fuel_and_hybrid_attributes_are_controlled():
    fuel = TransportationActivityCode.ROAD_FUEL_CONSUMED
    hybrid = TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE
    with pytest.raises(ValidationError, match="fuel_type"):
        transport_provided(fuel, unit=ActivityUnit.LITRE)
    with pytest.raises(ValidationError, match="attribute is not allowed"):
        transport_provided(fuel, unit=ActivityUnit.LITRE, fuel_type=RoadFuelType.PETROL, powertrain=VehiclePowertrain.PETROL)
    with pytest.raises(ValidationError, match="hybrid classification"):
        transport_provided(hybrid, unit=ActivityUnit.VEHICLE_KILOMETRE, vehicle_type=RoadVehicleType.CAR, powertrain=VehiclePowertrain.HYBRID)
    with pytest.raises(ValidationError, match="only valid for hybrid"):
        transport_provided(hybrid, unit=ActivityUnit.VEHICLE_KILOMETRE, powertrain=VehiclePowertrain.PETROL, hybrid_classification=HybridClassification.PLUG_IN)
    answer = transport_provided(hybrid, unit=ActivityUnit.VEHICLE_KILOMETRE, powertrain=VehiclePowertrain.HYBRID, hybrid_classification=HybridClassification.PLUG_IN)
    assert answer.attributes.hybrid_classification == HybridClassification.PLUG_IN


def test_ev_charging_requires_duplicate_accounting_declaration_and_never_infers_energy():
    code = TransportationActivityCode.EV_CHARGING_ELECTRICITY
    with pytest.raises(ValidationError, match="required transportation attribute"):
        transport_provided(code, unit=ActivityUnit.KWH)
    included = transport_provided(
        code,
        "18.25",
        ActivityUnit.KWH,
        quality=MeasurementQuality.METER_READING,
        charging_included_in_household_electricity=ChargingElectricityInclusion.INCLUDED,
    )
    assert included.quantity.value == Decimal("18.25")
    assert included.attributes.charging_included_in_household_electricity == ChargingElectricityInclusion.INCLUDED
    with pytest.raises(ValidationError):
        TransportationActivityAnswer(
            activity_code=code,
            answer_status=AnswerStatus.PROVIDED,
            quantity={"value": "20", "unit": "vehicle_km"},
            measurement_quality=MeasurementQuality.USER_ESTIMATE,
            attributes={"charging_included_in_household_electricity": "unknown"},
        )


@pytest.mark.parametrize(
    ("code", "service"),
    [
        (TransportationActivityCode.METRO_MRTS_PASSENGER_DISTANCE, PublicTransportService.NON_SUBURBAN_RAIL),
        (TransportationActivityCode.INDIAN_RAILWAYS_PASSENGER_DISTANCE, PublicTransportService.METRO_MRTS),
        (TransportationActivityCode.DOMESTIC_AVIATION_PASSENGER_DISTANCE, PublicTransportService.INTERNATIONAL_AVIATION),
        (TransportationActivityCode.INTERNATIONAL_AVIATION_PASSENGER_DISTANCE, PublicTransportService.DOMESTIC_AVIATION),
        (TransportationActivityCode.PUBLIC_INTRACITY_BUS_PASSENGER_DISTANCE, PublicTransportService.BRT),
    ],
)
def test_transport_service_must_match_activity(code, service):
    with pytest.raises(ValidationError, match="service is not allowed"):
        transport_provided(code, unit=ActivityUnit.PASSENGER_KILOMETRE, service=service)


def test_transport_questionnaire_preserves_distinct_answer_states_and_missing_is_not_zero():
    code = TransportationActivityCode.TAXI_RIDE_HAILING_PASSENGER_DISTANCE
    for status in (AnswerStatus.UNKNOWN, AnswerStatus.SKIPPED, AnswerStatus.NOT_APPLICABLE, AnswerStatus.NOT_MEASURED):
        answer = TransportationActivityAnswer(activity_code=code, answer_status=status)
        assert answer.quantity is None
    coverage = calculate_transportation_coverage([
        TransportationActivityAnswer(activity_code=code, answer_status=AnswerStatus.UNKNOWN),
    ])
    assert coverage.unknown_activity_count == 1
    assert coverage.unanswered_activity_count == len(TransportationActivityCode) - 1
    assert coverage.provided_activity_count == 0
    assert coverage.status == "partial"


def test_transport_provided_observation_has_no_calculation_and_coverage_is_not_footprint():
    code = TransportationActivityCode.WALKING_DISTANCE
    answer = transport_provided(code, "4.5", ActivityUnit.KILOMETRE)
    result = transportation_result_not_calculated(code)
    assert answer.quantity.value == Decimal("4.5")
    assert result.status == CalculationStatus.NOT_CALCULATED
    assert result.value is None and result.factor_snapshot is None
    coverage = calculate_transportation_coverage([answer], [result])
    assert coverage.provided_activity_count == 1
    assert coverage.calculation_not_performed_count == 1
    assert coverage.status == "partial"
    assert "not transportation footprint" in coverage.meaning
    with pytest.raises(ValidationError, match="not enabled"):
        TransportationActivityResult(
            activity_code=code,
            status=CalculationStatus.ESTIMATED,
            metric=ResultMetric.CO2,
            value="0",
            unit=ResultUnit.KG_CO2,
            reason="estimate",
            factor_snapshot={"factor": "fabricated"},
        )


def test_transport_questionnaire_versions_period_and_full_answer_completeness_only():
    answers = [
        TransportationActivityAnswer(activity_code=code, answer_status=AnswerStatus.NOT_APPLICABLE)
        for code in TransportationActivityCode
    ]
    form = TransportationQuestionnaire(
        reporting_period={"start": "2026-01-01", "end": "2026-12-31"},
        answers=answers,
    )
    coverage = calculate_transportation_coverage(form.answers)
    assert form.contract_version == "4a.1"
    assert form.activity_catalog_version == TRANSPORT_ACTIVITY_CATALOG_VERSION
    assert form.instrument_version == TRANSPORT_INSTRUMENT_VERSION
    assert coverage.status == "complete"
    assert coverage.calculation_not_performed_count == 0
    assert "not transportation footprint" in coverage.meaning
    with pytest.raises(ValidationError, match="may appear only once"):
        TransportationQuestionnaire(
            reporting_period={"start": "2026-01-01", "end": "2026-12-31"},
            answers=[answers[0], answers[0]],
        )


def test_transport_measurement_quality_is_required_and_activity_specific():
    code = TransportationActivityCode.ROAD_FUEL_CONSUMED
    with pytest.raises(ValidationError, match="measurement quality"):
        TransportationActivityAnswer(
            activity_code=code,
            answer_status=AnswerStatus.PROVIDED,
            quantity={"value": "2", "unit": "L"},
            attributes={"fuel_type": "petrol"},
        )
    with pytest.raises(ValidationError, match="measurement quality is not allowed"):
        transport_provided(
            code,
            unit=ActivityUnit.LITRE,
            quality=MeasurementQuality.UTILITY_BILL,
            fuel_type=RoadFuelType.PETROL,
        )
