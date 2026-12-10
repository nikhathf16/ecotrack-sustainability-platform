from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.environmental_contract.contract import (
    AnswerStatus,
    ChargingElectricityInclusion,
    MeasurementQuality,
    TRANSPORT_ACTIVITY_CATALOG_VERSION,
    TRANSPORT_INSTRUMENT_VERSION,
    TransportationActivityCode,
    TRANSPORTATION_ACTIVITY_CATALOG,
)
from app.environmental_contract.ev_reconciliation import (
    EV_RECONCILIATION_CONTRACT_VERSION,
    EVCalculationEligibility,
    EVChargingAllocation,
    EVChargingObservation,
    EVInclusionStatus,
    EVReconciliationStatus,
    EVReportingPeriod,
    EVVerifiedEvidenceContext,
    EVVerifiedHouseholdLinkContext,
    EvidenceResolution,
    ReconciliationTarget,
    map_legacy_inclusion_status,
    validate_ev_reconciliation,
)


JAN = EVReportingPeriod(start="2026-01-01", end="2026-01-31", timezone="Asia/Kolkata")
EV_REF = "server-ev-observation-1"
OWNER_SCOPE = "server-owner-scope-1"
HOUSEHOLD_REF = "server-household-observation-1"
AUTO = object()


def observation(quantity="60.000", *, status=AnswerStatus.PROVIDED, quality=MeasurementQuality.METER_READING,
                period=JAN, evidence_ref="client-ev-evidence-ref"):
    return EVChargingObservation(
        quantity_kwh=quantity,
        unit="kWh",
        answer_status=status,
        measurement_quality=quality,
        evidence_ref=evidence_ref,
        period=period,
    )


def allocation(status=EVInclusionStatus.EXCLUDED, *, included="0.000", excluded="60.000",
                link=HOUSEHOLD_REF, evidence="client-allocation-evidence-ref", period=JAN,
                precision=3, target=ReconciliationTarget.HOUSEHOLD_ELECTRICITY,
                meter="synthetic-meter-boundary", billing="synthetic-billing-boundary"):
    return EVChargingAllocation(
        inclusion_status=status,
        included_kwh=included,
        excluded_kwh=excluded,
        household_electricity_observation_ref=link,
        evidence_ref=evidence,
        period=period,
        source_precision_decimal_places=precision,
        target=target,
        meter_boundary_ref=meter,
        billing_boundary_ref=billing,
    )


def verified_evidence(obs, alloc, *, ev_ref=EV_REF, owner_scope=OWNER_SCOPE,
                      resolution=EvidenceResolution.RESOLVED, observation_ref=EV_REF,
                      observation_owner=OWNER_SCOPE, allocation_ref=EV_REF,
                      allocation_owner=OWNER_SCOPE, instrument_precision=None,
                      observation_evidence_period=None, allocation_evidence_period=None):
    return EVVerifiedEvidenceContext(
        resolution=resolution,
        ev_observation_ref=ev_ref,
        owner_scope=owner_scope,
        observation_evidence_ref=obs.evidence_ref,
        observation_evidence_observation_ref=observation_ref,
        observation_evidence_owner_scope=observation_owner,
        observation_evidence_period=observation_evidence_period or obs.period,
        observation_quantity_kwh=obs.quantity_kwh,
        observation_period=obs.period,
        observation_measurement_quality=obs.measurement_quality,
        allocation_evidence_ref=alloc.evidence_ref,
        allocation_evidence_ev_observation_ref=allocation_ref,
        allocation_evidence_owner_scope=allocation_owner,
        allocation_evidence_period=allocation_evidence_period or alloc.period,
        allocation_inclusion_status=alloc.inclusion_status,
        allocation_included_kwh=alloc.included_kwh,
        allocation_excluded_kwh=alloc.excluded_kwh,
        allocation_period=alloc.period,
        allocation_household_observation_ref=alloc.household_electricity_observation_ref,
        allocation_target=alloc.target,
        allocation_source_precision_decimal_places=alloc.source_precision_decimal_places,
        verified_instrument_resolution_decimal_places=(
            alloc.source_precision_decimal_places if instrument_precision is None else instrument_precision
        ),
        allocation_meter_boundary_ref=alloc.meter_boundary_ref,
        allocation_billing_boundary_ref=alloc.billing_boundary_ref,
    )


