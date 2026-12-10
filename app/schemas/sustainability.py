from calendar import monthrange
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.environmental_activities import WasteMaterialBreakdown

from app.environmental_contract.contract import MAX_REASONABLE_PETROL_CAR_MILEAGE_KM_PER_LITRE


AnswerStatus = Literal["provided", "unknown", "not_applicable"]
HabitAnswer = Literal["yes", "no", "unknown", "not_applicable"]
SustainabilityCategory = Literal["electricity", "transportation", "water", "waste"]


class PersonalProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    household_size: int | None = Field(default=None, ge=1, le=30)
    general_location: str | None = Field(default=None, max_length=120)
    living_arrangement: Literal["alone", "shared", "family", "other", "unknown"] = "unknown"


class WasteMaterialTreatment(BaseModel):
    """A user-reported material mass and its actual/unknown treatment path."""
    model_config = ConfigDict(extra="forbid")

    material: Literal["paper_cardboard", "plastic", "glass", "metal", "organic_wet", "other_unknown"]
    quantity_kg: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    treatment: Literal["recycling", "landfill", "incineration", "composting", "unknown"]

    @model_validator(mode="after")
    def validate_treatment_for_material(self) -> "WasteMaterialTreatment":
        if self.treatment == "composting" and self.material != "organic_wet":
            raise ValueError("composting is only supported for explicitly measured organic/wet waste")
        return self


class CategoryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AnswerStatus
    quantity: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    unit: str | None = Field(default=None, min_length=1, max_length=40)
    activity_code: str | None = Field(default=None, min_length=1, max_length=100)
    # Optional, category-specific inputs keep older assessment payloads readable.
    fuel_type: Literal["petrol", "diesel", "cng"] | None = None
    vehicle_type: Literal["two_wheeler", "car"] | None = None
    fuel_efficiency_km_per_litre: Decimal | None = Field(default=None, gt=0, max_digits=8, decimal_places=3)
    ev_charging_in_household_electricity: Literal["yes", "no", "unknown"] | None = None
    water_system: Literal["bengaluru_centralized_2016_17", "unknown"] | None = None
    waste_category: Literal["organic_wet", "dry_recyclable", "plastic", "paper", "e_waste"] | None = None
    waste_treatment: Literal["recycled", "composted", "disposed", "reused", "unknown"] | None = None
    waste_material_breakdown: WasteMaterialBreakdown | None = None
    waste_material_treatments: list[WasteMaterialTreatment] | None = Field(default=None, max_length=6)

    @model_validator(mode="after")
    def validate_answer(self) -> "CategoryAnswer":
        if self.status != "provided":
            if any((self.quantity is not None, self.unit is not None, self.activity_code is not None,
                    self.fuel_type is not None, self.vehicle_type is not None,
                    self.fuel_efficiency_km_per_litre is not None, self.water_system is not None,
                    self.ev_charging_in_household_electricity is not None,
                    self.waste_category is not None, self.waste_treatment is not None,
                    self.waste_material_breakdown is not None, self.waste_material_treatments is not None)):
                raise ValueError("unknown and not-applicable answers cannot include a quantity or unit")
            return self
        if self.quantity is None or self.unit is None:
            raise ValueError("provided answers require a measured quantity and unit")
        if self.fuel_type is not None and self.activity_code not in {
            "transportation.road_fuel_consumed", "transportation.personal_road_vehicle_distance",
        }:
            raise ValueError("fuel_type is only valid for road fuel or personal road-vehicle distance")
        if self.vehicle_type is not None and self.activity_code != "transportation.personal_road_vehicle_distance":
            raise ValueError("vehicle_type is only valid for personal road-vehicle distance")
        if self.fuel_efficiency_km_per_litre is not None and not (
            self.activity_code == "transportation.personal_road_vehicle_distance"
            and self.vehicle_type in {"two_wheeler", "car"} and self.fuel_type == "petrol"
        ):
            raise ValueError("fuel efficiency is only supported for petrol car or two-wheeler distance")
        if (self.vehicle_type == "car" and self.fuel_type == "petrol"
                and self.fuel_efficiency_km_per_litre is not None
                and self.fuel_efficiency_km_per_litre > MAX_REASONABLE_PETROL_CAR_MILEAGE_KM_PER_LITRE):
            raise ValueError("petrol-car mileage must not exceed 100 km/L")
        if (self.ev_charging_in_household_electricity is not None
                and self.activity_code != "transportation.ev_charging_electricity"):
            raise ValueError("EV electricity-inclusion detail is only valid for EV charging")
        if self.activity_code == "transportation.road_fuel_consumed" and self.fuel_type is None:
            raise ValueError("measured road fuel requires a fuel type")
        if self.vehicle_type == "two_wheeler" and self.fuel_type not in (None, "petrol"):
            raise ValueError("this distance-based two-wheeler estimate currently supports petrol only")
        if self.water_system is not None and self.water_system != "unknown" and self.unit != "L":
            raise ValueError("water-system benchmark requires a measured quantity in litres")
        if (self.waste_category is None) != (self.waste_treatment is None):
            raise ValueError("waste category and treatment must be selected together")
        if self.waste_category is not None and self.unit != "kg":
            raise ValueError("waste category and treatment require kilograms")
        if self.waste_material_treatments is not None:
            if self.unit != "kg":
                raise ValueError("waste material treatments require kilograms")
            materials = [entry.material for entry in self.waste_material_treatments]
            if len(materials) != len(set(materials)):
                raise ValueError("each material may be entered only once per assessment")
            if self.waste_category is not None or self.waste_material_breakdown is not None:
                raise ValueError("use either per-material treatments or legacy waste category/breakdown fields, not both")
        return self


class AssessmentAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    electricity: CategoryAnswer
    transportation: CategoryAnswer
    water: CategoryAnswer
    waste: CategoryAnswer

    @model_validator(mode="after")
    def validate_category_units(self) -> "AssessmentAnswers":
        for category, answer, expected_unit in (
            ("electricity", self.electricity, "kWh"),
            ("water", self.water, "L"),
            ("waste", self.waste, "kg"),
        ):
            if answer.status == "provided" and answer.unit != expected_unit:
                raise ValueError(f"{category} quantity must use {expected_unit}")
            if answer.activity_code is not None:
                raise ValueError(f"{category} answer does not accept an activity code")
        if (self.electricity.fuel_type or self.electricity.vehicle_type or self.electricity.fuel_efficiency_km_per_litre or self.electricity.ev_charging_in_household_electricity
                or self.electricity.water_system or self.electricity.waste_category or self.electricity.waste_treatment
                or self.electricity.waste_material_breakdown is not None or self.electricity.waste_material_treatments is not None):
            raise ValueError("electricity answer does not accept transport, water, or waste details")
        if (self.water.fuel_type or self.water.vehicle_type or self.water.fuel_efficiency_km_per_litre or self.water.ev_charging_in_household_electricity
                or self.water.waste_category or self.water.waste_treatment or self.water.waste_material_breakdown is not None
                or self.water.waste_material_treatments is not None):
            raise ValueError("water answer does not accept transport or waste details")
        if (self.waste.fuel_type or self.waste.vehicle_type or self.waste.fuel_efficiency_km_per_litre or self.waste.ev_charging_in_household_electricity or self.waste.water_system):
            raise ValueError("waste answer does not accept transport or water details")
        if self.waste.waste_material_breakdown is not None:
            breakdown_total = self.waste.waste_material_breakdown.measured_total()
            if self.waste.status != "provided" or self.waste.unit != "kg":
                raise ValueError("waste material weights require a provided kilogram measurement")
            if breakdown_total > self.waste.quantity:
                raise ValueError("known waste material weights cannot exceed the measured total")
        if self.waste.waste_material_treatments is not None:
            treatment_total = sum((entry.quantity_kg for entry in self.waste.waste_material_treatments), Decimal("0"))
            if self.waste.status != "provided" or self.waste.unit != "kg":
                raise ValueError("waste material treatments require a provided kilogram measurement")
            if treatment_total > self.waste.quantity:
                raise ValueError("waste material treatment quantities cannot exceed the measured total")

        answer = self.transportation
        if (answer.water_system is not None or answer.waste_category is not None or answer.waste_treatment is not None
                or answer.waste_material_breakdown is not None or answer.waste_material_treatments is not None):
            raise ValueError("transportation answer does not accept water or waste details")
        if answer.status == "provided":
            if answer.activity_code != "transportation.personal_road_vehicle_distance":
                raise ValueError("only personal road-vehicle distance is supported for transportation assessments")
            if answer.unit != "vehicle_km":
                raise ValueError("personal road-vehicle distance must use vehicle_km")
            if answer.vehicle_type is not None and answer.vehicle_type not in {"two_wheeler", "car"}:
                raise ValueError("road vehicle type must be 2-wheeler or Car")
            if (answer.vehicle_type == "car" and answer.fuel_type == "petrol"
                    and answer.fuel_efficiency_km_per_litre is None):
                raise ValueError("user-supplied mileage is required for petrol-car distance estimates")
        elif answer.activity_code is not None:
            raise ValueError("unknown and not-applicable transportation answers cannot include an activity code")
        elif answer.fuel_type is not None:
            raise ValueError("unknown and not-applicable transportation answers cannot include a fuel type")
        elif answer.vehicle_type is not None or answer.fuel_efficiency_km_per_litre is not None:
            raise ValueError("unknown and not-applicable transportation answers cannot include vehicle or mileage details")
        elif answer.ev_charging_in_household_electricity is not None:
            raise ValueError("unknown and not-applicable transportation answers cannot include EV charging details")
        if answer.status != "provided" and any((answer.water_system, answer.waste_category, answer.waste_treatment, answer.waste_material_treatments)):
            raise ValueError("unknown and not-applicable transportation answers cannot include category details")
        return self


