"""Strict Pydantic contract for environmental activity capture.

This module defines data shape and coverage only. It deliberately does not
perform emissions or other environmental impact calculations.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


CONTRACT_VERSION = "4a.1"
INSTRUMENT_VERSION = "household-activity-capture.1"
ACTIVITY_CATALOG_VERSION = "ecotrack-activity-catalog.1"
COVERAGE_SCOPE_VERSION = "household-capture-scope.1"
TRANSPORT_ACTIVITY_CATALOG_VERSION = "ecotrack-activity-catalog.2"
TRANSPORT_INSTRUMENT_VERSION = "transport-activity-capture.1"
TRANSPORT_COVERAGE_SCOPE_VERSION = "transport-questionnaire-scope.1"

# A defensive input ceiling only; this is never used as a default mileage.
MAX_REASONABLE_PETROL_CAR_MILEAGE_KM_PER_LITRE = Decimal("100")


class EnvironmentalModule(StrEnum):
    ENERGY = "energy"
    TRANSPORTATION = "transportation"
    FOOD = "food_and_kitchen_waste"
    PACKAGING = "packaging_and_recyclables"
    TEXTILES_EWASTE = "clothing_textiles_and_ewaste"
    WATER = "water_and_wastewater"
    GARDEN = "garden_and_organic_waste"
    SPECIAL_WASTE = "special_waste"


class ActivityCode(StrEnum):
    ENERGY_ELECTRICITY = "energy.grid_electricity"
    ENERGY_COOKING_FUEL = "energy.cooking_fuel"
    TRANSPORT_PERSONAL_DISTANCE = "transportation.personal_vehicle_distance"
    TRANSPORT_PUBLIC_DISTANCE = "transportation.public_transport_distance"
    FOOD_DISCARDED = "food.food_discarded"
    FOOD_TREATMENT = "food.kitchen_waste_treatment"
    PACKAGING_PLASTIC = "packaging.plastic_discarded"
    PACKAGING_PAPER = "packaging.paper_cardboard_discarded"
    TEXTILES_PURCHASE = "textiles.clothing_purchased"
    EWASTE_DISCARDED = "textiles.ewaste_discarded"
    WATER_SUPPLY = "water.household_water_supplied"
    WASTEWATER_PATHWAY = "water.wastewater_pathway"
    GARDEN_TRIMMINGS = "garden.trimmings_discarded"
    GARDEN_TREATMENT = "garden.organic_waste_treatment"
    SPECIAL_COOKING_OIL = "special_waste.used_cooking_oil"
    SPECIAL_HAZARDOUS = "special_waste.household_hazardous_waste"


class TransportationActivityCode(StrEnum):
    PERSONAL_ROAD_VEHICLE_DISTANCE = "transportation.personal_road_vehicle_distance"
    ROAD_FUEL_CONSUMED = "transportation.road_fuel_consumed"
    EV_CHARGING_ELECTRICITY = "transportation.ev_charging_electricity"
    PUBLIC_INTRACITY_BUS_PASSENGER_DISTANCE = "transportation.public_intracity_bus_passenger_distance"
    PRIVATE_SHARED_BUS_PASSENGER_DISTANCE = "transportation.private_shared_bus_passenger_distance"
    METRO_MRTS_PASSENGER_DISTANCE = "transportation.metro_mrts_passenger_distance"
    INDIAN_RAILWAYS_PASSENGER_DISTANCE = "transportation.indian_railways_passenger_distance"
    DOMESTIC_AVIATION_PASSENGER_DISTANCE = "transportation.domestic_aviation_passenger_distance"
    INTERNATIONAL_AVIATION_PASSENGER_DISTANCE = "transportation.international_aviation_passenger_distance"
    TAXI_RIDE_HAILING_PASSENGER_DISTANCE = "transportation.taxi_ride_hailing_passenger_distance"
    WALKING_DISTANCE = "transportation.walking_distance"
    CYCLING_DISTANCE = "transportation.cycling_distance"


class RoadVehicleType(StrEnum):
    TWO_WHEELER = "two_wheeler"
    CAR = "car"
    BUS = "bus"
    OTHER = "other_supported_vehicle"
    UNKNOWN = "unknown"


class RoadFuelType(StrEnum):
    PETROL = "petrol"
    DIESEL = "diesel"
    CNG = "cng"
    OTHER = "other"
    UNKNOWN = "unknown"


class VehiclePowertrain(StrEnum):
    PETROL = "petrol"
    DIESEL = "diesel"
    CNG = "cng"
    BATTERY_ELECTRIC = "battery_electric"
    HYBRID = "hybrid"
    OTHER = "other"
    UNKNOWN = "unknown"


class HybridClassification(StrEnum):
    PLUG_IN = "plug_in_hybrid"
    NON_PLUG_IN = "non_plug_in_hybrid"
    UNKNOWN = "unknown"


class PublicTransportService(StrEnum):
    INTRACITY_PUBLIC_BUS = "intracity_public_bus"
    INTERCITY_BUS = "intercity_bus"
    BRT = "brt"
    PRIVATE_SHARED_BUS = "private_or_shared_bus"
    METRO_MRTS = "metro_mrts"
    SUBURBAN_RAIL = "suburban_rail"
    NON_SUBURBAN_RAIL = "non_suburban_rail"
    DOMESTIC_AVIATION = "domestic_aviation"
    INTERNATIONAL_AVIATION = "international_aviation"
    TAXI_RIDE_HAILING = "taxi_ride_hailing"


class ChargingElectricityInclusion(StrEnum):
    INCLUDED = "included_in_household_electricity"
    NOT_INCLUDED = "not_included_in_household_electricity"
    UNKNOWN = "unknown"


class ActivityUnit(StrEnum):
    KWH = "kWh"
    LITRE = "L"
    CUBIC_METRE = "m3"
    KILOGRAM = "kg"
    GRAM = "g"
    KILOMETRE = "km"
    PASSENGER_KILOMETRE = "passenger_km"
    VEHICLE_KILOMETRE = "vehicle_km"
    ITEM = "item"
    PERSON_DAY = "person_day"


class MeasurementQuality(StrEnum):
    UTILITY_BILL = "utility_bill"
    METER_READING = "meter_reading"
    RECEIPT_INVOICE = "receipt_or_invoice"
    DIRECT_MEASUREMENT = "direct_measurement"
    USER_ESTIMATE = "user_estimate"
    OTHER_DOCUMENTED = "other_documented_evidence"
    UNKNOWN = "unknown"


class AnswerStatus(StrEnum):
    PROVIDED = "provided"
    UNKNOWN = "unknown"
    SKIPPED = "skipped"
    NOT_APPLICABLE = "not_applicable"
    NOT_MEASURED = "not_measured"


class CalculationStatus(StrEnum):
    CALCULATED = "calculated"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"
    NOT_CALCULATED = "not_calculated"


class ResultMetric(StrEnum):
    CO2 = "co2"
    CO2E = "co2e"
    WATER_VOLUME = "water_volume"
    WASTE_MASS = "waste_mass"
    ACTIVITY_QUANTITY = "activity_quantity"


class ResultUnit(StrEnum):
    KG_CO2 = "kgCO2"
    KG_CO2E = "kgCO2e"
    LITRE = "L"
    CUBIC_METRE = "m3"
    KILOGRAM = "kg"
    GRAM = "g"
    KILOMETRE = "km"
    PASSENGER_KILOMETRE = "passenger_km"
    VEHICLE_KILOMETRE = "vehicle_km"
    ITEM = "item"
    PERSON_DAY = "person_day"


class DisposalPathway(StrEnum):
    MUNICIPAL_MIXED_WASTE = "municipal_mixed_waste"
    MUNICIPAL_SEGREGATED_COLLECTION = "municipal_segregated_collection"
    RECYCLING = "recycling"
    REUSE_OR_DONATION = "reuse_or_donation"
    HOME_COMPOST = "home_compost"
    COMMUNITY_COMPOST = "community_compost"
    ANAEROBIC_DIGESTION = "anaerobic_digestion"
    LANDFILL = "landfill"
    INCINERATION = "incineration"
    AUTHORIZED_COLLECTION = "authorized_collection"
    DRAIN_OR_SEWER = "drain_or_sewer"
    OTHER_DOCUMENTED = "other_documented_pathway"
    UNKNOWN = "unknown"


class ActivityDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: ActivityCode
    module: EnvironmentalModule
    display_name: str = Field(min_length=1, max_length=120)
    allowed_units: tuple[ActivityUnit, ...]
    pathway_required: bool = False
    allowed_pathways: tuple[DisposalPathway, ...] = ()
    measurement_quality_options: tuple[MeasurementQuality, ...] = tuple(MeasurementQuality)
    enabled_for_collection: bool = True
    approved_calculation_method: bool = False

    @model_validator(mode="after")
    def validate_pathway_definition(self) -> "ActivityDefinition":
        if self.pathway_required and not self.allowed_pathways:
            raise ValueError("pathway-required activities need controlled pathway options")
        if not self.pathway_required and self.allowed_pathways:
            raise ValueError("pathway options require pathway_required=True")
        return self


_RECYCLABLE_PATHS = (
    DisposalPathway.MUNICIPAL_SEGREGATED_COLLECTION,
    DisposalPathway.RECYCLING,
    DisposalPathway.MUNICIPAL_MIXED_WASTE,
    DisposalPathway.LANDFILL,
    DisposalPathway.INCINERATION,
    DisposalPathway.UNKNOWN,
    DisposalPathway.OTHER_DOCUMENTED,
)
_ORGANIC_PATHS = (
    DisposalPathway.HOME_COMPOST,
    DisposalPathway.COMMUNITY_COMPOST,
    DisposalPathway.ANAEROBIC_DIGESTION,
    DisposalPathway.MUNICIPAL_MIXED_WASTE,
    DisposalPathway.LANDFILL,
    DisposalPathway.INCINERATION,
    DisposalPathway.UNKNOWN,
    DisposalPathway.OTHER_DOCUMENTED,
)


_DEFINITIONS = (
    ActivityDefinition(code=ActivityCode.ENERGY_ELECTRICITY, module=EnvironmentalModule.ENERGY, display_name="Grid electricity used", allowed_units=(ActivityUnit.KWH,)),
    ActivityDefinition(code=ActivityCode.ENERGY_COOKING_FUEL, module=EnvironmentalModule.ENERGY, display_name="Household cooking fuel used", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.LITRE, ActivityUnit.CUBIC_METRE)),
    ActivityDefinition(code=ActivityCode.TRANSPORT_PERSONAL_DISTANCE, module=EnvironmentalModule.TRANSPORTATION, display_name="Personal vehicle distance", allowed_units=(ActivityUnit.VEHICLE_KILOMETRE,)),
    ActivityDefinition(code=ActivityCode.TRANSPORT_PUBLIC_DISTANCE, module=EnvironmentalModule.TRANSPORTATION, display_name="Public transport passenger distance", allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,)),
    ActivityDefinition(code=ActivityCode.FOOD_DISCARDED, module=EnvironmentalModule.FOOD, display_name="Food discarded", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.GRAM)),
    ActivityDefinition(code=ActivityCode.FOOD_TREATMENT, module=EnvironmentalModule.FOOD, display_name="Kitchen waste treatment pathway", allowed_units=(ActivityUnit.KILOGRAM,), pathway_required=True, allowed_pathways=_ORGANIC_PATHS),
    ActivityDefinition(code=ActivityCode.PACKAGING_PLASTIC, module=EnvironmentalModule.PACKAGING, display_name="Plastic packaging discarded", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.GRAM), pathway_required=True, allowed_pathways=_RECYCLABLE_PATHS),
    ActivityDefinition(code=ActivityCode.PACKAGING_PAPER, module=EnvironmentalModule.PACKAGING, display_name="Paper and cardboard discarded", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.GRAM), pathway_required=True, allowed_pathways=_RECYCLABLE_PATHS),
    ActivityDefinition(code=ActivityCode.TEXTILES_PURCHASE, module=EnvironmentalModule.TEXTILES_EWASTE, display_name="Clothing or textile items acquired", allowed_units=(ActivityUnit.ITEM, ActivityUnit.KILOGRAM)),
    ActivityDefinition(code=ActivityCode.EWASTE_DISCARDED, module=EnvironmentalModule.TEXTILES_EWASTE, display_name="Electronic waste discarded", allowed_units=(ActivityUnit.ITEM, ActivityUnit.KILOGRAM), pathway_required=True, allowed_pathways=(DisposalPathway.AUTHORIZED_COLLECTION, DisposalPathway.REUSE_OR_DONATION, DisposalPathway.MUNICIPAL_MIXED_WASTE, DisposalPathway.UNKNOWN, DisposalPathway.OTHER_DOCUMENTED)),
    ActivityDefinition(code=ActivityCode.WATER_SUPPLY, module=EnvironmentalModule.WATER, display_name="Household water supplied", allowed_units=(ActivityUnit.CUBIC_METRE, ActivityUnit.LITRE)),
    ActivityDefinition(code=ActivityCode.WASTEWATER_PATHWAY, module=EnvironmentalModule.WATER, display_name="Wastewater treatment or discharge pathway", allowed_units=(ActivityUnit.CUBIC_METRE,), pathway_required=True, allowed_pathways=(DisposalPathway.DRAIN_OR_SEWER, DisposalPathway.OTHER_DOCUMENTED, DisposalPathway.UNKNOWN)),
    ActivityDefinition(code=ActivityCode.GARDEN_TRIMMINGS, module=EnvironmentalModule.GARDEN, display_name="Garden trimmings discarded", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.GRAM)),
    ActivityDefinition(code=ActivityCode.GARDEN_TREATMENT, module=EnvironmentalModule.GARDEN, display_name="Garden waste treatment pathway", allowed_units=(ActivityUnit.KILOGRAM,), pathway_required=True, allowed_pathways=_ORGANIC_PATHS),
    ActivityDefinition(code=ActivityCode.SPECIAL_COOKING_OIL, module=EnvironmentalModule.SPECIAL_WASTE, display_name="Used cooking oil discarded", allowed_units=(ActivityUnit.LITRE, ActivityUnit.KILOGRAM), pathway_required=True, allowed_pathways=(DisposalPathway.AUTHORIZED_COLLECTION, DisposalPathway.DRAIN_OR_SEWER, DisposalPathway.OTHER_DOCUMENTED, DisposalPathway.UNKNOWN)),
    ActivityDefinition(code=ActivityCode.SPECIAL_HAZARDOUS, module=EnvironmentalModule.SPECIAL_WASTE, display_name="Household hazardous waste handed over", allowed_units=(ActivityUnit.KILOGRAM, ActivityUnit.ITEM), pathway_required=True, allowed_pathways=(DisposalPathway.AUTHORIZED_COLLECTION, DisposalPathway.MUNICIPAL_MIXED_WASTE, DisposalPathway.UNKNOWN, DisposalPathway.OTHER_DOCUMENTED)),
)

ACTIVITY_CATALOG: dict[ActivityCode, ActivityDefinition] = {
    definition.code: definition for definition in _DEFINITIONS
}


class TransportationActivityDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: TransportationActivityCode
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=400)
    allowed_units: tuple[ActivityUnit, ...]
    allowed_attribute_fields: tuple[str, ...] = ()
    required_attribute_fields: tuple[str, ...] = ()
    allowed_services: tuple[PublicTransportService, ...] = ()
    measurement_quality_options: tuple[MeasurementQuality, ...] = tuple(MeasurementQuality)
    enabled_for_collection: bool = True
    approved_calculation_method: bool = False


class TransportationAttributes(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vehicle_type: RoadVehicleType | None = None
    fuel_type: RoadFuelType | None = None
    powertrain: VehiclePowertrain | None = None
    hybrid_classification: HybridClassification | None = None
    service: PublicTransportService | None = None
    charging_included_in_household_electricity: ChargingElectricityInclusion | None = None


_INTRACITY_BUS = (PublicTransportService.INTRACITY_PUBLIC_BUS,)
_PRIVATE_SHARED_BUS = (
    PublicTransportService.INTERCITY_BUS,
    PublicTransportService.BRT,
    PublicTransportService.PRIVATE_SHARED_BUS,
)

_TRANSPORT_DEFINITIONS = (
    TransportationActivityDefinition(
        code=TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE,
        display_name="Personal road-vehicle distance",
        description="Distance travelled by a personal road vehicle; vehicle kilometres are not passenger kilometres.",
        allowed_units=(ActivityUnit.VEHICLE_KILOMETRE,),
        allowed_attribute_fields=("vehicle_type", "powertrain", "hybrid_classification"),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.ROAD_FUEL_CONSUMED,
        display_name="Road fuel consumed",
        description="Measured road-vehicle fuel quantity; volume and mass remain distinct units.",
        allowed_units=(ActivityUnit.LITRE, ActivityUnit.KILOGRAM),
        allowed_attribute_fields=("vehicle_type", "fuel_type"),
        required_attribute_fields=("fuel_type",),
        measurement_quality_options=(MeasurementQuality.RECEIPT_INVOICE, MeasurementQuality.DIRECT_MEASUREMENT, MeasurementQuality.USER_ESTIMATE, MeasurementQuality.OTHER_DOCUMENTED, MeasurementQuality.UNKNOWN),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.EV_CHARGING_ELECTRICITY,
        display_name="Electric-vehicle charging electricity",
        description="Observed electricity used for vehicle charging. Distance is never converted to charging energy.",
        allowed_units=(ActivityUnit.KWH,),
        allowed_attribute_fields=("charging_included_in_household_electricity",),
        required_attribute_fields=("charging_included_in_household_electricity",),
        measurement_quality_options=(MeasurementQuality.METER_READING, MeasurementQuality.UTILITY_BILL, MeasurementQuality.RECEIPT_INVOICE, MeasurementQuality.DIRECT_MEASUREMENT, MeasurementQuality.USER_ESTIMATE, MeasurementQuality.OTHER_DOCUMENTED, MeasurementQuality.UNKNOWN),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.PUBLIC_INTRACITY_BUS_PASSENGER_DISTANCE,
        display_name="Public intracity bus passenger distance",
        description="Passenger travel on an intracity public bus service.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=_INTRACITY_BUS,
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.PRIVATE_SHARED_BUS_PASSENGER_DISTANCE,
        display_name="Private or shared bus passenger distance",
        description="Passenger distance on a private/shared or intercity bus service; no occupancy allocation is inferred.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=_PRIVATE_SHARED_BUS,
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.METRO_MRTS_PASSENGER_DISTANCE,
        display_name="Metro/MRTS passenger distance",
        description="Passenger distance on a metro or mass rapid transit service; kept distinct from Indian Railways.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=(PublicTransportService.METRO_MRTS,),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.INDIAN_RAILWAYS_PASSENGER_DISTANCE,
        display_name="Indian Railways passenger distance",
        description="Passenger distance on suburban or non-suburban Indian Railways service, excluding metro/MRTS.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=(PublicTransportService.SUBURBAN_RAIL, PublicTransportService.NON_SUBURBAN_RAIL),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.DOMESTIC_AVIATION_PASSENGER_DISTANCE,
        display_name="Domestic passenger aviation distance",
        description="Passenger distance on a domestic flight segment.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=(PublicTransportService.DOMESTIC_AVIATION,),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.INTERNATIONAL_AVIATION_PASSENGER_DISTANCE,
        display_name="International passenger aviation distance",
        description="Passenger distance on an international flight segment; distinct from domestic aviation.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=(PublicTransportService.INTERNATIONAL_AVIATION,),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.TAXI_RIDE_HAILING_PASSENGER_DISTANCE,
        display_name="Taxi or ride-hailing passenger distance",
        description="Passenger distance for a taxi/ride-hailing trip; occupancy and empty mileage are not inferred.",
        allowed_units=(ActivityUnit.PASSENGER_KILOMETRE,),
        allowed_attribute_fields=("service",),
        required_attribute_fields=("service",),
        allowed_services=(PublicTransportService.TAXI_RIDE_HAILING,),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.WALKING_DISTANCE,
        display_name="Walking distance",
        description="Reported walking activity only; no avoided-emissions credit is calculated.",
        allowed_units=(ActivityUnit.KILOMETRE,),
    ),
    TransportationActivityDefinition(
        code=TransportationActivityCode.CYCLING_DISTANCE,
        display_name="Cycling distance",
        description="Reported cycling activity only; no avoided-emissions credit is calculated.",
        allowed_units=(ActivityUnit.KILOMETRE,),
    ),
)

TRANSPORTATION_ACTIVITY_CATALOG: dict[TransportationActivityCode, TransportationActivityDefinition] = {
    definition.code: definition for definition in _TRANSPORT_DEFINITIONS
}


class TransportationActivityAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    activity_code: TransportationActivityCode
    answer_status: AnswerStatus
    quantity: ActivityQuantity | None = None
    measurement_quality: MeasurementQuality | None = None
    attributes: TransportationAttributes = Field(default_factory=TransportationAttributes)
    evidence_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_against_transport_catalog(self) -> "TransportationActivityAnswer":
        definition = TRANSPORTATION_ACTIVITY_CATALOG[self.activity_code]
        if not definition.enabled_for_collection:
            raise ValueError("transportation activity is not enabled for data collection")
        if self.answer_status != AnswerStatus.PROVIDED:
            if self.quantity is not None or self.measurement_quality is not None or self.attributes.model_fields_set:
                raise ValueError("non-provided transportation answers cannot contain quantity, quality, or attributes")
            return self
        if self.quantity is None:
            raise ValueError("provided transportation answers require a quantity")
        if self.quantity.unit not in definition.allowed_units:
            raise ValueError("unit is not allowed for this transportation activity")
        if self.measurement_quality is None:
            raise ValueError("provided transportation answers require measurement quality")
        if self.measurement_quality not in definition.measurement_quality_options:
            raise ValueError("measurement quality is not allowed for this transportation activity")

        supplied = {
            name for name in self.attributes.model_fields_set
            if getattr(self.attributes, name) is not None
        }
        allowed = set(definition.allowed_attribute_fields)
        if supplied - allowed:
            raise ValueError("attribute is not allowed for this transportation activity")
        missing = set(definition.required_attribute_fields) - supplied
        if missing:
            missing_names = ", ".join(sorted(missing))
            raise ValueError(f"required transportation attribute missing: {missing_names}")
        if self.attributes.service is not None and self.attributes.service not in definition.allowed_services:
            raise ValueError("service is not allowed for this transportation activity")
        if self.activity_code == TransportationActivityCode.ROAD_FUEL_CONSUMED:
            if self.attributes.fuel_type is None:
                raise ValueError("road fuel observations require a controlled fuel_type")
            fuel_units = {
                RoadFuelType.PETROL: ActivityUnit.LITRE,
                RoadFuelType.DIESEL: ActivityUnit.LITRE,
                RoadFuelType.CNG: ActivityUnit.KILOGRAM,
            }
            required_unit = fuel_units.get(self.attributes.fuel_type)
            if required_unit is not None and self.quantity.unit != required_unit:
                raise ValueError("unit is not allowed for the selected fuel_type")
        if self.attributes.powertrain == VehiclePowertrain.HYBRID:
            if self.attributes.hybrid_classification is None:
                raise ValueError("hybrid vehicles require a hybrid classification")
        elif self.attributes.hybrid_classification is not None:
            raise ValueError("hybrid classification is only valid for hybrid powertrains")
        return self


class ActivityQuantity(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    unit: ActivityUnit


TransportationActivityAnswer.model_rebuild()


class TransportationActivityResult(BaseModel):
    """Non-emissions result state for a transportation activity in catalog v2."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    activity_code: TransportationActivityCode
    status: CalculationStatus
    metric: ResultMetric = ResultMetric.ACTIVITY_QUANTITY
    value: Decimal | None = None
    unit: ResultUnit | None = None
    reason: str = Field(min_length=1, max_length=160)
    factor_snapshot: dict[str, object] | None = None

    @model_validator(mode="after")
    def reject_transport_calculations(self) -> "TransportationActivityResult":
        if self.status in (CalculationStatus.CALCULATED, CalculationStatus.ESTIMATED):
            raise ValueError("transportation calculations are not enabled in catalog v2")
        if self.value is not None or self.unit is not None or self.factor_snapshot is not None:
            raise ValueError("unavailable transportation results cannot contain values, units, or factor snapshots")
        if self.metric != ResultMetric.ACTIVITY_QUANTITY:
            raise ValueError("transportation capture results must not claim an emissions metric")
        return self


