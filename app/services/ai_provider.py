import json
from datetime import date
from decimal import Decimal
from typing import Protocol

import httpx

from app.config import Settings


class AIProviderUnavailable(Exception):
    pass


class AIProvider(Protocol):
    mode: str

    async def complete(self, messages: list[dict[str, str]]) -> str: ...


class DevelopmentMockProvider:
    mode = "mock"

    @staticmethod
    def _period_label(start: object, end: object) -> str:
        if start and end:
            return f"{start} to {end}"
        if start:
            return str(start)
        if end:
            return f"through {end}"
        return "period unavailable"

    @staticmethod
    def _latest_assessment(context: dict[str, object]) -> dict[str, object]:
        personal = context.get("latest_personal_assessment")
        if isinstance(personal, dict):
            return personal
        carbon = context.get("latest_carbon_assessment")
        if isinstance(carbon, dict):
            return carbon
        latest = context.get("latest_assessment")
        return latest if isinstance(latest, dict) else {}

    @staticmethod
    def _has_calculation_evidence(item: dict[str, object], assessment: dict[str, object]) -> bool:
        factor = item.get("factor")
        if not isinstance(factor, dict):
            return False
        required = ("version", "source_name", "methodology", "activity_unit", "emissions_unit", "valid_from", "valid_to")
        if any(not isinstance(factor.get(key), str) or not factor[key].strip() for key in required):
            return False
        if factor["emissions_unit"] != "kgCO2" or item.get("unit") != factor["activity_unit"]:
            return False
        try:
            start = date.fromisoformat(str(assessment.get("period_start")))
            end = date.fromisoformat(str(assessment.get("period_end")))
            valid_from = date.fromisoformat(factor["valid_from"])
            valid_to = date.fromisoformat(factor["valid_to"])
            emissions = Decimal(str(item.get("emissions_kg_co2")))
        except (TypeError, ValueError):
            return False
        return emissions.is_finite() and valid_from <= start and valid_to >= end

    @staticmethod
    def _measurement_lines(context: dict[str, object]) -> tuple[list[str], dict[str, str]]:
        personal = context.get("latest_personal_assessment")
        answers = personal.get("answers", {}) if isinstance(personal, dict) else {}
        answers = answers if isinstance(answers, dict) else {}
        default_units = {"electricity": "kWh", "transportation": "", "water": "L", "waste": "kg"}
        lines: list[str] = []
        measured: dict[str, str] = {}
        period = DevelopmentMockProvider._period_label(
            personal.get("period_start"), personal.get("period_end")
        ) if isinstance(personal, dict) else None
        for category in ("electricity", "transportation", "water", "waste"):
            answer = answers.get(category)
            answer = answer if isinstance(answer, dict) else {}
            status = answer.get("status")
            if isinstance(personal, dict) and status == "provided" and answer.get("quantity") is not None:
                unit = answer.get("unit") or default_units[category]
                code = f" ({answer['activity_code']})" if answer.get("activity_code") else ""
                line = f"{category.title()}: {answer['quantity']} {unit}{code}"
                if period:
                    line += f"; assessment period {period}"
                lines.append(line)
                measured[category] = f"{answer['quantity']} {unit}" + (f" ({period})" if period else "")
            elif isinstance(personal, dict) and status == "not_applicable":
                lines.append(f"{category.title()}: not applicable in the saved personal assessment")
            elif isinstance(personal, dict) and status == "unknown":
                lines.append(f"{category.title()}: recorded as unknown in the saved personal assessment")
            else:
                if isinstance(personal, dict):
                    lines.append(f"{category.title()}: no measurement in the saved personal assessment")

        if not isinstance(personal, dict):
            assessment = DevelopmentMockProvider._latest_assessment(context)
            has_carbon_assessment = bool(assessment.get("period_start"))
            domain_map = {"electricity": "home_energy", "transportation": "transport", "water": "water", "waste": "waste"}
            for category, domain_name in domain_map.items():
                result = assessment.get("domains", {}).get(domain_name, {})
                activities = result.get("activities", []) if isinstance(result, dict) else []
                found = False
                if isinstance(activities, list):
                    for activity in activities:
                        if not isinstance(activity, dict) or activity.get("amount") is None:
                            continue
                        unit = activity.get("unit") or default_units[category]
                        code = activity.get("activity_key")
                        detail = f" ({code})" if code else ""
                        lines.append(
                            f"{category.title()}: {activity['amount']} {unit}{detail}; "
                            f"assessment period {DevelopmentMockProvider._period_label(assessment.get('period_start'), assessment.get('period_end'))}"
                        )
                        measured.setdefault(category, f"{activity['amount']} {unit} ({DevelopmentMockProvider._period_label(assessment.get('period_start'), assessment.get('period_end'))})")
                        found = True
                if not found:
                    lines.append(
                        f"{category.title()}: no measured activity in the saved carbon assessment"
                        if has_carbon_assessment else
                        f"{category.title()}: no saved assessment measurement"
                    )

        monthly = context.get("latest_monthly_progress")
        monthly_answers = monthly.get("answers", {}) if isinstance(monthly, dict) else {}
        if isinstance(monthly_answers, dict):
            for category in ("electricity", "transportation", "water", "waste"):
                answer = monthly_answers.get(category)
                if not isinstance(answer, dict) or answer.get("status") != "provided" or answer.get("quantity") is None:
                    continue
                unit = answer.get("unit") or default_units[category]
                lines.append(
                    f"Separate monthly check-in (not a personal assessment): {category.title()} "
                    f"{answer['quantity']} {unit}; month {monthly.get('month_start')}"
                )
                measured.setdefault(category, f"{answer['quantity']} {unit} ({monthly.get('month_start')})")

        records = context.get("recent_activity_records", [])
        if isinstance(records, list):
            for record in records:
                if not isinstance(record, dict) or record.get("quantity") is None:
                    continue
                category = record.get("module")
                unit = record.get("unit") or default_units.get(category, "")
                detail = f"{record.get('category')}" if record.get("category") else record.get("activity_code")
                detail = f" ({detail})" if detail else ""
                if record.get("measurement_scope") == "whole_use_total":
                    detail = " (whole-use total, ALL)"
                lines.append(
                    f"Additional saved {category} activity: {record['quantity']} {unit}{detail}; "
                    f"period {record.get('period_start')} to {record.get('period_end')}"
                )
                measured.setdefault(category, f"{record['quantity']} {unit} ({record.get('period_start')} to {record.get('period_end')})")
        return lines, measured

    @classmethod
    def _environmental_summary(
        cls,
        context: dict[str, object],
        prefix: str,
        *,
        include_recommendations: bool = True,
    ) -> str:
        personal = context.get("latest_personal_assessment")
        assessment = personal if isinstance(personal, dict) else cls._latest_assessment(context)
        measurement_lines, measured = cls._measurement_lines(context)
        if not measurement_lines:
            measurement_lines = ["No saved activity measurements are available."]

        historical_lines: list[str] = []
        historical_assessments = context.get("historical_calculation_assessments", [])
        if isinstance(historical_assessments, list):
            for saved in historical_assessments:
                if not isinstance(saved, dict):
                    continue
                saved_domains = saved.get("domains", {})
                if not isinstance(saved_domains, dict):
                    continue
                for domain_name, result in saved_domains.items():
                    if not isinstance(result, dict) or not isinstance(result.get("activities"), list):
                        continue
                    category = {
                        "home_energy": "electricity", "transport": "transportation",
                        "water": "water", "waste": "waste",
                    }.get(domain_name, domain_name.replace("_", " "))
                    for item in result["activities"]:
                        if not isinstance(item, dict) or item.get("status") != "calculated":
                            continue
                        if item.get("emissions_kg_co2") is None or not cls._has_calculation_evidence(item, saved):
                            continue
                        factor = item["factor"]
                        historical_lines.append(
                            f"{category.title()}: {item['emissions_kg_co2']} kg CO2 (not CO2e); "
                            f"historical {saved.get('record_type')} assessment period "
                            f"{saved.get('period_start')} to {saved.get('period_end')}; "
                            f"factor {factor.get('version')} from {factor.get('source_name')}; "
                            f"method {factor.get('methodology')}"
                        )

        emissions_lines: list[str] = []
        domain_map = {
            "electricity": "home_energy",
            "transportation": "transport",
            "water": "water",
            "waste": "waste",
        }
        domains = assessment.get("domains", {}) if isinstance(assessment, dict) else {}
        domains = domains if isinstance(domains, dict) else {}
        unavailable: list[str] = []
        unmeasured: list[str] = []
        missing_calculation_evidence: list[str] = []
        calculated_emissions_found = False
        verified_subtotal = Decimal("0")
        category_period = (assessment.get("period_start"), assessment.get("period_end")) if isinstance(assessment, dict) else (None, None)

        def saved_factor_description(factor: object) -> str:
            if not isinstance(factor, dict):
                return ""
            source = factor.get("source_name") or factor.get("water_source_name")
            version = factor.get("source_version") or factor.get("version") or factor.get("water_source_version")
            parts: list[str] = []
            if source and version:
                parts.append(f"factor {version} from {source}")
            elif source:
                parts.append(f"source {source}")
            if factor.get("methodology"):
                parts.append(f"method {factor['methodology']}")
            if factor.get("application_period_policy"):
                parts.append(f"application policy: {factor['application_period_policy']}")
            if factor.get("reference_period") or factor.get("water_reference_period"):
                parts.append(f"reference period {factor.get('reference_period') or factor.get('water_reference_period')}")
            grid_factor = factor.get("grid_factor")
            if isinstance(grid_factor, dict):
                grid_source = grid_factor.get("source_name")
                grid_version = grid_factor.get("version") or grid_factor.get("source_version")
                if grid_source:
                    parts.append(f"grid factor {grid_source}" + (f" ({grid_version})" if grid_version else ""))
            return "; ".join(str(part) for part in parts)

        reason_messages = {
            "no_factor_valid_for_period": "no electricity factor covers the full assessment period",
            "no_fuel_factor_valid_for_selected_period": "no configured fuel factor is eligible for this reporting period",
            "vehicle_fuel_or_type_not_supported_for_distance_estimate": "the selected vehicle and fuel combination has no supported distance-based method",
            "no_supported_waste_category_treatment_method": "no supported emissions method is configured for the recorded waste treatment",
            "water_system_boundary_not_selected_or_not_supported": "a supported water-system boundary was not selected",
            "historical_bus_factor_has_no_validity_interval_for_selected_period": "the saved bus factor has no applicable validity interval for this period",
        }

        for category, domain_name in domain_map.items():
            result = domains.get(domain_name)
            result = result if isinstance(result, dict) else {}
            activities = result.get("activities", [])
            activities = activities if isinstance(activities, list) else []
            answer = (personal.get("answers", {}).get(category, {})
                      if isinstance(personal, dict) and isinstance(personal.get("answers"), dict)
                      else {})
            answer = answer if isinstance(answer, dict) else {}
            emitted_for_category = False
            invalid_saved_calculation = False
            period_mismatch = any(
                result.get(key) is not None and result.get(key) != category_period[index]
                for index, key in enumerate(("period_start", "period_end"))
            )
            for item in activities:
                if not isinstance(item, dict) or item.get("status") not in {"calculated", "estimated"}:
                    continue
                if any(item.get(key) is not None and item.get(key) != category_period[index]
                       for index, key in enumerate(("period_start", "period_end"))):
                    period_mismatch = True
                    continue
                value = item.get("emissions_kg_co2")
                if value is None:
                    value = item.get("emissions")
                factor = item.get("factor")
                unit = item.get("emissions_unit") or result.get("emissions_unit")
                if unit is None and isinstance(factor, dict):
                    unit = factor.get("emissions_unit")
                if value is None or unit not in {"kgCO2", "kgCO2e"}:
                    invalid_saved_calculation = True
                    continue
                try:
                    decimal_value = Decimal(str(value))
                except Exception:
                    invalid_saved_calculation = True
                    continue
                if not decimal_value.is_finite() or decimal_value < 0:
                    invalid_saved_calculation = True
                    continue
                status = item.get("status")
                if status == "calculated":
                    supported_evidence = unit == "kgCO2" and cls._has_calculation_evidence(item, assessment)
                else:
                    factor_source = factor.get("source_name") or factor.get("water_source_name") if isinstance(factor, dict) else None
                    supported_evidence = bool(
                        isinstance(factor, dict)
                        and factor_source
                        and factor.get("methodology")
                    )
                if not supported_evidence:
                    invalid_saved_calculation = True
                    continue

                label = f"{category.title()}: {value} {unit.replace('kgCO2e', 'kg CO2e').replace('kgCO2', 'kg CO2')} ({status})"
                if category == "water" and (
                    "historical_proxy" in str(item.get("accounting_boundary") or result.get("accounting_boundary") or "")
                    or (isinstance(factor, dict) and factor.get("water_reference_period"))
                ):
                    label += " — historical water proxy estimate"
                label += f"; period {category_period[0]} to {category_period[1]}"
                provenance = saved_factor_description(factor)
                if provenance:
                    label += f"; {provenance}"
                boundary = item.get("accounting_boundary") or result.get("accounting_boundary")
                if boundary:
                    label += f"; accounting boundary {str(boundary).replace('_', ' ')}"
                if item.get("estimated_fuel_litres") is not None:
                    label += f"; estimated fuel use {item['estimated_fuel_litres']} L"
                    if item.get("fuel_efficiency_km_per_litre") is not None:
                        label += f" using user-supplied mileage {item['fuel_efficiency_km_per_litre']} km/L"
                if item.get("water_energy_proxy_kwh") is not None:
                    label += f"; historical proxy energy {item['water_energy_proxy_kwh']} kWh"
                if category == "waste":
                    calculated_mass = item.get("calculated_quantity_kg")
                    unquantified_mass = item.get("unquantified_quantity_kg")
                    if calculated_mass is not None:
                        label += f"; based on {calculated_mass} kg of explicitly supported waste treatment"
                    if unquantified_mass is not None and Decimal(str(unquantified_mass)) > 0:
                        label += f"; {unquantified_mass} kg remains unquantified"
                    material_results = item.get("material_treatment_results")
                    if isinstance(material_results, list):
                        omitted = [
                            f"{entry.get('quantity_kg')} kg {str(entry.get('material', 'waste')).replace('_', ' ')} with {str(entry.get('treatment', 'unknown')).replace('_', ' ')} treatment"
                            for entry in material_results
                            if isinstance(entry, dict) and entry.get("status") == "unavailable"
                        ]
                        if omitted:
                            label += "; unquantified entries: " + ", ".join(omitted)
                assumption = item.get("assumption") or (factor.get("assumption") if isinstance(factor, dict) else None)
                if assumption:
                    label += f"; limitation: {assumption}"
                emissions_lines.append(label)
                emitted_for_category = True
                if status == "calculated" and unit == "kgCO2":
                    calculated_emissions_found = True
                    verified_subtotal += decimal_value

            if emitted_for_category:
                continue
            if period_mismatch:
                unavailable.append(category)
                emissions_lines.append(f"{category.title()}: emissions unavailable because the saved category period does not match this assessment period.")
                continue
            if answer.get("status") == "not_applicable":
                emissions_lines.append(f"{category.title()}: recorded as not applicable; no emissions value is inferred.")
            elif answer.get("status") == "unknown" or result.get("status") in {"unknown", "not_provided"}:
                unmeasured.append(category)
                emissions_lines.append(f"{category.title()}: emissions unavailable because the measurement is unknown or not provided; this is not zero.")
            elif invalid_saved_calculation:
                missing_calculation_evidence.append(category)
                emissions_lines.append(f"{category.title()}: a saved result is present, but its value, unit, or source evidence is incomplete; no emissions value is reported.")
            elif result.get("status") == "unavailable" or answer.get("status") == "provided":
                unavailable.append(category)
                reason = result.get("reason") or next((item.get("reason") for item in activities if isinstance(item, dict) and item.get("reason")), None)
                explanation = reason_messages.get(str(reason), "no supported factor and method is available for the saved input")
                emissions_lines.append(f"{category.title()}: emissions unavailable — {explanation}.")
            else:
                unmeasured.append(category)
                emissions_lines.append(f"{category.title()}: no saved emissions result is available; missing data is not zero.")
        coverage = assessment.get("coverage_status") if isinstance(assessment, dict) else None
        if isinstance(assessment, dict) and assessment.get("period_start"):
            emissions_lines.append(
                f"Assessment emissions coverage: {coverage}; period "
                f"{assessment.get('period_start')} to {assessment.get('period_end')}."
            )
        if calculated_emissions_found:
            emissions_lines.append(
                f"Quantified subtotal from evidence-checked calculations: {verified_subtotal} kg CO2 for period {assessment.get('period_start')} "
                f"to {assessment.get('period_end')} ({coverage} coverage; not a complete footprint unless explicitly complete)."
            )
        total = assessment.get("total_kg_co2") if isinstance(assessment, dict) else None
        if total is not None and coverage == "complete" and not (unavailable or unmeasured or missing_calculation_evidence):
            emissions_lines.append(
                f"Combined total: {total} kg CO2 for the complete saved assessment scope "
                f"({assessment.get('period_start')} to {assessment.get('period_end')})."
            )
        elif coverage != "complete" or unavailable or unmeasured or missing_calculation_evidence:
            emissions_lines.append("Complete footprint total: unavailable because coverage is incomplete or a required category result is unavailable.")
        else:
            emissions_lines.append("Complete footprint total: unavailable because no combined total is saved in this assessment snapshot.")
        if not emissions_lines:
            emissions_lines.append("No verified applicable emissions calculation is saved; unavailable values are not zero.")
        if unavailable and isinstance(personal, dict):
            emissions_lines.append(
                "Latest personal assessment has no calculated emissions for: " + ", ".join(unavailable) +
                "; these values are unavailable, not zero. Historical results below remain separate."
            )
        if unavailable:
            emissions_lines.append(
                "Unavailable calculations for measured categories: " + ", ".join(unavailable) +
                "; no verified applicable factor and method is configured for these categories."
            )
        if unmeasured:
            emissions_lines.append(
                "No emissions result for unknown or unmeasured categories: " + ", ".join(unmeasured) +
                "; this is missing information, not zero emissions."
            )
        if missing_calculation_evidence:
            emissions_lines.append(
                "Calculation evidence is incomplete for: " + ", ".join(missing_calculation_evidence) +
                "; no emissions value is reported."
            )
        elif coverage != "complete":
            emissions_lines.append("Overall footprint coverage is incomplete; unavailable values are not treated as zero.")
        emissions_lines.append("These unavailable values are not zero; missing category data is not zero either.")

        recommendations = cls._three_recommendations(measured)
        recommendation_text = (
            "Three practical recommendations based on saved measurements:\n" +
            "\n".join(f"{index}. {text}" for index, text in enumerate(recommendations, 1))
            if recommendations else
            "Personalized recommendations are unavailable because no measured activity is saved."
        )
        historical_section = (
            "Historical calculated emissions (separate saved assessments; never transferred to the latest assessment):\n- "
            + "\n- ".join(historical_lines)
            if historical_lines else
            "Historical calculated emissions: no additional results with complete factor provenance are available."
        )
        recommendation_section = "\n" + recommendation_text if include_recommendations else ""
        recommendation_disclaimer = (
            "\nNo emissions savings or reductions are estimated by these recommendations."
            if include_recommendations else ""
        )
        response = (
            prefix + "Saved measurements (assessment answers and separately dated activity records; periods are not combined):\n- " +
            "\n- ".join(measurement_lines) +
            "\n" + historical_section +
            "\nSaved category emissions (calculated results and supported estimates; categories are not combined):\n- " +
            "\n- ".join(emissions_lines) + recommendation_section +
            "\nElectricity results are kg CO2, not CO2e. Emissions are shown only for their saved assessment period; unavailable emissions are not zero."
            + recommendation_disclaimer
        )
        if sum(line.split(":", 1)[0] in {"Electricity", "Transportation", "Water", "Waste"} for line in emissions_lines) > 1:
            response += " Category figures may use different CO2/CO2e metrics, estimates, proxies, and accounting boundaries; they are not ranked or added together."
        return response

    @classmethod
    def _environmental_progress_summary(cls, context: dict[str, object], prefix: str) -> str:
        monthly = context.get("latest_monthly_progress")
        lines: list[str] = []
        if isinstance(monthly, dict):
            month = monthly.get("month_start")
            lines.append(f"Latest saved monthly check-in: {month or 'period unavailable'}.")
            answers = monthly.get("answers", {})
            answers = answers if isinstance(answers, dict) else {}
            for category in ("electricity", "transportation", "water", "waste"):
                answer = answers.get(category)
                answer = answer if isinstance(answer, dict) else {}
                if answer.get("status") == "provided" and answer.get("quantity") is not None:
                    unit = answer.get("unit") or {"electricity": "kWh", "water": "L", "waste": "kg"}.get(category, "")
                    activity = f" ({answer['activity_code']})" if answer.get("activity_code") else ""
                    lines.append(f"{category.title()}: {answer['quantity']} {unit}{activity}; check-in month {month or 'unavailable'}.")
                elif answer.get("status") == "unknown":
                    lines.append(f"{category.title()}: recorded as unknown for {month or 'the saved check-in'}; not treated as zero.")
                elif answer.get("status") == "not_applicable":
                    lines.append(f"{category.title()}: recorded as not applicable for {month or 'the saved check-in'}.")
                else:
                    lines.append(f"{category.title()}: no measurement recorded for {month or 'the saved check-in'}.")
        else:
            personal = context.get("latest_personal_assessment")
            if isinstance(personal, dict):
                lines.append("No saved monthly check-in is available. Latest personal assessment measurements are separate:")
                answers = personal.get("answers", {})
                answers = answers if isinstance(answers, dict) else {}
                period = cls._period_label(personal.get("period_start"), personal.get("period_end"))
                for category in ("electricity", "transportation", "water", "waste"):
                    answer = answers.get(category)
                    answer = answer if isinstance(answer, dict) else {}
                    if answer.get("status") == "provided" and answer.get("quantity") is not None:
                        lines.append(f"{category.title()}: {answer['quantity']} {answer.get('unit') or ''}; assessment period {period}.")
                    elif answer.get("status") == "unknown":
                        lines.append(f"{category.title()}: recorded as unknown for {period}.")
                    elif answer.get("status") == "not_applicable":
                        lines.append(f"{category.title()}: not applicable for {period}.")
                    else:
                        lines.append(f"{category.title()}: no measurement recorded for {period}.")
            else:
                lines.append("No saved monthly check-in or personal assessment is available in this account context.")

        recommendations = context.get("recommendations", [])
        if isinstance(recommendations, list) and recommendations:
            lines.append("Saved recommendations and current statuses:")
            for item in recommendations:
                if not isinstance(item, dict) or not item.get("title"):
                    continue
                status = str(item.get("status") or "status unavailable").replace("_", " ")
                explanation = item.get("explanation")
                detail = f" Why: {explanation}" if explanation else ""
                lines.append(f"- {item['title']}: {status}.{detail} No emissions benefit is estimated.")
        else:
            lines.append("No saved recommendations are available in this account context.")

        comparison = context.get("monthly_comparison")
        comparison = comparison if isinstance(comparison, dict) else {}
        if comparison.get("status") == "compared":
            comparisons = comparison.get("categories", {})
            summaries = []
            if isinstance(comparisons, dict):
                for category in ("electricity", "transportation", "water", "waste"):
                    item = comparisons.get(category)
                    if not isinstance(item, dict):
                        continue
                    if item.get("status") == "compared":
                        summaries.append(f"{category}: {item.get('direction')} {item.get('change')} {item.get('unit')}")
                    elif item.get("status") == "incomparable":
                        summaries.append(f"{category}: incomparable measurements")
                    elif item.get("status") in {"missing_data", "not_applicable"}:
                        summaries.append(f"{category}: {str(item.get('status')).replace('_', ' ')}")
            lines.append(
                f"Comparable check-in summary from {comparison.get('previous_month')} to {comparison.get('current_month')}: "
                + ("; ".join(summaries) if summaries else "no category comparisons are available") + "."
            )
        else:
            lines.append("Month-to-month trends cannot yet be established because two consecutive monthly check-ins are not available.")
        return prefix + "Saved environmental progress (measurements and recommendation statuses are user-reported):\n- " + "\n- ".join(lines) + " No carbon reductions or savings are inferred from activity changes."

    @staticmethod
    def _three_recommendations(measured: dict[str, str]) -> list[str]:
        candidates: list[str] = []
        if "electricity" in measured:
            candidates.append(
                f"Review AC use, switch off unused appliances, reduce standby power, and use efficient settings; "
                f"your saved electricity measurement is {measured['electricity']}."
            )
        if "transportation" in measured:
            candidates.append(
                f"Review recurring trips and consider public transport or active travel where suitable; "
                f"your recorded activity is {measured['transportation']}. Do not compare unlike units."
            )
        if "water" in measured:
            candidates.append(
                f"Review water use and check for leaks; your saved water measurement is {measured['water']}."
            )
        if "waste" in measured:
            candidates.append(
                f"Review sorting and locally accepted treatment for your recorded waste; your saved waste measurement is {measured['waste']}."
            )
        # When fewer than three categories have measurements, offer distinct actions
        # grounded in the same saved category rather than inventing another activity.
        follow_ups = {
            "electricity": [
                "Compare a later electricity reading over a compatible period after reviewing appliance settings.",
                "Check whether standby devices can be switched off during unused hours.",
            ],
            "transportation": [
                "Keep future travel entries in the same activity type and unit for a valid comparison.",
                "Review which recorded trips could use an available lower-impact travel option.",
            ],
            "water": [
                "Keep the same reporting period and usage scope when recording the next water reading.",
                "Check high-use fixtures and repair a leak if you confirm one.",
            ],
            "waste": [
                "Continue recording category and treatment separately for future comparisons.",
                "Check local collection guidance for the material categories you measured.",
            ],
        }
        for category in ("electricity", "transportation", "water", "waste"):
            for suggestion in follow_ups.get(category, []):
                if category in measured and len(candidates) < 3:
                    candidates.append(f"{suggestion} This follows from your saved {category} measurement ({measured[category]}).")
        return candidates[:3]

    async def complete(self, messages: list[dict[str, str]]) -> str:
        if not messages or not messages[-1].get("content", "").strip():
            raise AIProviderUnavailable
        context = self._context(messages)
        question = messages[-1]["content"].lower()
        prefix = "[Development mock - not AI-generated] "
        if "environmental progress" in question or ("summarize" in question and "progress" in question):
            return self._environmental_progress_summary(context, prefix)
        if any(phrase in question for phrase in (
            "main sources of emissions", "main source of emissions", "sources of my emissions",
            "where do my emissions come from", "what are my emission sources",
        )):
            return self._environmental_summary(context, prefix, include_recommendations=False)
        if any(term in question for term in (
            "environmental summary", "environmental impact summary",
            "summarize my environmental impact", "summarize my saved assessments",
            "summary of my impact",
        )):
            return self._environmental_summary(context, prefix)
        if any(word in question for word in ("footprint", "carbon total", "emissions total")):
            assessment = self._latest_assessment(context)
            known = assessment.get("known_emissions_kg_co2")
            total = assessment.get("total_kg_co2")
            if known is None:
                return prefix + "There is no quantified emissions result in your saved assessment yet. Electricity is reported as kg CO2, not CO2e; unsupported categories remain unavailable."
            result = f"Your latest quantified subtotal is {known} kg CO2"
            if total is None:
                result += ", based on calculated categories only. This is not a complete personal footprint; transportation, water, and waste do not have approved calculation factors."
            else:
                result = f"Your latest saved complete-scope result is {total} kg CO2."
            return prefix + result
        if any(word in question for word in ("contribut", "most", "largest category")):
            domains = self._latest_assessment(context).get("domains", {})
            measured = [(name, value.get("known_emissions_kg_co2")) for name, value in domains.items()
                        if isinstance(value, dict) and value.get("known_emissions_kg_co2") is not None]
            if len(measured) == 1:
                return prefix + f"{measured[0][0].replace('_', ' ').title()} is currently the only category with quantified emissions ({measured[0][1]} kg CO2). Other categories are unavailable, so this is not a complete comparison."
            if len(measured) > 1:
                name, value = max(measured, key=lambda item: Decimal(str(item[1])))
                return prefix + f"Among the categories with quantified emissions, {name.replace('_', ' ')} is highest at {value} kg CO2. Unavailable categories cannot be ranked."
            return prefix + "No categories have quantified emissions in your latest saved assessment, so I cannot identify a largest contributor."
        if any(word in question for word in ("calculat", "factor", "method")):
            factors = self._latest_assessment(context).get("verified_factors", [])
            if factors:
                descriptions = [f"{factor.get('source_name')} ({factor.get('version')}, {factor.get('activity_unit')} to {factor.get('emissions_unit')}, valid {factor.get('valid_from')} through {factor.get('valid_to')})"
                                for factor in factors]
                return prefix + "Calculated emissions use measured activity multiplied by a period-valid factor. Saved factor evidence: " + "; ".join(descriptions) + ". Electricity results are kg CO2, not CO2e."
            return prefix + "No period-valid factor was applied to your latest saved assessment. Activity quantities remain recorded, but emissions are unavailable."
        category = next((name for name in ("electricity", "transport", "transportation", "water", "waste") if name in question), None)
        if category == "electricity":
            personal = context.get("latest_personal_assessment")
            answer = personal.get("answers", {}).get("electricity", {}) if isinstance(personal, dict) else {}
            if isinstance(answer, dict) and answer.get("status") == "provided" and answer.get("quantity") is not None:
                period = self._period_label(personal.get("period_start"), personal.get("period_end"))
                measurement = f" Your latest saved personal-assessment electricity measurement is {answer['quantity']} {answer.get('unit') or 'kWh'} for {period}."
            else:
                assessment = self._latest_assessment(context)
                domain = assessment.get("domains", {}).get("home_energy", {})
                activity = next((item for item in domain.get("activities", []) if item.get("activity_key") == "grid_electricity_kwh"), None) if isinstance(domain, dict) else None
                if activity and activity.get("amount") is not None:
                    period = self._period_label(assessment.get("period_start"), assessment.get("period_end"))
                    measurement = f" The saved electricity measurement is {activity['amount']} {activity.get('unit')}; period {period}."
                else:
                    monthly = context.get("latest_monthly_progress")
                    monthly_answer = monthly.get("answers", {}).get("electricity", {}) if isinstance(monthly, dict) else {}
                    measurement = (
                        f" The latest saved monthly check-in records {monthly_answer['quantity']} {monthly_answer.get('unit') or 'kWh'} for {monthly.get('month_start')}."
                        if isinstance(monthly_answer, dict) and monthly_answer.get("status") == "provided" and monthly_answer.get("quantity") is not None
                        else " No measured electricity amount is available in the saved assessments or monthly check-ins."
                    )
            return prefix + measurement + " Practical steps include reducing AC use where comfortable, switching off unused appliances, reducing standby power, and using efficient appliance settings. This advice does not estimate savings or emissions reductions."
        if category in {"transport", "transportation"}:
            data = context.get("saved_environmental_activity", {}).get("transportation", {})
            items = data.get("by_activity", []) if isinstance(data, dict) else []
            detail = "; ".join(f"{item['quantity']} {item['unit']} ({item['activity_code']})" for item in items[:5])
            if not detail:
                answer = (context.get("latest_personal_assessment") or context.get("latest_monthly_progress") or {}).get("answers", {}).get("transportation", {})
                if answer.get("status") == "provided":
                    detail = f"{answer.get('quantity')} {answer.get('unit')} ({answer.get('activity_code')})"
            return prefix + (f"Your saved transportation measurements are {detail}. " if detail else "No transportation measurements are saved yet. ") + "Transportation emissions remain unavailable without a verified matching factor; no fuel efficiency, occupancy, or EV energy is inferred."
        if category == "water":
            data = context.get("saved_environmental_activity", {}).get("water", {})
            if isinstance(data, dict) and data.get("aggregation_status") == "conflict":
                return prefix + "Your saved water periods overlap, so a total is unavailable until the records are resolved."
            total = data.get("total_litres") if isinstance(data, dict) else None
            if total is None:
                for saved in (context.get("latest_personal_assessment"), context.get("latest_monthly_progress")):
                    answer = (saved or {}).get("answers", {}).get("water", {})
                    if answer.get("status") == "provided":
                        total = answer.get("quantity")
                        break
            value = f"Your saved water total is {total} L. " if total is not None else "No non-conflicting water total is available. "
            return prefix + value + "Water emissions remain unavailable because no approved supply and wastewater methodology is configured."
        if category == "waste":
            data = context.get("saved_environmental_activity", {}).get("waste", {})
            total = data.get("total_kg") if isinstance(data, dict) else None
            recycled = data.get("recycled_kg") if isinstance(data, dict) else None
            if total is None:
                for saved in (context.get("latest_personal_assessment"), context.get("latest_monthly_progress")):
                    answer = (saved or {}).get("answers", {}).get("waste", {})
                    if answer.get("status") == "provided":
                        total = answer.get("quantity")
                        break
            value = f"Saved waste weighs {total} kg" if total is not None else "No waste weight is saved"
            if recycled is not None:
                value += f", including {recycled} kg recorded with recycled treatment"
            return prefix + value + ". These are activity records only; no recycling benefit or waste emissions are estimated."
        recommendations = context.get("recommendations", [])
        if any(word in question for word in ("recommend", "implemented", "next month", "improve")):
            if recommendations:
                entries = "; ".join(f"{item.get('title')} ({item.get('status', 'not_started').replace('_', ' ')})" for item in recommendations)
                return prefix + f"Your saved recommendations and statuses are: {entries}. Practical progress is user-reported; no emissions benefit is estimated."
            return prefix + "There are no saved recommendations yet. Complete an assessment with relevant measured activity and habit answers to receive practical suggestions."
        if any(word in question for word in ("month", "changed", "progress", "compare")):
            comparison = context.get("monthly_comparison", {})
            if comparison.get("status") != "compared":
                return prefix + "There are not yet two consecutive monthly check-ins available for comparison. Missing months are not estimated."
            values = []
            for name, item in comparison.get("categories", {}).items():
                if isinstance(item, dict):
                    state = item.get("status")
                    values.append(f"{name}: {item.get('direction', state)}" + (f" ({item.get('change')} {item.get('unit')})" if state == "compared" else ""))
            return prefix + f"Saved monthly activity comparison from {comparison.get('previous_month')} to {comparison.get('current_month')}: " + "; ".join(values) + ". Activity changes do not by themselves establish a complete footprint reduction."
        return prefix + "I can summarize your saved electricity results, measured activity, monthly comparisons, and recommendations. I will identify unavailable calculations rather than estimate them. Configure the approved OpenAI-compatible provider for generated answers."

    @staticmethod
    def _context(messages: list[dict[str, str]]) -> dict[str, object]:
        marker = "Owner-scoped saved context for this user: "
        if not messages or messages[0].get("role") != "system" or marker not in messages[0].get("content", ""):
            return {}
        try:
            value = json.loads(messages[0]["content"].split(marker, 1)[1])
            return value if isinstance(value, dict) else {}
        except (json.JSONDecodeError, IndexError):
            return {}


class OpenAICompatibleProvider:
    mode = "openai_compatible"

    def __init__(self, settings: Settings):
        if not settings.ai_api_key:
            raise ValueError("AI_API_KEY is required for the OpenAI-compatible provider")
        self.api_key = settings.ai_api_key
        self.base_url = settings.ai_base_url.rstrip("/")
        self.model = settings.ai_model

    async def complete(self, messages: list[dict[str, str]]) -> str:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "messages": messages, "max_tokens": 800},
                )
                response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except (
            httpx.TimeoutException,
            httpx.RequestError,
            httpx.HTTPStatusError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
        ) as exc:
            raise AIProviderUnavailable from exc

        if not isinstance(content, str) or not content.strip() or len(content) > 8000:
            raise AIProviderUnavailable
        return content.strip()


def create_ai_provider(settings: Settings) -> AIProvider:
    if settings.ai_provider == "mock":
        return DevelopmentMockProvider()
    return OpenAICompatibleProvider(settings)