def verified_link(alloc, *, ref=None, owner_scope=OWNER_SCOPE, period=None,
                  meter=None, billing=None, revision="revision-1"):
    return EVVerifiedHouseholdLinkContext(
        observation_ref=ref or alloc.household_electricity_observation_ref or HOUSEHOLD_REF,
        owner_scope=owner_scope,
        period=period or alloc.period,
        meter_boundary_ref=alloc.meter_boundary_ref if meter is None else meter,
        billing_boundary_ref=alloc.billing_boundary_ref if billing is None else billing,
        revision=revision,
    )


def evaluate(obs=None, alloc=None, *, evidence=AUTO, link=AUTO, **kwargs):
    obs = obs or observation()
    alloc = alloc or allocation()
    if evidence is AUTO:
        evidence = verified_evidence(obs, alloc)
    if link is AUTO:
        link = verified_link(alloc)
    return validate_ev_reconciliation(
        obs,
        alloc,
        ev_observation_ref=EV_REF,
        authenticated_owner_scope=OWNER_SCOPE,
        evidence_context=evidence,
        household_link_context=link,
        current_linked_revision="revision-1",
        **kwargs,
    )


def test_contract_versions_and_legacy_catalog_are_preserved():
    assert EV_RECONCILIATION_CONTRACT_VERSION == "ev-charging-reconciliation.2"
    assert TRANSPORT_ACTIVITY_CATALOG_VERSION == "ecotrack-activity-catalog.2"
    assert TRANSPORT_INSTRUMENT_VERSION == "transport-activity-capture.1"
    assert [item.value for item in ChargingElectricityInclusion] == [
        "included_in_household_electricity",
        "not_included_in_household_electricity",
        "unknown",
    ]
    assert map_legacy_inclusion_status(ChargingElectricityInclusion.INCLUDED) == EVInclusionStatus.INCLUDED
    assert map_legacy_inclusion_status(ChargingElectricityInclusion.NOT_INCLUDED) == EVInclusionStatus.EXCLUDED
    assert map_legacy_inclusion_status(ChargingElectricityInclusion.UNKNOWN) == EVInclusionStatus.UNKNOWN
    assert len(TRANSPORTATION_ACTIVITY_CATALOG) == 12
    assert set(TRANSPORTATION_ACTIVITY_CATALOG) == set(TransportationActivityCode)
    assert all(not item.approved_calculation_method for item in TRANSPORTATION_ACTIVITY_CATALOG.values())


def test_observation_keeps_zero_separate_from_missing_and_rejects_invalid_values():
    assert observation("0.000").quantity_kwh == Decimal("0.000")
    assert EVChargingObservation(answer_status="unknown", period=JAN).quantity_kwh is None
    for amount in ("-1", "NaN", "Infinity", "-Infinity"):
        with pytest.raises(ValidationError):
            observation(amount)
    with pytest.raises(ValidationError):
        observation("1", evidence_ref=None, quality=None)
    with pytest.raises(ValidationError):
        EVChargingObservation(quantity_kwh="1", unit="vehicle_km", answer_status="provided",
                              measurement_quality="meter_reading", period=JAN)


def test_period_timezone_policy_requires_explicit_equal_calendar_boundary():
    same = EVReportingPeriod(start="2026-01-01", end="2026-01-31", timezone="Asia/Kolkata")
    absent_tz = EVReportingPeriod(start="2026-01-01", end="2026-01-31")
    other_tz = EVReportingPeriod(start="2026-01-01", end="2026-01-31", timezone="UTC")
    assert evaluate(alloc=allocation(period=same)).status == EVReconciliationStatus.RECONCILED
    assert evaluate(alloc=allocation(period=absent_tz)).status == EVReconciliationStatus.PENDING
    assert evaluate(alloc=allocation(period=other_tz)).status == EVReconciliationStatus.CONFLICT
    other_dates = EVReportingPeriod(start="2026-02-01", end="2026-02-28", timezone="Asia/Kolkata")
    assert evaluate(alloc=allocation(period=other_dates)).status == EVReconciliationStatus.CONFLICT
    with pytest.raises(ValidationError):
        EVReportingPeriod(start="2026-02-01", end="2026-01-31")


