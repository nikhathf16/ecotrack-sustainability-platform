import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class EmissionFactor(Base):
    __tablename__ = "emission_factors"
    __table_args__ = (
        CheckConstraint("factor_value >= 0", name="ck_emission_factors_value_nonnegative"),
        UniqueConstraint("factor_code", "version", name="uq_emission_factors_code_version"),
        Index(
            "uq_emission_factors_one_current",
            "factor_code",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current = 1"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    factor_code: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    domain: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    factor_value: Mapped[Decimal] = mapped_column(Numeric(16, 9), nullable=False)
    activity_unit: Mapped[str] = mapped_column(String(40), nullable=False)
    emissions_unit: Mapped[str] = mapped_column(String(40), nullable=False)
    geography: Mapped[str] = mapped_column(String(120), nullable=False)
    reference_period: Mapped[str] = mapped_column(String(40), nullable=False)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    source_version: Mapped[str] = mapped_column(String(40), nullable=False)
    methodology: Mapped[str] = mapped_column(String(500), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CarbonAssessment(Base):
    __tablename__ = "carbon_assessments"
    __table_args__ = (
        CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'unavailable')",
            name="ck_carbon_assessments_coverage_status",
        ),
        CheckConstraint(
            "total_kg_co2 IS NULL OR total_kg_co2 >= 0",
            name="ck_carbon_assessments_total_nonnegative",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    activity_data: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    domain_results: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    total_kg_co2: Mapped[Decimal | None] = mapped_column(Numeric(16, 6), nullable=True)
    coverage_status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    @property
    def known_emissions_kg_co2(self) -> Decimal | None:
        emissions: list[Decimal] = []
        for domain in self.domain_results.values():
            if not isinstance(domain, dict):
                continue
            activities = domain.get("activities", [])
            if not isinstance(activities, list):
                continue
            for activity in activities:
                if not isinstance(activity, dict) or activity.get("status") != "calculated":
                    continue
                factor = activity.get("factor")
                if not isinstance(factor, dict):
                    continue
                emissions.append(
                    Decimal(str(activity["amount"])) * Decimal(str(factor["value"]))
                )
        if not emissions:
            return None
        return sum(emissions, Decimal("0")).quantize(
            Decimal("0.000001"),
            rounding=ROUND_HALF_UP,
        )
