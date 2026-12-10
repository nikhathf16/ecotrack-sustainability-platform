from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CarbonDomain(StrEnum):
    HOME_ENERGY = "home_energy"
    TRANSPORT = "transport"
    FOOD = "food"
    SHOPPING = "shopping"
    WASTE = "waste"


class AssessmentActivity(BaseModel):
    domain: CarbonDomain
    activity_key: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=4)
    unit: str = Field(min_length=1, max_length=40)


class CarbonAssessmentCreate(BaseModel):
    period_start: date
    period_end: date
    activities: list[AssessmentActivity] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_period(self) -> "CarbonAssessmentCreate":
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        return self


class ElectricityPreviewRequest(BaseModel):
    period_start: date
    period_end: date
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=4)

    @model_validator(mode="after")
    def validate_period(self) -> "ElectricityPreviewRequest":
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        return self


class EmissionFactorRead(BaseModel):
    id: UUID
    factor_code: str
    version: str
    domain: str
    factor_value: Decimal
    activity_unit: str
    emissions_unit: str
    geography: str
    reference_period: str
    valid_from: date | None
    valid_to: date | None
    source_name: str
    source_url: str
    source_version: str
    methodology: str
    is_catalog_preferred: bool
    is_valid_for_period: bool

    model_config = ConfigDict(from_attributes=True)


class CarbonAssessmentRead(BaseModel):
    id: UUID
    period_start: date
    period_end: date
    activity_data: list[dict[str, object]]
    domain_results: dict[str, object]
    known_emissions_kg_co2: Decimal | None
    total_kg_co2: Decimal | None
    coverage_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CarbonCalculationRead(BaseModel):
    period_start: date
    period_end: date
    domain_results: dict[str, object]
    known_emissions_kg_co2: Decimal | None
    total_kg_co2: Decimal | None
    coverage_status: str


class CarbonSummaryRead(BaseModel):
    assessment_count: int
    latest_assessment: CarbonAssessmentRead | None
    known_emissions_kg_co2: Decimal | None
    total_kg_co2: Decimal | None
    coverage_status: str
