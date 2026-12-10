"""Pure EV electricity allocation contract; this module does not calculate emissions.

Request models contain claims only. The `EVVerifiedEvidenceContext` and
`EVVerifiedHouseholdLinkContext` inputs are server-internal snapshots produced
after trusted resolution. Their Python types do not authenticate their creator:
never deserialize them from a request or accept their contents from a client.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.environmental_contract.contract import (
    AnswerStatus,
    ChargingElectricityInclusion,
    MeasurementQuality,
)

EV_RECONCILIATION_CONTRACT_VERSION = "ev-charging-reconciliation.2"


class EVInclusionStatus(StrEnum):
    INCLUDED = "included_in_household_electricity"
    EXCLUDED = "excluded_from_household_electricity"
    PARTIALLY_INCLUDED = "partially_included"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class EVReconciliationStatus(StrEnum):
    PENDING = "pending"
    RECONCILED = "reconciled"
    CONFLICT = "conflict"
    UNAVAILABLE = "unavailable"
    NOT_APPLICABLE = "not_applicable"


class EVCalculationEligibility(StrEnum):
    NOT_CALCULATED = "not_calculated"
    UNAVAILABLE = "unavailable"


class ReconciliationTarget(StrEnum):
    HOUSEHOLD_ELECTRICITY = "household_electricity"
    STANDALONE = "standalone_no_overlap"


class EvidenceResolution(StrEnum):
    RESOLVED = "resolved"
    UNAVAILABLE = "unavailable"


class EVReportingPeriod(BaseModel):
    """Calendar-date interval; timezone is mandatory before reconciliation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: date
    end: date
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("timezone must be a valid IANA timezone identifier") from exc
        return value

    @model_validator(mode="after")
    def validate_dates(self) -> "EVReportingPeriod":
        if self.end < self.start:
            raise ValueError("period end must not precede period start")
        return self


