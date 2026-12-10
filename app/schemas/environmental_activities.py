from calendar import monthrange
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.environmental_contract.contract import (
    ActivityUnit,
    MAX_REASONABLE_PETROL_CAR_MILEAGE_KM_PER_LITRE,
    MeasurementQuality,
    RoadVehicleType,
    TransportationActivityAnswer,
    TransportationActivityCode,
)


class WaterUseCategory(StrEnum):
    DRINKING = "drinking"
    COOKING = "cooking"
    BATHING = "bathing"
    LAUNDRY = "laundry"
    TOILET = "toilet"
    CLEANING = "cleaning"
    GARDENING = "gardening"
    OTHER = "other"


class WaterPeriodType(StrEnum):
    DAILY = "daily"
    MONTHLY = "monthly"


class WasteCategory(StrEnum):
    ORGANIC_WET = "organic_wet"
    DRY_RECYCLABLE = "dry_recyclable"
    PLASTIC = "plastic"
    PAPER = "paper"
    E_WASTE = "e_waste"


class WasteTreatment(StrEnum):
    RECYCLED = "recycled"
    COMPOSTED = "composted"
    DISPOSED = "disposed"
    REUSED = "reused"
    UNKNOWN = "unknown"


class WasteMaterialBreakdown(BaseModel):
    """Optional user-measured material weights; unallocated mass is never inferred."""
    model_config = ConfigDict(extra="forbid")

    paper_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    plastic_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    glass_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    metal_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    organic_wet_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    other_unclassified_kg: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)

    def measured_total(self) -> Decimal:
        return sum((value for value in self.model_dump().values() if value is not None), Decimal("0"))


class TransportationCapture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_date: date
    answer: TransportationActivityAnswer
    mileage_km_per_litre: Decimal | None = Field(default=None, gt=0, max_digits=8, decimal_places=3)

    @model_validator(mode="after")
    def require_observed_answer(self) -> "TransportationCapture":
        if self.answer.answer_status.value != "provided":
            raise ValueError("transportation entries require a provided activity observation")
        attrs = self.answer.attributes
        if self.answer.activity_code != TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE:
            raise ValueError("only personal road vehicle distance is supported")
        if attrs.vehicle_type not in {RoadVehicleType.TWO_WHEELER, RoadVehicleType.CAR}:
            raise ValueError("personal road distance supports only a 2-wheeler or car")
        if self.answer.quantity is None or self.answer.quantity.unit != ActivityUnit.VEHICLE_KILOMETRE:
            raise ValueError("personal road vehicle distance must use vehicle_km")
        requires_mileage = (
            self.answer.activity_code.value == "transportation.personal_road_vehicle_distance"
            and attrs.vehicle_type is not None and attrs.vehicle_type.value in {"two_wheeler", "car"}
            and attrs.powertrain is not None and attrs.powertrain.value == "petrol"
        )
        if requires_mileage and self.mileage_km_per_litre is None:
            raise ValueError("user-supplied mileage_km_per_litre is required for petrol car or two-wheeler distance estimates")
        if self.mileage_km_per_litre is not None and not requires_mileage:
            raise ValueError("mileage_km_per_litre is only supported for petrol car or two-wheeler distance estimates")
        if (attrs.vehicle_type is not None and attrs.vehicle_type.value == "car"
                and attrs.powertrain is not None and attrs.powertrain.value == "petrol"
                and self.mileage_km_per_litre is not None
                and self.mileage_km_per_litre > MAX_REASONABLE_PETROL_CAR_MILEAGE_KM_PER_LITRE):
            raise ValueError("petrol-car mileage must not exceed 100 km/L")
        return self


class WaterCapture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_start: date
    period_end: date
    period_type: WaterPeriodType
    # ALL is a reserved whole-use reporting scope, not a household-use category.
    category: WaterUseCategory | Literal["ALL"]
    quantity: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    unit: Literal["L", "kL"]
    measurement_quality: MeasurementQuality
    water_system: Literal["unknown", "bengaluru_centralized_2016_17"] = "unknown"

    @model_validator(mode="after")
    def validate_period_and_measurement(self) -> "WaterCapture":
        if self.period_end < self.period_start:
            raise ValueError("period_end must not precede period_start")
        if self.period_type == WaterPeriodType.DAILY and self.period_start != self.period_end:
            raise ValueError("daily readings must cover exactly one calendar date")
        if self.period_type == WaterPeriodType.MONTHLY:
            month_end = date(
                self.period_start.year,
                self.period_start.month,
                monthrange(self.period_start.year, self.period_start.month)[1],
            )
            if self.period_start.day != 1 or self.period_end != month_end:
                raise ValueError("monthly readings must cover one complete calendar month")
        if self.measurement_quality not in {
            MeasurementQuality.UTILITY_BILL,
            MeasurementQuality.METER_READING,
            MeasurementQuality.RECEIPT_INVOICE,
            MeasurementQuality.DIRECT_MEASUREMENT,
        }:
            raise ValueError("water tracking requires a recorded measurement source")
        return self


class WasteCapture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_date: date
    category: WasteCategory
    quantity: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    unit: Literal["kg"]
    treatment: WasteTreatment
    measurement_quality: MeasurementQuality
    waste_material_breakdown: WasteMaterialBreakdown | None = None

    @model_validator(mode="after")
    def validate_measurement_and_treatment(self) -> "WasteCapture":
        if self.measurement_quality not in {
            MeasurementQuality.RECEIPT_INVOICE,
            MeasurementQuality.DIRECT_MEASUREMENT,
        }:
            raise ValueError("waste tracking requires a recorded measurement source")
        if self.treatment == WasteTreatment.COMPOSTED and self.category != WasteCategory.ORGANIC_WET:
            raise ValueError("only organic/wet waste can be recorded as composted")
        if self.treatment == WasteTreatment.RECYCLED and self.category == WasteCategory.ORGANIC_WET:
            raise ValueError("organic/wet waste cannot be recorded as recycled")
        if (self.waste_material_breakdown is not None
                and self.waste_material_breakdown.measured_total() > self.quantity):
            raise ValueError("classified material weights cannot exceed total measured waste")
        return self


class WastePreview(BaseModel):
    """Validated preview input that permits unsupported pairs to return unavailable."""
    model_config = ConfigDict(extra="forbid")

    activity_date: date
    category: WasteCategory
    quantity: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    unit: Literal["kg"]
    treatment: WasteTreatment
    measurement_quality: MeasurementQuality
    waste_material_breakdown: WasteMaterialBreakdown | None = None

    @model_validator(mode="after")
    def validate_measurement(self) -> "WastePreview":
        if self.measurement_quality not in {MeasurementQuality.RECEIPT_INVOICE, MeasurementQuality.DIRECT_MEASUREMENT}:
            raise ValueError("waste tracking requires a recorded measurement source")
        if (self.waste_material_breakdown is not None
                and self.waste_material_breakdown.measured_total() > self.quantity):
            raise ValueError("classified material weights cannot exceed total measured waste")
        return self


class EnvironmentalActivityEntry(BaseModel):
    id: str
    module: Literal["transportation", "water", "waste"]
    period_start: date
    period_end: date
    payload: dict[str, object]
    measurement_scope: Literal["whole_use_total", "category_specific"] | None = None
    calculation_status: Literal["calculated", "estimated", "unavailable", "unknown", "not_applicable"] = "unavailable"
    calculation_reason: str | None = None
    calculation_result: dict[str, object] | None = None


class EnvironmentalActivityEntries(BaseModel):
    entries: list[EnvironmentalActivityEntry]