def test_inclusion_states_enforce_exact_accounting_without_calculating_emissions():
    included = allocation(EVInclusionStatus.INCLUDED, included="60.000", excluded="0.000")
    result = evaluate(alloc=included)
    assert result.status == EVReconciliationStatus.RECONCILED
    assert result.unaccounted_kwh_candidate == Decimal("0.000")
    assert result.calculation_eligibility == EVCalculationEligibility.NOT_CALCULATED

    excluded = allocation()
    result = evaluate(alloc=excluded)
    assert result.status == EVReconciliationStatus.RECONCILED
    assert result.unaccounted_kwh_candidate == Decimal("60.000")
    assert result.calculation_eligibility == EVCalculationEligibility.NOT_CALCULATED

    partial = allocation(EVInclusionStatus.PARTIALLY_INCLUDED, included="40.000", excluded="20.000")
    result = evaluate(alloc=partial)
    assert result.status == EVReconciliationStatus.RECONCILED
    assert result.unaccounted_kwh_candidate == Decimal("20.000")

    mismatch = allocation(EVInclusionStatus.PARTIALLY_INCLUDED, included="40", excluded="19")
    assert evaluate(alloc=mismatch).status == EVReconciliationStatus.CONFLICT
    unknown = EVChargingAllocation(inclusion_status="unknown", period=JAN)
    assert evaluate(alloc=unknown).status == EVReconciliationStatus.PENDING


def test_standalone_only_accepts_excluded_claim_with_resolved_evidence_and_boundary():
    standalone = allocation(target=ReconciliationTarget.STANDALONE, link=None)
    assert evaluate(alloc=standalone).status == EVReconciliationStatus.RECONCILED
    no_boundary = allocation(target=ReconciliationTarget.STANDALONE, link=None, billing=None)
    assert evaluate(alloc=no_boundary).status == EVReconciliationStatus.PENDING
    with pytest.raises(ValidationError):
        allocation(EVInclusionStatus.INCLUDED, target=ReconciliationTarget.STANDALONE)


def test_reference_strings_alone_do_not_prove_evidence():
    obs, alloc = observation(), allocation()
    # Missing server context is the real unresolved case; client refs are only locators.
    result = evaluate(obs=obs, alloc=alloc, evidence=None)
    assert result.status == EVReconciliationStatus.PENDING
    assert result.reason == "evidence_not_server_resolved"
    unavailable = verified_evidence(obs, alloc, resolution=EvidenceResolution.UNAVAILABLE)
    assert evaluate(obs=obs, alloc=alloc, evidence=unavailable).status == EVReconciliationStatus.UNAVAILABLE


@pytest.mark.parametrize("kwargs", [
    {"observation_ref": "another-ev-record"},
    {"observation_owner": "another-owner-scope"},
    {"allocation_ref": "another-ev-record"},
    {"allocation_owner": "another-owner-scope"},
    {"instrument_precision": 2},
    {"observation_evidence_period": EVReportingPeriod(start="2026-02-01", end="2026-02-28", timezone="Asia/Kolkata")},
    {"allocation_evidence_period": EVReportingPeriod(start="2026-02-01", end="2026-02-28", timezone="Asia/Kolkata")},
])
def test_evidence_context_must_bind_observation_allocation_owner_period_and_precision(kwargs):
    obs, alloc = observation(), allocation()
    context = verified_evidence(obs, alloc, **kwargs)
    result = evaluate(obs=obs, alloc=alloc, evidence=context)
    assert result.status == EVReconciliationStatus.CONFLICT


def test_modified_client_claim_cannot_reuse_verified_evidence_snapshot():
    obs, alloc = observation(), allocation()
    context = verified_evidence(obs, alloc)
    modified = allocation(excluded="59.000")
    result = evaluate(obs=obs, alloc=modified, evidence=context)
    assert result.status == EVReconciliationStatus.CONFLICT
    assert result.reason == "allocation_evidence_claim_mismatch"


def test_client_evidence_reference_must_match_server_resolved_association():
    obs, alloc = observation(), allocation()
    context = verified_evidence(obs, alloc)
    changed = observation(evidence_ref="fabricated-client-reference")
    result = evaluate(obs=changed, alloc=alloc, evidence=context)
    assert result.status == EVReconciliationStatus.CONFLICT
    assert result.reason == "observation_evidence_claim_mismatch"


def test_link_context_is_bound_to_exact_id_owner_period_boundary_and_revision():
    obs, alloc = observation(), allocation()
    bad_contexts = [
        verified_link(alloc, ref="different-observation"),
        verified_link(alloc, owner_scope="different-owner"),
        verified_link(alloc, meter="different-meter"),
        verified_link(alloc, billing="different-billing"),
        verified_link(alloc, period=EVReportingPeriod(start="2026-02-01", end="2026-02-28", timezone="Asia/Kolkata")),
        verified_link(alloc, revision="old-revision"),
    ]
    for link in bad_contexts:
        assert evaluate(obs=obs, alloc=alloc, link=link).status == EVReconciliationStatus.CONFLICT
    missing_boundary = allocation(meter=None)
    assert evaluate(alloc=missing_boundary).status == EVReconciliationStatus.PENDING
    assert evaluate(alloc=alloc, link=None).status == EVReconciliationStatus.PENDING