def transportation_result_not_calculated(
    activity_code: TransportationActivityCode,
) -> TransportationActivityResult:
    """Retain capture while explicitly recording that no transport method is enabled."""
    return TransportationActivityResult(
        activity_code=activity_code,
        status=CalculationStatus.NOT_CALCULATED,
        reason="transport_calculation_not_enabled",
    )


class ActivityAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_code: ActivityCode
    answer_status: AnswerStatus
    quantity: ActivityQuantity | None = None
    measurement_quality: MeasurementQuality | None = None
    pathway: DisposalPathway | None = None
    evidence_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_against_catalog(self) -> "ActivityAnswer":
        definition = ACTIVITY_CATALOG[self.activity_code]
        if not definition.enabled_for_collection:
            raise ValueError("activity is not enabled for data collection")

        if self.answer_status == AnswerStatus.PROVIDED:
            if self.quantity is None:
                raise ValueError("provided answers require a quantity")
            if self.quantity.unit not in definition.allowed_units:
                raise ValueError("unit is not allowed for this activity")
            if self.measurement_quality is None:
                raise ValueError("provided answers require measurement quality")
            if definition.pathway_required and self.pathway is None:
                raise ValueError("this activity requires a disposal or treatment pathway")
            if self.pathway is not None and self.pathway not in definition.allowed_pathways:
                raise ValueError("pathway is not allowed for this activity")
        elif any((self.quantity is not None, self.measurement_quality is not None, self.pathway is not None)):
            raise ValueError("non-provided answers cannot contain quantity, quality, or pathway")
        return self


class ActivityResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_code: ActivityCode
    status: CalculationStatus
    metric: ResultMetric
    value: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=8)
    unit: ResultUnit | None = None
    reason: str | None = Field(default=None, max_length=160)
    factor_snapshot: dict[str, object] | None = None

    @model_validator(mode="after")
    def validate_result_state(self) -> "ActivityResult":
        if self.status in (CalculationStatus.CALCULATED, CalculationStatus.ESTIMATED):
            definition = ACTIVITY_CATALOG[self.activity_code]
            if not definition.approved_calculation_method:
                raise ValueError("no approved calculation method exists for this activity")
            if self.value is None or self.unit is None or not self.factor_snapshot:
                raise ValueError("calculated results require a value, unit, and factor snapshot")
            if self.reason is not None:
                raise ValueError("calculated results cannot include an unavailable reason")
            valid_units = {
                ResultMetric.CO2: {ResultUnit.KG_CO2},
                ResultMetric.CO2E: {ResultUnit.KG_CO2E},
                ResultMetric.WATER_VOLUME: {ResultUnit.LITRE, ResultUnit.CUBIC_METRE},
                ResultMetric.WASTE_MASS: {ResultUnit.KILOGRAM, ResultUnit.GRAM},
                ResultMetric.ACTIVITY_QUANTITY: set(ResultUnit) - {ResultUnit.KG_CO2, ResultUnit.KG_CO2E},
            }
            if self.unit not in valid_units[self.metric]:
                raise ValueError("result unit does not match its metric")
        else:
            if self.value is not None:
                raise ValueError("unavailable or uncalculated results must not contain a value")
            if not self.reason:
                raise ValueError("unavailable or uncalculated results require an explicit reason")
            if self.factor_snapshot is not None:
                raise ValueError("unavailable or uncalculated results cannot claim a factor snapshot")
        return self


