"""Source-backed fuel factors used when no dated registry record applies.

Publication dates and application policy are kept separate from source validity:
Smart Freight Centre publishes no formal validity interval for this factor.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class ConfiguredFuelFactor:
    factor_code: str
    version: str
    domain: str
    factor_value: Decimal
    activity_unit: str
    emissions_unit: str
    geography: str
    reference_period: str
    source_name: str
    source_url: str
    source_version: str
    methodology: str
    valid_from: date | None
    valid_to: date | None
    publication_date: date
    application_period_policy: str
    factor_components: dict[str, str]
    accounting_boundary: str


SMART_FREIGHT_CENTRE_INDIA_PETROL_WTW = ConfiguredFuelFactor(
    factor_code="road_fuel_petrol_litre",
    version="sfc-india-default-ghg-v1.0-may-2025",
    domain="transport",
    factor_value=Decimal("2.9457"),
    activity_unit="L",
    emissions_unit="kgCO2e",
    geography="India",
    reference_period="Published May 2025; the source specifies no formal validity interval.",
    source_name="Smart Freight Centre India, India Default GHG Emission Values V1.0",
    source_url="https://smart-freight-centre-media.s3.amazonaws.com/documents/India_Default_GHG_Emission_Values_SFC_INDIA_V1_3.pdf",
    source_version="V1.0-May-2025; GLEC Framework v3.1",
    methodology=(
        "Petrol WTW factor: TTW 2.232 + WTT 0.7137 = 2.9457 kgCO2e/L. "
        "The source derives WTT using the European TTW-to-WTW uplift ratio from GLEC Framework v3.1; "
        "published component values are used without recomputing rounded components."
    ),
    valid_from=None,
    valid_to=None,
    publication_date=date(2025, 5, 1),
    application_period_policy=(
        "EcoTrack policy, not source validity: eligible only when the complete reporting period starts "
        "on or after 2025-05-01; remains the configured India default until superseded by a reviewed source."
    ),
    factor_components={
        "ttw_kg_co2e_per_litre": "2.232",
        "wtt_kg_co2e_per_litre": "0.7137",
        "wtw_kg_co2e_per_litre": "2.9457",
        "wtt_uplift_basis": "GLEC Framework v3.1 European TTW-to-WTW ratio",
    },
    accounting_boundary="road_fuel_well_to_wheel",
)