def test_precision_means_instrument_resolution_and_is_representation_independent():
    values = [Decimal("60"), Decimal("60.0"), Decimal("60.000"), Decimal("6E+1")]
    for places in (0, 1, 3):
        for value in values:
            obs = observation(value)
            alloc = allocation(EVInclusionStatus.EXCLUDED, included=Decimal("0"), excluded=value, precision=places)
            assert evaluate(obs=obs, alloc=alloc).status == EVReconciliationStatus.RECONCILED
    obs = observation("60.001")
    alloc = allocation(EVInclusionStatus.EXCLUDED, included="0", excluded="60.001", precision=0)
    assert evaluate(obs=obs, alloc=alloc).status == EVReconciliationStatus.CONFLICT
    with pytest.raises(ValidationError):
        allocation(precision=10)
    partial = allocation(EVInclusionStatus.PARTIALLY_INCLUDED,
                         included=Decimal("40.0"), excluded=Decimal("20.000"), precision=1)
    assert evaluate(alloc=partial).status == EVReconciliationStatus.RECONCILED


def test_exact_split_comparison_does_not_round_under_decimal_context():
    measured = Decimal("1e30")
    obs = observation(measured)
    alloc = allocation(EVInclusionStatus.PARTIALLY_INCLUDED,
                       included=measured, excluded=Decimal("0.001"), precision=3)
    result = evaluate(obs=obs, alloc=alloc)
    assert result.status == EVReconciliationStatus.CONFLICT
    assert result.reason == "allocation_split_does_not_match_measured_quantity"


def test_not_applicable_unknown_and_missing_evidence_precedence_is_explicit():
    na_observation = observation(status=AnswerStatus.NOT_APPLICABLE, quantity=None, quality=None, evidence_ref=None)
    na_allocation = EVChargingAllocation(inclusion_status="not_applicable", period=JAN)
    result = evaluate(obs=na_observation, alloc=na_allocation, evidence=None)
    assert result.status == EVReconciliationStatus.NOT_APPLICABLE
    assert result.calculation_eligibility == EVCalculationEligibility.NOT_CALCULATED
    assert result.unaccounted_kwh_candidate is None

    known = evaluate(obs=observation(), alloc=na_allocation)
    assert known.status == EVReconciliationStatus.CONFLICT
    unknown = EVChargingAllocation(inclusion_status="unknown", period=JAN)
    assert evaluate(alloc=unknown, evidence=None).status == EVReconciliationStatus.PENDING
    assert evaluate(alloc=allocation(), evidence=None).status == EVReconciliationStatus.PENDING
    unavailable_context = verified_evidence(observation(), allocation(), resolution=EvidenceResolution.UNAVAILABLE)
    assert evaluate(alloc=unknown, evidence=unavailable_context).reason == "ev_inclusion_unknown"
    assert evaluate(alloc=allocation(), evidence=unavailable_context).status == EVReconciliationStatus.UNAVAILABLE


def test_unknown_measurement_quality_cannot_be_reconciled():
    obs = observation(quality=MeasurementQuality.UNKNOWN)
    assert evaluate(obs=obs).status == EVReconciliationStatus.PENDING


def test_internal_contexts_reject_client_extras_and_owner_fields():
    obs, alloc = observation(), allocation()
    with pytest.raises(ValidationError):
        EVVerifiedHouseholdLinkContext(observation_ref=HOUSEHOLD_REF, owner_scope=OWNER_SCOPE,
                                       period=JAN, revision="r1", owner_id="client")
    with pytest.raises(ValidationError):
        EVVerifiedEvidenceContext(**verified_evidence(obs, alloc).model_dump(), owner_id="client")
    with pytest.raises(ValidationError):
        EVChargingObservation(answer_status="unknown", period=JAN, owner_id="client")


def test_legacy_v2_meanings_and_disabled_calculation_flags_are_unchanged():
    assert not hasattr(ChargingElectricityInclusion, "PARTIALLY_INCLUDED")
    assert not hasattr(ChargingElectricityInclusion, "NOT_APPLICABLE")
    ev = TRANSPORTATION_ACTIVITY_CATALOG[TransportationActivityCode.EV_CHARGING_ELECTRICITY]
    assert ev.allowed_units == ("kWh",)
    assert ev.allowed_attribute_fields == ("charging_included_in_household_electricity",)
    assert not ev.approved_calculation_method