def result_without_approved_factor(activity_code: ActivityCode) -> ActivityResult:
    """Represent an activity with no approved factor without inventing a result."""
    definition = ACTIVITY_CATALOG[activity_code]
    status = (
        CalculationStatus.UNAVAILABLE
        if definition.enabled_for_collection
        else CalculationStatus.NOT_CALCULATED
    )
    reason = "no_approved_factor_or_method" if status == CalculationStatus.UNAVAILABLE else "activity_not_enabled"
    metric = ResultMetric.ACTIVITY_QUANTITY
    return ActivityResult(
        activity_code=activity_code,
        status=status,
        metric=metric,
        value=None,
        unit=None,
        reason=reason,
    )


class AssessmentOwner(BaseModel):
    """Request-side owner scope; user IDs are supplied only by authenticated server context."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["individual"] = "individual"


class ReportingPeriod(BaseModel):
    model_config = ConfigDict(frozen=True)
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def validate_order(self) -> "ReportingPeriod":
        from datetime import date
        start = date.fromisoformat(self.start)
        end = date.fromisoformat(self.end)
        if end < start:
            raise ValueError("reporting period end must not precede start")
        return self


class TransportationCoverageScope(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: Literal["transport-questionnaire-scope.1"] = TRANSPORT_COVERAGE_SCOPE_VERSION
    required_activity_codes: tuple[TransportationActivityCode, ...] = tuple(TransportationActivityCode)

    @model_validator(mode="after")
    def validate_required_set(self) -> "TransportationCoverageScope":
        if len(set(self.required_activity_codes)) != len(self.required_activity_codes):
            raise ValueError("transportation coverage scope cannot repeat activities")
        for code in self.required_activity_codes:
            if not TRANSPORTATION_ACTIVITY_CATALOG[code].enabled_for_collection:
                raise ValueError("transportation coverage scope cannot require a disabled activity")
        return self


ACTIVE_TRANSPORTATION_COVERAGE_SCOPE = TransportationCoverageScope()


class TransportationQuestionnaire(BaseModel):
    """Versioned, individual-owned transport observations; this model never calculates impact."""
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["4a.1"] = CONTRACT_VERSION
    instrument_version: Literal["transport-activity-capture.1"] = TRANSPORT_INSTRUMENT_VERSION
    activity_catalog_version: Literal["ecotrack-activity-catalog.2"] = TRANSPORT_ACTIVITY_CATALOG_VERSION
    coverage_scope_version: Literal["transport-questionnaire-scope.1"] = TRANSPORT_COVERAGE_SCOPE_VERSION
    owner: AssessmentOwner = Field(default_factory=AssessmentOwner)
    reporting_period: ReportingPeriod
    answers: list[TransportationActivityAnswer] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def reject_duplicate_activities(self) -> "TransportationQuestionnaire":
        codes = [answer.activity_code for answer in self.answers]
        if len(codes) != len(set(codes)):
            raise ValueError("a transportation activity may appear only once in this questionnaire")
        return self


class TransportationCoverage(BaseModel):
    scope_version: str
    status: Literal["complete", "partial", "not_assessed"]
    required_activity_count: int = Field(ge=0)
    provided_activity_count: int = Field(ge=0)
    unknown_activity_count: int = Field(ge=0)
    skipped_activity_count: int = Field(ge=0)
    not_applicable_activity_count: int = Field(ge=0)
    not_measured_activity_count: int = Field(ge=0)
    unanswered_activity_count: int = Field(ge=0)
    unavailable_calculation_count: int = Field(ge=0)
    calculation_not_performed_count: int = Field(ge=0)
    meaning: str = "Questionnaire answer completeness only; not transportation footprint or calculation completeness."


class EnvironmentalAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["4a.1"] = CONTRACT_VERSION
    instrument_version: Literal["household-activity-capture.1"] = INSTRUMENT_VERSION
    activity_catalog_version: Literal["ecotrack-activity-catalog.1"] = ACTIVITY_CATALOG_VERSION
    coverage_scope_version: Literal["household-capture-scope.1"] = COVERAGE_SCOPE_VERSION
    owner: AssessmentOwner = Field(default_factory=AssessmentOwner)
    reporting_period: ReportingPeriod
    answers: list[ActivityAnswer] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def reject_duplicate_activities(self) -> "EnvironmentalAssessment":
        codes = [answer.activity_code for answer in self.answers]
        if len(codes) != len(set(codes)):
            raise ValueError("an activity code may appear only once in this contract version")
        return self


class EnvironmentalAssessmentRecord(BaseModel):
    """Server-side ownership envelope; IDs must come from authenticated context."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    owner_type: Literal["individual"] = "individual"
    owner_user_id: UUID
    created_by_user_id: UUID
    assessment: EnvironmentalAssessment

    @model_validator(mode="after")
    def individual_creator_must_be_owner(self) -> "EnvironmentalAssessmentRecord":
        if self.owner_user_id != self.created_by_user_id:
            raise ValueError("individual assessment creator must match its owner")
        return self