class LifestyleHabits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uses_led_lighting: HabitAnswer = "unknown"
    public_transport_available: HabitAnswer = "unknown"
    known_water_leak: HabitAnswer = "unknown"
    separates_waste: HabitAnswer = "unknown"


class PersonalAssessmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_start: date
    period_end: date
    profile: PersonalProfile
    answers: AssessmentAnswers
    habits: LifestyleHabits = Field(default_factory=LifestyleHabits)

    @model_validator(mode="after")
    def validate_period(self) -> "PersonalAssessmentCreate":
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        if self.answers.water.water_system == "bengaluru_centralized_2016_17" and not (
            self.profile.general_location and "bengaluru" in self.profile.general_location.casefold()
        ):
            raise ValueError("the Bengaluru water-system benchmark requires a Bengaluru general location")
        return self


class MonthlyCheckinCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month_start: date
    answers: AssessmentAnswers
    recommendation_statuses: dict[str, Literal["not_started", "in_progress", "implemented", "discontinued"]] = Field(default_factory=dict)
    implementation_frequency: Literal["not_applicable", "rarely", "sometimes", "often", "consistently", "unknown"] = "unknown"
    obstacles: str | None = Field(default=None, max_length=2000)
    progress_notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_month(self) -> "MonthlyCheckinCreate":
        if self.month_start.day != 1:
            raise ValueError("month_start must be the first calendar day of a month")
        # Keep month validation explicit and future-proof; the date is the canonical interval start.
        monthrange(self.month_start.year, self.month_start.month)
        return self


class RecommendationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["not_started", "in_progress", "implemented", "discontinued"]
    implementation_start_date: date | None = None
    completion_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_dates(self) -> "RecommendationUpdate":
        if self.implementation_start_date and self.completion_date and self.completion_date < self.implementation_start_date:
            raise ValueError("completion_date must not precede implementation_start_date")
        if self.status == "implemented" and self.completion_date is None:
            raise ValueError("implemented recommendations require a completion_date")
        return self