class EVChargingObservation(BaseModel):
    """Client/request claim for a measured EV charging quantity, never an owner."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quantity_kwh: Decimal | None = None
    unit: Literal["kWh"] = "kWh"
    answer_status: AnswerStatus
    measurement_quality: MeasurementQuality | None = None
    # Client-provided evidence locator, not proof that evidence exists.
    evidence_ref: str | None = Field(default=None, min_length=1, max_length=255)
    period: EVReportingPeriod

    @field_validator("quantity_kwh")
    @classmethod
    def validate_quantity(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError("EV charging quantity must be finite and non-negative")
        return value

    @model_validator(mode="after")
    def validate_answer(self) -> "EVChargingObservation":
        if self.answer_status == AnswerStatus.PROVIDED:
            if self.quantity_kwh is None:
                raise ValueError("provided EV charging observation requires a quantity")
            if self.measurement_quality is None:
                raise ValueError("provided EV charging observation requires measurement quality")
        elif self.quantity_kwh is not None or self.measurement_quality is not None:
            raise ValueError("non-provided EV answer cannot contain quantity or measurement quality")
        return self


class EVChargingAllocation(BaseModel):
    """Client/request allocation claim. Evidence/link references are untrusted locators."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inclusion_status: EVInclusionStatus
    included_kwh: Decimal | None = None
    excluded_kwh: Decimal | None = None
    household_electricity_observation_ref: str | None = Field(default=None, min_length=1, max_length=255)
    # Locator for evidence supporting inclusion/exclusion/split, not proof.
    evidence_ref: str | None = Field(default=None, min_length=1, max_length=255)
    target: ReconciliationTarget = ReconciliationTarget.HOUSEHOLD_ELECTRICITY
    period: EVReportingPeriod
    # Claim about instrument resolution. It is trusted only when matched against
    # server-resolved source metadata in EVVerifiedEvidenceContext.
    source_precision_decimal_places: int | None = Field(default=None, ge=0, le=9)
    meter_boundary_ref: str | None = Field(default=None, min_length=1, max_length=255)
    billing_boundary_ref: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("included_kwh", "excluded_kwh")
    @classmethod
    def validate_portion(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError("allocation portions must be finite and non-negative")
        return value

    @model_validator(mode="after")
    def validate_status_shape(self) -> "EVChargingAllocation":
        if self.inclusion_status in (
            EVInclusionStatus.PARTIALLY_INCLUDED,
            EVInclusionStatus.INCLUDED,
            EVInclusionStatus.EXCLUDED,
        ):
            if self.included_kwh is None or self.excluded_kwh is None:
                raise ValueError("quantified allocation requires included_kwh and excluded_kwh")
        elif self.included_kwh is not None or self.excluded_kwh is not None:
            raise ValueError("unknown or not-applicable allocation cannot assert portions")
        if self.inclusion_status in (EVInclusionStatus.INCLUDED, EVInclusionStatus.PARTIALLY_INCLUDED):
            if self.target != ReconciliationTarget.HOUSEHOLD_ELECTRICITY:
                raise ValueError("included and partial allocation require household target")
        if self.inclusion_status == EVInclusionStatus.EXCLUDED:
            if self.target == ReconciliationTarget.HOUSEHOLD_ELECTRICITY and not self.household_electricity_observation_ref:
                raise ValueError("household exclusion requires linked observation reference")
            if self.target == ReconciliationTarget.STANDALONE and not self.evidence_ref:
                raise ValueError("standalone exclusion requires no-overlap evidence reference")
        return self


class EVVerifiedEvidenceContext(BaseModel):
    """Server-internal evidence resolution bound to exact claims and owner scope.

    Construct only after trusted lookup and verification. The snapshot mirrors
    the observation/allocation claims so a verified result cannot be reused for
    altered values. Pydantic validation is not a security boundary by itself.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    resolution: EvidenceResolution
    ev_observation_ref: str = Field(min_length=1, max_length=255)
    owner_scope: str = Field(min_length=1, max_length=255)
    observation_evidence_ref: str | None = None
    observation_evidence_observation_ref: str | None = None
    observation_evidence_owner_scope: str | None = None
    observation_evidence_period: EVReportingPeriod | None = None
    observation_quantity_kwh: Decimal | None = None
    observation_period: EVReportingPeriod
    observation_measurement_quality: MeasurementQuality | None = None
    allocation_evidence_ref: str | None = None
    allocation_evidence_ev_observation_ref: str | None = None
    allocation_evidence_owner_scope: str | None = None
    allocation_evidence_period: EVReportingPeriod | None = None
    allocation_inclusion_status: EVInclusionStatus
    allocation_included_kwh: Decimal | None = None
    allocation_excluded_kwh: Decimal | None = None
    allocation_period: EVReportingPeriod
    allocation_household_observation_ref: str | None = None
    allocation_target: ReconciliationTarget
    allocation_source_precision_decimal_places: int | None = Field(ge=0, le=9)
    verified_instrument_resolution_decimal_places: int | None = Field(ge=0, le=9)
    allocation_meter_boundary_ref: str | None = None
    allocation_billing_boundary_ref: str | None = None


class EVVerifiedHouseholdLinkContext(BaseModel):
    """Server-resolved link. `owner_scope` must match trusted auth context."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    observation_ref: str = Field(min_length=1, max_length=255)
    owner_scope: str = Field(min_length=1, max_length=255)
    period: EVReportingPeriod
    meter_boundary_ref: str | None = None
    billing_boundary_ref: str | None = None
    revision: str = Field(min_length=1, max_length=255)


class EVReconciliationDecision(BaseModel):
    """Structural decision only; no emissions result or factor eligibility."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_version: Literal["ev-charging-reconciliation.2"] = EV_RECONCILIATION_CONTRACT_VERSION
    status: EVReconciliationStatus
    calculation_eligibility: EVCalculationEligibility
    # Candidate unaccounted kWh, not calculated/accounted emissions and not
    # approval of any factor. Consumers must re-check factor validity later.
    unaccounted_kwh_candidate: Decimal | None = None
    reason: str | None = None


def map_legacy_inclusion_status(value: ChargingElectricityInclusion) -> EVInclusionStatus:
    """Explicit one-way mapping from unchanged transportation catalog v2 values."""
    return {
        ChargingElectricityInclusion.INCLUDED: EVInclusionStatus.INCLUDED,
        ChargingElectricityInclusion.NOT_INCLUDED: EVInclusionStatus.EXCLUDED,
        ChargingElectricityInclusion.UNKNOWN: EVInclusionStatus.UNKNOWN,
    }[value]


def _matches_instrument_resolution(values: tuple[Decimal, ...], places: int | None) -> bool:
    """`places` is instrument resolution of 10^-places kWh; no rounding occurs."""
    if places is None:
        return False
    quantum = Fraction(1, 10**places)
    return all((Fraction(value) / quantum).denominator == 1 for value in values)


def _exact_sum_equals(left: Decimal, right: Decimal, total: Decimal) -> bool:
    """Compare exact rational Decimal values without context-precision rounding."""
    return Fraction(left) + Fraction(right) == Fraction(total)


def _same_period(left: EVReportingPeriod, right: EVReportingPeriod) -> str | None:
    if left.start != right.start or left.end != right.end:
        return "period_mismatch"
    if left.timezone is None or right.timezone is None:
        return "period_timezone_missing"
    if left.timezone != right.timezone:
        return "period_timezone_mismatch"
    return None


def _decision(
    status: EVReconciliationStatus,
    reason: str,
    *,
    candidate: Decimal | None = None,
    calculation: EVCalculationEligibility = EVCalculationEligibility.UNAVAILABLE,
) -> EVReconciliationDecision:
    return EVReconciliationDecision(
        status=status,
        calculation_eligibility=calculation,
        unaccounted_kwh_candidate=candidate,
        reason=reason,
    )


def validate_ev_reconciliation(
    observation: EVChargingObservation,
    allocation: EVChargingAllocation,
    *,
    ev_observation_ref: str | None = None,
    authenticated_owner_scope: str | None = None,
    evidence_context: EVVerifiedEvidenceContext | None = None,
    household_link_context: EVVerifiedHouseholdLinkContext | None = None,
    current_linked_revision: str | None = None,
) -> EVReconciliationDecision:
    """Validate claims against server-resolved snapshots; never authenticate.

    Internal contexts must be created by trusted server integration. All IDs,
    evidence, owner scope, period, boundary, and revision inputs must come from
    that integration, not the request. The function only checks structural
    correspondence and exact accounting invariants.
    """
    if observation.answer_status == AnswerStatus.NOT_APPLICABLE:
        if allocation.inclusion_status != EVInclusionStatus.NOT_APPLICABLE:
            return _decision(EVReconciliationStatus.CONFLICT, "not_applicable_observation_has_allocation")
        return _decision(
            EVReconciliationStatus.NOT_APPLICABLE,
            "not_applicable",
            calculation=EVCalculationEligibility.NOT_CALCULATED,
        )
    if observation.answer_status != AnswerStatus.PROVIDED or observation.quantity_kwh is None:
        return _decision(EVReconciliationStatus.PENDING, "observation_not_provided")
    if allocation.inclusion_status == EVInclusionStatus.NOT_APPLICABLE:
        return _decision(EVReconciliationStatus.CONFLICT, "known_ev_observation_marked_not_applicable")
    if allocation.inclusion_status == EVInclusionStatus.UNKNOWN:
        return _decision(EVReconciliationStatus.PENDING, "ev_inclusion_unknown")
    if evidence_context is None:
        return _decision(EVReconciliationStatus.PENDING, "evidence_not_server_resolved")
    if evidence_context.resolution == EvidenceResolution.UNAVAILABLE:
        return _decision(EVReconciliationStatus.UNAVAILABLE, "evidence_unavailable")
    if not ev_observation_ref or not authenticated_owner_scope:
        return _decision(EVReconciliationStatus.PENDING, "server_identity_context_missing")
    if evidence_context.ev_observation_ref != ev_observation_ref:
        return _decision(EVReconciliationStatus.CONFLICT, "evidence_bound_to_different_ev_observation")
    if evidence_context.owner_scope != authenticated_owner_scope:
        return _decision(EVReconciliationStatus.CONFLICT, "evidence_owner_scope_mismatch")
    if (
        evidence_context.observation_evidence_ref != observation.evidence_ref
        or evidence_context.observation_evidence_observation_ref != ev_observation_ref
        or evidence_context.observation_evidence_owner_scope != authenticated_owner_scope
        or evidence_context.observation_evidence_period != observation.period
        or evidence_context.observation_quantity_kwh != observation.quantity_kwh
        or evidence_context.observation_measurement_quality != observation.measurement_quality
        or evidence_context.observation_period != observation.period
    ):
        return _decision(EVReconciliationStatus.CONFLICT, "observation_evidence_claim_mismatch")
    if (
        evidence_context.allocation_evidence_ref != allocation.evidence_ref
        or evidence_context.allocation_evidence_ev_observation_ref != ev_observation_ref
        or evidence_context.allocation_evidence_owner_scope != authenticated_owner_scope
        or evidence_context.allocation_evidence_period != allocation.period
        or evidence_context.allocation_inclusion_status != allocation.inclusion_status
        or evidence_context.allocation_included_kwh != allocation.included_kwh
        or evidence_context.allocation_excluded_kwh != allocation.excluded_kwh
        or evidence_context.allocation_period != allocation.period
        or evidence_context.allocation_household_observation_ref != allocation.household_electricity_observation_ref
        or evidence_context.allocation_target != allocation.target
        or evidence_context.allocation_source_precision_decimal_places != allocation.source_precision_decimal_places
        or evidence_context.verified_instrument_resolution_decimal_places != allocation.source_precision_decimal_places
        or evidence_context.allocation_meter_boundary_ref != allocation.meter_boundary_ref
        or evidence_context.allocation_billing_boundary_ref != allocation.billing_boundary_ref
    ):
        return _decision(EVReconciliationStatus.CONFLICT, "allocation_evidence_claim_mismatch")
    if observation.evidence_ref is None or allocation.evidence_ref is None:
        return _decision(EVReconciliationStatus.PENDING, "required_evidence_reference_missing")
    if observation.measurement_quality in (None, MeasurementQuality.UNKNOWN):
        return _decision(EVReconciliationStatus.PENDING, "measurement_quality_unknown")
    if observation.quantity_kwh is None:
        return _decision(EVReconciliationStatus.PENDING, "observation_quantity_missing")
    period_error = _same_period(observation.period, allocation.period)
    if period_error:
        status = EVReconciliationStatus.PENDING if period_error.endswith("missing") else EVReconciliationStatus.CONFLICT
        return _decision(status, period_error)

    if allocation.target == ReconciliationTarget.HOUSEHOLD_ELECTRICITY:
        link = household_link_context
        if allocation.household_electricity_observation_ref is None:
            return _decision(EVReconciliationStatus.PENDING, "household_observation_link_missing")
        if link is None:
            return _decision(EVReconciliationStatus.PENDING, "household_link_not_server_resolved")
        if link.observation_ref != allocation.household_electricity_observation_ref:
            return _decision(EVReconciliationStatus.CONFLICT, "household_link_reference_mismatch")
        if link.owner_scope != authenticated_owner_scope:
            return _decision(EVReconciliationStatus.CONFLICT, "household_link_owner_scope_mismatch")
        link_period_error = _same_period(observation.period, link.period)
        if link_period_error:
            status = EVReconciliationStatus.PENDING if link_period_error.endswith("missing") else EVReconciliationStatus.CONFLICT
            return _decision(status, link_period_error)
        if not allocation.meter_boundary_ref or not allocation.billing_boundary_ref:
            return _decision(EVReconciliationStatus.PENDING, "meter_or_billing_boundary_missing")
        if (
            link.meter_boundary_ref != allocation.meter_boundary_ref
            or link.billing_boundary_ref != allocation.billing_boundary_ref
        ):
            return _decision(EVReconciliationStatus.CONFLICT, "meter_or_billing_boundary_mismatch")
        if current_linked_revision is None:
            return _decision(EVReconciliationStatus.PENDING, "linked_revision_unverified")
        if current_linked_revision != link.revision:
            return _decision(EVReconciliationStatus.CONFLICT, "linked_observation_revision_stale")
    elif allocation.target == ReconciliationTarget.STANDALONE:
        if allocation.inclusion_status != EVInclusionStatus.EXCLUDED:
            return _decision(EVReconciliationStatus.CONFLICT, "standalone_target_requires_excluded_status")
        if not allocation.meter_boundary_ref or not allocation.billing_boundary_ref:
            return _decision(EVReconciliationStatus.PENDING, "meter_or_billing_boundary_missing")
    else:
        return _decision(EVReconciliationStatus.CONFLICT, "unsupported_reconciliation_target")

    included = allocation.included_kwh
    excluded = allocation.excluded_kwh
    measured = observation.quantity_kwh
    places = allocation.source_precision_decimal_places
    if included is None or excluded is None:
        return _decision(EVReconciliationStatus.PENDING, "allocation_portions_missing")
    if places is None:
        return _decision(EVReconciliationStatus.PENDING, "instrument_resolution_unverified")
    if not _matches_instrument_resolution((measured, included, excluded), places):
        return _decision(EVReconciliationStatus.CONFLICT, "quantity_not_multiple_of_verified_instrument_resolution")
    if not _exact_sum_equals(included, excluded, measured):
        return _decision(EVReconciliationStatus.CONFLICT, "allocation_split_does_not_match_measured_quantity")
    if allocation.inclusion_status == EVInclusionStatus.INCLUDED:
        if included != measured or excluded != 0:
            return _decision(EVReconciliationStatus.CONFLICT, "included_allocation_quantities_conflict")
        return _decision(
            EVReconciliationStatus.RECONCILED,
            "already_represented_in_household_electricity",
            candidate=Decimal("0"),
            calculation=EVCalculationEligibility.NOT_CALCULATED,
        )
    if allocation.inclusion_status == EVInclusionStatus.EXCLUDED:
        if included != 0 or excluded != measured:
            return _decision(EVReconciliationStatus.CONFLICT, "excluded_allocation_quantities_conflict")
        return _decision(
            EVReconciliationStatus.RECONCILED,
            "unaccounted_kwh_candidate_only",
            candidate=excluded,
            calculation=EVCalculationEligibility.NOT_CALCULATED,
        )
    if allocation.inclusion_status == EVInclusionStatus.PARTIALLY_INCLUDED:
        return _decision(
            EVReconciliationStatus.RECONCILED,
            "excluded_portion_is_unaccounted_kwh_candidate_only",
            candidate=excluded,
            calculation=EVCalculationEligibility.NOT_CALCULATED,
        )
    return _decision(EVReconciliationStatus.PENDING, "unsupported_inclusion_status")