class CoverageScope(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: Literal["household-capture-scope.1"] = COVERAGE_SCOPE_VERSION
    name: str = "Foundation activity-capture set"
    required_activity_codes: tuple[ActivityCode, ...]

    @model_validator(mode="after")
    def validate_required_set(self) -> "CoverageScope":
        if len(set(self.required_activity_codes)) != len(self.required_activity_codes):
            raise ValueError("coverage scope cannot repeat required activities")
        for code in self.required_activity_codes:
            if not ACTIVITY_CATALOG[code].enabled_for_collection:
                raise ValueError("coverage scope cannot require a disabled activity")
        return self


ACTIVE_COVERAGE_SCOPE = CoverageScope(
    required_activity_codes=tuple(ActivityCode),
)


class ModuleCoverage(BaseModel):
    module: EnvironmentalModule
    status: Literal["complete", "partial", "not_assessed"]
    required_activity_count: int = Field(ge=0)
    provided_activity_count: int = Field(ge=0)
    unknown_activity_count: int = Field(ge=0)
    skipped_activity_count: int = Field(ge=0)
    not_applicable_activity_count: int = Field(ge=0)
    not_measured_activity_count: int = Field(ge=0)
    unavailable_calculation_count: int = Field(ge=0)


class AssessmentCoverage(BaseModel):
    scope_version: str
    status: Literal["complete", "partial", "not_assessed"]
    required_activity_count: int = Field(ge=0)
    provided_activity_count: int = Field(ge=0)
    unknown_activity_count: int = Field(ge=0)
    skipped_activity_count: int = Field(ge=0)
    not_applicable_activity_count: int = Field(ge=0)
    not_measured_activity_count: int = Field(ge=0)
    unavailable_calculation_count: int = Field(ge=0)
    modules: dict[EnvironmentalModule, ModuleCoverage]
    meaning: str = "Answer completeness for this versioned activity set; not footprint or impact completeness."


def calculate_coverage(
    answers: list[ActivityAnswer],
    results: list[ActivityResult] | None = None,
    scope: CoverageScope = ACTIVE_COVERAGE_SCOPE,
) -> AssessmentCoverage:
    """Measure answers against a fixed, versioned required-activity set.

    `complete` means every required item has a provided or not-applicable
    answer. It never means the environmental footprint or calculations are
    complete. Activities outside the selected scope do not count.
    """
    answer_by_code = {answer.activity_code: answer for answer in answers}
    result_by_code = {result.activity_code: result for result in (results or [])}
    if len(answer_by_code) != len(answers):
        raise ValueError("answers cannot repeat an activity code")
    if len(result_by_code) != len(results or []):
        raise ValueError("results cannot repeat an activity code")

    scope_set = set(scope.required_activity_codes)
    grouped: dict[EnvironmentalModule, list[ActivityCode]] = {m: [] for m in EnvironmentalModule}
    for code in scope.required_activity_codes:
        grouped[ACTIVITY_CATALOG[code].module].append(code)

    def counts(codes: list[ActivityCode]) -> dict[str, int]:
        statuses = [answer_by_code[c].answer_status for c in codes if c in answer_by_code]
        tally = Counter(statuses)
        return {
            "required_activity_count": len(codes),
            "provided_activity_count": tally[AnswerStatus.PROVIDED],
            "unknown_activity_count": tally[AnswerStatus.UNKNOWN],
            "skipped_activity_count": tally[AnswerStatus.SKIPPED],
            "not_applicable_activity_count": tally[AnswerStatus.NOT_APPLICABLE],
            "not_measured_activity_count": tally[AnswerStatus.NOT_MEASURED],
            "unavailable_calculation_count": sum(
                1 for c in codes if c in result_by_code and result_by_code[c].status == CalculationStatus.UNAVAILABLE
            ),
        }

    module_data: dict[EnvironmentalModule, ModuleCoverage] = {}
    for module, codes in grouped.items():
        values = counts(codes)
        status = "not_assessed" if not codes else "complete" if (
            values["provided_activity_count"] + values["not_applicable_activity_count"] == len(codes)
        ) else "partial"
        module_data[module] = ModuleCoverage(module=module, status=status, **values)

    total = counts(list(scope.required_activity_codes))
    assessment_status = "not_assessed" if not scope.required_activity_codes else "complete" if (
        total["provided_activity_count"] + total["not_applicable_activity_count"] == len(scope.required_activity_codes)
    ) else "partial"
    return AssessmentCoverage(
        scope_version=scope.version,
        status=assessment_status,
        modules=module_data,
        **total,
    )


def calculate_transportation_coverage(
    answers: list[TransportationActivityAnswer],
    results: list[TransportationActivityResult] | None = None,
    scope: TransportationCoverageScope = ACTIVE_TRANSPORTATION_COVERAGE_SCOPE,
) -> TransportationCoverage:
    """Measure questionnaire completion; completion never implies impact completeness."""
    answer_by_code = {answer.activity_code: answer for answer in answers}
    result_by_code = {result.activity_code: result for result in (results or [])}
    if len(answer_by_code) != len(answers):
        raise ValueError("transportation answers cannot repeat an activity code")
    if len(result_by_code) != len(results or []):
        raise ValueError("transportation results cannot repeat an activity code")
    scope_codes = set(scope.required_activity_codes)
    if set(answer_by_code) - set(TRANSPORTATION_ACTIVITY_CATALOG):
        raise ValueError("unknown transportation activity answer")
    if set(result_by_code) - scope_codes:
        raise ValueError("transportation result is outside the selected coverage scope")

    tally = Counter(answer.answer_status for code, answer in answer_by_code.items() if code in scope_codes)
    missing = sum(1 for code in scope.required_activity_codes if code not in answer_by_code)
    provided_codes = {
        code for code, answer in answer_by_code.items()
        if code in scope_codes and answer.answer_status == AnswerStatus.PROVIDED
    }
    unavailable = sum(
        1 for code in provided_codes
        if code in result_by_code and result_by_code[code].status == CalculationStatus.UNAVAILABLE
    )
    not_performed = sum(
        1 for code in provided_codes
        if code not in result_by_code or result_by_code[code].status == CalculationStatus.NOT_CALCULATED
    )
    required = len(scope.required_activity_codes)
    if required == 0 or not answers:
        status = "not_assessed"
    elif tally[AnswerStatus.PROVIDED] + tally[AnswerStatus.NOT_APPLICABLE] == required:
        status = "complete"
    else:
        status = "partial"
    return TransportationCoverage(
        scope_version=scope.version,
        status=status,
        required_activity_count=required,
        provided_activity_count=tally[AnswerStatus.PROVIDED],
        unknown_activity_count=tally[AnswerStatus.UNKNOWN],
        skipped_activity_count=tally[AnswerStatus.SKIPPED],
        not_applicable_activity_count=tally[AnswerStatus.NOT_APPLICABLE],
        not_measured_activity_count=tally[AnswerStatus.NOT_MEASURED],
        unanswered_activity_count=missing,
        unavailable_calculation_count=unavailable,
        calculation_not_performed_count=not_performed,
    )
