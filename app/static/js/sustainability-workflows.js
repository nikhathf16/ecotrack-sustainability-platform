document.addEventListener("DOMContentLoaded", async () => {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const categories = ["electricity", "transportation", "water", "waste"];
  const assessmentTabs = [...document.querySelectorAll("[data-assessment-tab]")];
  const assessmentPanels = [...document.querySelectorAll("[data-assessment-panel]")];
  const activateAssessmentTab = (name, moveFocus = false) => {
    for (const tab of assessmentTabs) {
      const selected = tab.dataset.assessmentTab === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      tab.classList.toggle("active", selected);
    }
    for (const panel of assessmentPanels) panel.hidden = panel.dataset.assessmentPanel !== name;
    if (moveFocus) assessmentTabs.find((tab) => tab.dataset.assessmentTab === name)?.focus();
  };
  assessmentTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateAssessmentTab(tab.dataset.assessmentTab));
    tab.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowRight") next = (index + 1) % assessmentTabs.length;
      else if (event.key === "ArrowLeft") next = (index - 1 + assessmentTabs.length) % assessmentTabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = assessmentTabs.length - 1;
      if (next !== null && assessmentTabs.length) {
        event.preventDefault();
        activateAssessmentTab(assessmentTabs[next].dataset.assessmentTab, true);
      }
    });
  });
  const initialAssessmentTab = assessmentTabs.find((tab) => tab.getAttribute("aria-selected") === "true");
  if (initialAssessmentTab) activateAssessmentTab(initialAssessmentTab.dataset.assessmentTab);
  let pendingAssessmentAttempt = null;
  const idempotencyKey = (payload) => {
    const fingerprint = JSON.stringify(payload);
    if (pendingAssessmentAttempt?.fingerprint === fingerprint) return pendingAssessmentAttempt.key;
    if (!crypto?.getRandomValues) throw new Error("Secure submission identifiers are unavailable in this browser.");
    const random = crypto.getRandomValues(new Uint8Array(16));
    const key = `assessment-${Array.from(random, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
    pendingAssessmentAttempt = { fingerprint, key };
    return key;
  };
  const option = (select, value, text) => {
    const item = document.createElement("option"); item.value = value; item.textContent = text; select.append(item);
  };
  const syncCategory = (section) => {
    const status = section.querySelector("[data-answer-status]");
    const provided = section.querySelector("[data-provided-fields]");
    const isProvided = status.value === "provided";
    provided.hidden = !isProvided;
    provided.querySelectorAll("input, select").forEach((control) => {
      control.required = isProvided && !control.hasAttribute("data-optional-calculation-input");
      if (!isProvided) control.value = "";
    });
  };
  const initializeAnswers = async (form) => {
    const sections = form.querySelectorAll("[data-answer-category]");
    sections.forEach((section) => {
      const status = section.querySelector("[data-answer-status]");
      status.addEventListener("change", () => {
        syncCategory(section);
        section.querySelector("[data-transport-activity-code]")?.dispatchEvent(new Event("change"));
      });
      syncCategory(section);
    });
    const codeSelect = form.querySelector("[data-transport-activity-code]");
    if (!codeSelect) return;
    const response = await fetch("/api/v1/environmental-activities/catalog", { credentials: "same-origin", cache: "no-store" });
    if (!response.ok) throw new Error("Transportation definitions are unavailable.");
    const catalog = await response.json();
    if (!Array.isArray(catalog.transportation) || catalog.transportation.length !== 1 ||
        catalog.transportation[0]?.code !== "transportation.personal_road_vehicle_distance" ||
        !Array.isArray(catalog.attribute_options?.vehicle_type) || catalog.attribute_options.vehicle_type.length !== 2 ||
        !["two_wheeler", "car"].every((value) => catalog.attribute_options.vehicle_type.includes(value))) {
      throw new Error("Only Personal road-vehicle distance for a 2-wheeler or Car is supported. Reload this page and try again.");
    }
    for (const definition of catalog.transportation) option(codeSelect, definition.code, definition.display_name);
    const section = codeSelect.closest("[data-answer-category]");
    const unit = section.querySelector("[data-transport-unit]");
    const distanceFields = section.querySelector("[data-transport-distance-fields]");
    const roadVehicle = section.querySelector("[data-transport-road-vehicle-type]");
    const distanceFuel = section.querySelector("[data-transport-distance-fuel-type]");
    const mileageFields = section.querySelector("[data-transport-mileage-fields]");
    const mileageInput = section.querySelector("[data-transport-fuel-efficiency]");
    const updateTransportationFields = () => {
      const definition = catalog.transportation.find((item) => item.code === codeSelect.value);
      unit.replaceChildren();
      definition?.allowed_units.forEach((value) => option(unit, value, value));
      const isProvided = section.querySelector("[data-answer-status]").value === "provided";
      const personalDistance = isProvided && codeSelect.value === "transportation.personal_road_vehicle_distance";
      distanceFields.hidden = !personalDistance;
      roadVehicle.required = personalDistance;
      distanceFuel.required = personalDistance;
      const estimateMileage = personalDistance && ["two_wheeler", "car"].includes(roadVehicle.value) && distanceFuel.value === "petrol";
      mileageFields.hidden = !estimateMileage;
      mileageInput.required = estimateMileage;
      mileageInput.max = estimateMileage && roadVehicle.value === "car" ? "100" : "";
      const mileageLabel = typeof mileageFields.querySelector === "function"
        ? mileageFields.querySelector("[data-transport-mileage-label]") : null;
      if (mileageLabel) mileageLabel.textContent = roadVehicle.value === "car"
        ? "Your car's mileage (km per litre)" : "Your mileage (km/litre)";
      const mileageHelp = typeof mileageFields.querySelector === "function"
        ? mileageFields.querySelector("[data-transport-mileage-help]") : null;
      if (mileageHelp) mileageHelp.textContent = roadVehicle.value === "car"
        ? "Required for a petrol car distance estimate. Enter your own value; no default is substituted. Maximum accepted mileage: 100 km/L."
        : "Required for a petrol two-wheeler distance estimate. Enter your own mileage; no default is substituted.";
      if (!personalDistance) { roadVehicle.value = ""; distanceFuel.value = ""; mileageInput.value = ""; }
      if (!estimateMileage) mileageInput.value = "";
    };
    codeSelect.addEventListener("change", updateTransportationFields);
    codeSelect.dispatchEvent(new Event("change"));
    roadVehicle.addEventListener("change", updateTransportationFields);
    distanceFuel.addEventListener("change", updateTransportationFields);
  };
  const readAnswers = (form) => Object.fromEntries(categories.map((category) => {
    const section = form.querySelector(`[data-answer-category="${category}"]`);
    const status = section.querySelector("[data-answer-status]").value;
    if (status !== "provided") return [category, { status }];
    const answer = {
      status,
      quantity: section.querySelector("[data-answer-quantity]").value,
      unit: section.querySelector("[data-transport-unit], [data-answer-unit]").value,
    };
    if (category === "transportation") {
      answer.activity_code = section.querySelector("[data-transport-activity-code]").value;
      const roadVehicle = section.querySelector("[data-transport-road-vehicle-type]");
      const distanceFuel = section.querySelector("[data-transport-distance-fuel-type]");
      const mileage = section.querySelector("[data-transport-fuel-efficiency]");
      if (roadVehicle?.value) answer.vehicle_type = roadVehicle.value;
      if (distanceFuel?.value) answer.fuel_type = distanceFuel.value;
      if (mileage?.value) answer.fuel_efficiency_km_per_litre = mileage.value;
    }
    if (category === "water") {
      const system = section.querySelector("[data-water-system]");
      if (system?.value) answer.water_system = system.value;
    }
    if (category === "waste") {
      const wasteCategory = section.querySelector("[data-waste-category]")?.value;
      const treatment = section.querySelector("[data-waste-treatment]")?.value;
      const materialWeights = Object.fromEntries([...section.querySelectorAll("[data-waste-material]")]
        .filter((control) => control.value !== "")
        .map((control) => [control.dataset.wasteMaterial, control.value]));
      const materialTreatments = [...section.querySelectorAll("[data-waste-treatment-quantity]")]
        .filter((quantity) => quantity.value !== "")
        .map((quantity) => ({
          material: quantity.dataset.wasteTreatmentQuantity,
          quantity_kg: quantity.value,
          treatment: section.querySelector(`[data-waste-treatment-material="${quantity.dataset.wasteTreatmentQuantity}"]`)?.value || "",
        }));
      if (materialTreatments.length) answer.waste_material_treatments = materialTreatments;
      else {
        if (wasteCategory && treatment) {
          answer.waste_category = wasteCategory;
          answer.waste_treatment = treatment;
        }
        if (Object.keys(materialWeights).length) answer.waste_material_breakdown = materialWeights;
      }
    }
    return [category, answer];
  }));
  const addLine = (container, text, className = "mb-2") => { const line = document.createElement("p"); line.className = className; line.textContent = text; container.append(line); };
  const addHeading = (container, text) => { const heading = document.createElement("h3"); heading.className = "h5 mt-4 mb-2"; heading.textContent = text; container.append(heading); };
  const addDetails = (container, title, lines) => {
    const details = document.createElement("details");
    details.className = "assessment-supporting-details mt-3";
    const summary = document.createElement("summary");
    summary.textContent = title;
    details.append(summary);
    lines.forEach((line) => addLine(details, line));
    container.append(details);
  };
  const wasteMaterialLabel = (material) => ({
    paper_cardboard: "Paper/cardboard", plastic: "Plastic", glass: "Glass", metal: "Metal",
    organic_wet: "Organic/wet", other_unknown: "Other/unknown",
  }[material] || String(material || "unknown material").replaceAll("_", " "));
  const wasteTreatmentLabel = (treatment) => ({
    recycling: "recycling", landfill: "landfill", incineration: "incineration",
    composting: "composting", unknown: "unknown/not recorded",
  }[treatment] || String(treatment || "unknown").replaceAll("_", " "));
  const wasteScenarioShares = [
    { treatment: "recycling", percent: 50 },
    { treatment: "landfill", percent: 40 },
    { treatment: "incineration", percent: 10 },
  ];
  const exactPercentOf = (value, percent) => {
    const match = String(value ?? "").trim().match(/^(\d+)(?:\.(\d+))?$/);
    if (!match || !Number.isInteger(percent) || percent < 0) return null;
    const fraction = match[2] || "";
    const digits = `${match[1]}${fraction}`.replace(/^0+(?=\d)/, "");
    const scale = fraction.length + 2;
    const coefficient = (BigInt(digits || "0") * BigInt(percent)).toString().padStart(scale + 1, "0");
    let result = scale ? `${coefficient.slice(0, -scale)}.${coefficient.slice(-scale)}` : coefficient;
    while (result.includes(".") && result.endsWith("0")) result = result.slice(0, -1);
    if (result.endsWith(".")) result = result.slice(0, -1);
    return result || "0";
  };
  const formatAssessmentError = (detail) => {
    if (typeof detail === "string" && detail.trim()) return detail;
    if (!Array.isArray(detail)) return "Assessment was rejected. Check the dates and each selected answer, then try again.";
    const labels = {
      period_start: "Reporting period start", period_end: "Reporting period end",
      household_size: "Household size", general_location: "General location",
      quantity: "Measured quantity", unit: "Measurement unit", activity_code: "Transportation activity",
      fuel_type: "Fuel type", water_system: "Water system", waste_category: "Waste category",
      waste_treatment: "Waste treatment", status: "Answer status",
    };
    const messages = detail.map((item) => {
      const path = Array.isArray(item?.loc) ? item.loc.filter((part) => part !== "body") : [];
      const field = path.length ? (labels[String(path[path.length - 1])] || path.join(" › ")) : "Assessment";
      const message = String(item?.msg || "is invalid").replace(/^Value error,\s*/i, "");
      return `${field}: ${message}`;
    }).filter(Boolean);
    return messages.length ? messages.join("; ") : "Assessment was rejected. Check the dates and selected answers, then try again.";
  };
  const renderAssessment = (body) => {
    const results = document.querySelector("[data-assessment-results]");
    const emptyResults = document.querySelector("[data-assessment-empty]");
    let content = document.querySelector("[data-personal-results]");
    if (!results || !content || !body || !body.period_start || !body.period_end) return;
    content.replaceChildren();
    const start = new Date(`${body.period_start}T00:00:00Z`);
    const end = new Date(`${body.period_end}T00:00:00Z`);
    const month = start.getUTCFullYear() === end.getUTCFullYear() && start.getUTCMonth() === end.getUTCMonth()
      ? start.toLocaleDateString("en", { month: "long", year: "numeric", timeZone: "UTC" })
      : `${body.period_start} to ${body.period_end}`;
    addLine(content, `Selected reporting period: ${month} (${body.period_start} to ${body.period_end}). Coverage: ${body.coverage_status}.`, "mb-3 fw-semibold");
    addHeading(content, "Estimated emissions overview");
    const overviewContent = content;
    const emissionsUnitLabel = (unit) => ({ kgCO2: "kg CO2", kgCO2e: "kg CO2e" }[unit] || unit || "emissions unit unavailable");
    const categoryName = (name) => ({ electricity: "Electricity", transportation: "Transportation", water: "Water", waste: "Waste" }[name] || name);
    const factorDescription = (factor) => {
      if (!factor || typeof factor !== "object") return "No applicable factor was available for this period.";
      if (Object.keys(factor).length === 0) return "Factor provenance was not saved in this assessment snapshot.";
      const unit = emissionsUnitLabel(factor.emissions_unit);
      const rate = factor.value && factor.activity_unit ? `${factor.value} ${unit}/${factor.activity_unit}` : "The saved snapshot does not include a factor rate";
      const source = factor.source_name || factor.water_source_name || "Source details were not saved";
      const validity = factor.valid_from || factor.valid_to
        ? ` Valid ${factor.valid_from || "unspecified"} through ${factor.valid_to || "unspecified"}.`
        : factor.publication_date ? "" : " Validity interval not supplied.";
      const assumption = factor.assumption ? ` ${factor.assumption.replace(/[.]+$/, "")}.` : "";
      const method = factor.methodology ? ` Method: ${factor.methodology}.` : "";
      const publication = factor.publication_date
        ? ` Published ${factor.publication_date}. No source-defined validity interval; application policy: ${factor.application_period_policy || "not supplied"}.`
        : "";
      const components = factor.factor_components
        ? ` Factor components: TTW ${factor.factor_components.ttw_kg_co2e_per_litre}, WTT ${factor.factor_components.wtt_kg_co2e_per_litre}, WTW ${factor.factor_components.wtw_kg_co2e_per_litre} kg CO2e/L (${factor.factor_components.wtt_uplift_basis}).`
        : "";
      const waterIntensity = factor.water_energy_intensity_kwh_per_kl
        ? ` Historical Bengaluru proxy: ${factor.water_energy_intensity_kwh_per_kl} kWh/kL; not current supplier performance.` : "";
      const referencePeriod = factor.publication_date ? null : factor.reference_period || factor.water_reference_period;
      const reference = referencePeriod ? ` Reference period: ${referencePeriod}.` : "";
      const compostFactors = factor.ch4_kg_per_kg_wet_waste
        ? ` Compost factors: ${factor.ch4_kg_per_kg_wet_waste} kg CH4/kg wet waste and ${factor.n2o_kg_per_kg_wet_waste} kg N2O/kg wet waste; GWP100 CH4 ${factor.gwp100_ch4_non_fossil_ar6}, N2O ${factor.gwp100_n2o_ar6_errata_2025}.` : "";
      const grid = factor.grid_factor ? ` Grid electricity factor: ${factorDescription(factor.grid_factor)}` : "";
      const version = factor.version || factor.source_version || factor.water_source_version;
      return `${rate}. Source: ${source}${version ? ` (${version})` : ""}.${validity}${publication}${reference}${waterIntensity}${compostFactors}${components}${method}${assumption}${grid}`;
    };
    const explainUnavailable = (reason, answer) => {
      const messages = {
        no_factor_valid_for_period: "No electricity factor is configured with a validity interval covering the entire selected period.",
        multiple_factors_valid_for_period: "More than one electricity factor covers this period, so the calculation is withheld pending factor review.",
        no_fuel_factor_valid_for_selected_period: `No ${answer.fuel_type || "fuel"} factor is configured with a validity interval covering the entire selected period.`,
        multiple_fuel_factors_valid_for_selected_period: "More than one fuel factor covers this period, so the calculation is withheld pending factor review.",
        cross_category_accounting_boundary_not_proven: "The required shared accounting boundary has not been established for this category.",
        historical_water_proxy_not_compatible_with_complete_four_category_total: "The historical water proxy does not meet the strict complete-total boundary requirements.",
        user_supplied_fuel_efficiency_required_for_estimate: "Enter your own mileage to estimate fuel from distance; no default is substituted.",
        vehicle_fuel_or_type_not_supported_for_distance_estimate: "This distance, vehicle and fuel combination does not have a supported calculation method.",
        no_measured_organic_wet_mass_available_for_composting_method: "No measured organic-wet mass is available for the composting method; other or unclassified waste is not assigned this factor.",
        no_documented_household_recycling_process_factor_or_boundary: "No household recycling-process factor and accounting boundary are configured; no avoided-production credit is applied.",
        landfill_method_requires_site_and_historical_waste_stream_data: "A landfill estimate requires site-specific conditions and historical waste-stream data used by the IPCC method.",
        incineration_method_requires_facility_specific_process_and_gas_inputs: "An incineration estimate requires facility-specific process and greenhouse-gas inputs not collected here.",
        waste_treatment_not_recorded: "The treatment method was not recorded, so emissions remain unavailable.",
        material_composition_not_classified: "The material composition is unknown, so no treatment factor is selected.",
        water_system_boundary_not_selected_or_not_supported: "Select the documented Bengaluru 2016/17 proxy to calculate operational water-system energy; otherwise emissions remain unavailable.",
        historical_bus_factor_has_no_validity_interval_for_selected_period: "The stored historical bus factor has no verified validity interval for this selected period.",
        boundary_incompatible: "The category's factor boundary is not compatible with this subtotal.",
        unsupported: "No supported calculation method is available for this category and treatment.",
        metric_kgCO2e_not_in_operational_CO2_subtotal: "Transportation uses a fuel-cycle CO2e result, while this subtotal includes comparable operational CO2 results.",
        emissions_metric_or_factor_boundary_not_compatible_with_verified_grid_CO2_subset: "The category's emissions metric or factor boundary differs from the verified grid-operational CO2 subset.",
        incompatible_metric_or_boundary: "The category's emissions metric or factor boundary is not compatible with this subtotal.",
        no_supported_waste_category_treatment_method: "No verified emissions method is configured for this waste category and treatment. Recycling remains unquantified; no factor or avoided-production credit is applied.",
      };
      if (reason === "no_factor_valid_for_period" && answer?.water_system === "bengaluru_centralized_2016_17") {
        return "The date-valid grid factor needed to calculate emissions from the historical Bengaluru energy proxy does not cover the full selected period.";
      }
      return messages[reason] || "A required factor or compatible method is unavailable for this selected input and period.";
    };
    const home = body.domain_results?.home_energy;
    const activity = home?.activities?.find((item) => item.activity_key === "grid_electricity_kwh")
      || home?.activities?.find((item) => item.status === "calculated");
    const summary = body.calculation_summary;
    const combined = summary?.combined_emissions_summary;
    const complete = summary?.complete_four_category_total;
    const quantified = summary?.total_quantified_emissions_estimate;
    const matchesAssessmentPeriod = (candidate) => Boolean(candidate)
      && (!candidate.period_start || candidate.period_start === body.period_start)
      && (!candidate.period_end || candidate.period_end === body.period_end);
    const categorySources = {
      electricity: { status: activity?.status, value: activity?.emissions_kg_co2, unit: "kgCO2", reason: activity?.reason, result: activity, answer: body.answers?.electricity },
      transportation: { status: body.domain_results?.transport?.status, value: body.domain_results?.transport?.emissions, unit: body.domain_results?.transport?.emissions_unit, reason: body.domain_results?.transport?.reason, result: body.domain_results?.transport, answer: body.answers?.transportation },
      water: { status: body.domain_results?.water?.status, value: body.domain_results?.water?.emissions, unit: body.domain_results?.water?.emissions_unit, reason: body.domain_results?.water?.reason, result: body.domain_results?.water, answer: body.answers?.water },
      waste: { status: body.domain_results?.waste?.status, value: body.domain_results?.waste?.emissions, unit: body.domain_results?.waste?.emissions_unit, reason: body.domain_results?.waste?.reason, result: body.domain_results?.waste, answer: body.answers?.waste },
    };
    const quantifiedMatches = matchesAssessmentPeriod(quantified) && quantified?.value != null && quantified.unit === "kgCO2e"
      && ["calculated", "partial"].includes(quantified.status);
    const hasWaterProxy = Boolean(quantified?.category_contributions?.some((item) => item.category === "water"
      && item.accounting_boundary === "water_system_operational_electricity_historical_proxy"));
    const hasPartialWasteEstimate = Boolean(quantified?.category_contributions?.some((item) => item.category === "waste"
      && item.coverage_status === "partial"));
    const totalCard = document.createElement("section");
    totalCard.className = "border rounded p-3 p-md-4 mb-3 bg-light";
    const totalHeading = document.createElement("h3");
    totalHeading.className = "h5 mb-2";
    totalHeading.textContent = "Total quantified emissions estimate (available category results)";
    totalCard.append(totalHeading);
    const totalValue = document.createElement("p");
    totalValue.className = "fs-2 fw-bold mb-2";
    totalValue.textContent = quantifiedMatches
      ? `${quantified.value} kg CO2e`
      : "Not quantified";
    totalCard.append(totalValue);
    if (quantifiedMatches) {
      addLine(totalCard, `Reporting period: ${quantified.period_start} to ${quantified.period_end}.`, "mb-2");
    } else {
      addLine(totalCard, "No saved same-period category result is available with the required unit, factor source, and accounting boundary.", "mb-2");
    }
    const disclaimer = quantifiedMatches && hasWaterProxy && hasPartialWasteEstimate
      ? "This is a quantified estimate based on available category results, not a complete personal carbon footprint. Water uses a historical proxy, and only composted organic waste is quantified."
      : [
        quantifiedMatches
          ? "This is a quantified estimate based on available category results, not a complete personal carbon footprint."
          : "No quantified category result is available for this period. This is not a complete personal carbon footprint, and unavailable emissions are not treated as zero.",
        hasWaterProxy ? "Water uses a historical proxy." : "Water is included only when a saved estimate is available.",
        hasPartialWasteEstimate
          ? "Only the supported composted organic-waste portion is quantified; other waste remains unquantified."
          : "Waste without a supported treatment method remains unquantified, not zero.",
      ].join(" ");
    addLine(totalCard, disclaimer, "alert alert-warning mb-0");
    overviewContent.append(totalCard);

    const categoryGrid = document.createElement("div");
    categoryGrid.className = "row g-3 mb-3";
    for (const category of categories) {
      const item = categorySources[category];
      const column = document.createElement("div");
      column.className = "col-12 col-md-6";
      const card = document.createElement("section");
      card.className = "h-100 border rounded p-3";
      card.setAttribute("aria-label", `${categoryName(category)} emissions summary`);
      const heading = document.createElement("h3");
      heading.className = "h6 mb-2";
      heading.textContent = categoryName(category);
      card.append(heading);
      if (item.value != null && ["kgCO2", "kgCO2e"].includes(item.unit) && ["calculated", "estimated"].includes(item.status)) {
        addLine(card, `${item.value} ${emissionsUnitLabel(item.unit)}`, "fs-5 fw-semibold mb-1");
        const coverage = item.result?.coverage_status === "partial" ? " · partial coverage" : "";
        addLine(card, `${item.status === "estimated" ? "Estimated" : "Calculated"}${coverage}`, "text-secondary mb-0");
      } else {
        const reason = item.reason ? explainUnavailable(item.reason, item.answer || {}) : "No saved emissions result is available.";
        addLine(card, `Not quantified${item.answer?.status === "not_applicable" ? " · not applicable" : ""}`, "fw-semibold mb-1");
        addLine(card, reason, "text-secondary mb-0");
      }
      column.append(card);
      categoryGrid.append(column);
    }
    overviewContent.append(categoryGrid);

    const methodologyDetails = document.createElement("details");
    methodologyDetails.className = "assessment-supporting-details mt-3";
    const methodologySummary = document.createElement("summary");
    methodologySummary.textContent = "Calculation methodology and limitations";
    methodologyDetails.append(methodologySummary);
    const methodologyContent = document.createElement("div");
    methodologyContent.className = "pt-2";
    methodologyDetails.append(methodologyContent);
    content = methodologyContent;

    if (quantifiedMatches) {
      addLine(content, "This presentation subtotal sums saved same-period category results expressed as kg CO2e. It is not a verified complete personal footprint, and disclosed category boundaries are not assumed equivalent.", "form-text");
      for (const item of quantified.category_contributions || []) {
        const sources = (item.factor_provenance || []).map((source) => `${source.source_name}${source.version || source.source_version ? ` (${source.version || source.source_version})` : ""}`).join("; ") || "factor provenance not saved";
        const wasteCoverage = item.category === "waste" && item.coverage_status === "partial"
          ? "; this estimate covers only the supported measured composting portion; other waste remains unquantified" : "";
        addLine(content, `${categoryName(item.category)}: ${item.value_kg_co2e} kg CO2e${item.source_unit === "kgCO2" ? " (CO2 expressed as CO2e using GWP100(CO2) = 1)" : ""}; accounting boundary: ${item.accounting_boundary}; factor source: ${sources}${wasteCoverage}.`);
      }
      const wastePartial = quantified.category_contributions?.some((item) => item.category === "waste" && item.coverage_status === "partial");
      if (wastePartial) addLine(content, "Waste emissions cover only the supported measured composting portion. Other measured materials and unallocated mass remain unquantified, not zero.");
      if (quantified.excluded_categories?.length) {
        addLine(content, `Not included in this subtotal: ${quantified.excluded_categories.map((item) => `${categoryName(item.category)} (${explainUnavailable(item.reason, body.answers?.[item.category] || {}).replace(/[.?!]+$/, "")})`).join("; ")}.`);
      }
    } else {
      addLine(content, "No same-period saved category result is eligible for this presentation subtotal. Unavailable emissions are not treated as zero.");
    }
    if (matchesAssessmentPeriod(complete) && complete?.status === "calculated" && complete.value != null && complete.unit === "kgCO2e") {
      addLine(content, `Strict compatible four-category result: ${complete.value} kg CO2e for this period. This four-category result is not every source of personal emissions.`, "form-text");
    } else {
      addLine(content, "No strict compatible four-category total is claimed for this snapshot.", "form-text");
      const exclusions = complete?.excluded_categories || [];
      if (exclusions.length) addLine(content, `Strict four-category conditions not met: ${exclusions.map((item) => `${categoryName(item.category)} (${explainUnavailable(item.reason, body.answers?.[item.category] || {}).replace(/[.?!]+$/, "")})`).join("; ")}.`);
    }
    if ((!matchesAssessmentPeriod(complete) || complete?.status !== "calculated")
      && matchesAssessmentPeriod(combined) && combined?.status === "partial" && combined.value != null && combined.unit === "kgCO2e") {
      const waterIsHistoricalProxy = combined.category_contributions?.some((item) => item.category === "water")
        && body.domain_results?.water?.accounting_boundary === "water_system_operational_electricity_historical_proxy";
      addLine(content, `Separate compatible partial subtotal (kg CO2e; not all four categories): ${combined.value} for ${combined.period_start || body.period_start} to ${combined.period_end || body.period_end}.`, "mb-2 fw-semibold");
      addLine(content, `This is a different, stricter compatibility subtotal. Do not add it to the total quantified estimate.${waterIsHistoricalProxy ? " It includes the estimated historical Bengaluru water-system proxy." : ""} CO2-only contributions are expressed as CO2e using GWP100(CO2) = 1.`, "form-text");
      for (const item of combined.category_contributions || []) {
        addLine(content, `${categoryName(item.category)}: ${item.value_kg_co2e} kg CO2e${item.source_unit === "kgCO2" ? " (CO2 converted using GWP100 = 1)" : ""}.`);
      }
      if (combined.basis) addLine(content, combined.basis);
      if (combined.excluded_categories?.length) {
        addLine(content, `Excluded from compatible subtotal: ${combined.excluded_categories.map((item) => `${categoryName(item.category)} (${explainUnavailable(item.reason, body.answers?.[item.category] || {}).replace(/[.?!]+$/, "")})`).join("; ")}.`);
      }
    } else if ((!matchesAssessmentPeriod(complete) || complete?.status !== "calculated")
      && (!combined || matchesAssessmentPeriod(combined))) {
      const legacySummaryMissing = !combined;
      addLine(content, legacySummaryMissing
        ? "The strict compatibility subtotal is absent from this historical snapshot; saved category emissions were not recalculated."
        : "Strict compatible partial subtotal is not available for this period and saved factor provenance.", "mb-2 fw-semibold fs-5");
      if (combined?.excluded_categories?.length) {
        addLine(content, `Excluded from compatible subtotal: ${combined.excluded_categories.map((item) => `${categoryName(item.category)} (${explainUnavailable(item.reason, body.answers?.[item.category] || {}).replace(/[.?!]+$/, "")})`).join("; ")}.`);
      }
    }
    if (summary) {
      const partial = summary.partial_total;
      const supportingLines = [];
      if (matchesAssessmentPeriod(partial) && partial?.status === "calculated" && typeof partial.value === "string") {
        supportingLines.push(`Operational CO2 subtotal: ${partial.value} kg CO2, ${partial.period_start} to ${partial.period_end}. Included: ${partial.included_categories.map(categoryName).join(", ")}.`);
        if (partial.basis) supportingLines.push(partial.basis);
        const combinedUsesSameCO2 = combined?.value != null
          && combined.included_categories?.length === partial.included_categories?.length
          && combined.included_categories?.every((category) => partial.included_categories?.includes(category))
          && (combined.category_contributions || []).every((item) => item.source_unit === "kgCO2");
        if (combinedUsesSameCO2) {
          supportingLines.push("The values may be numerically equal because every included contribution is CO2 and GWP100(CO2) = 1. They express the same emissions in different units; do not add the two subtotals together.");
        }
      } else {
        supportingLines.push("Operational CO2 subtotal: Unavailable; no compatible calculated categories are available for this assessment period.");
      }
      const exclusions = partial?.excluded_categories || [];
      if (exclusions.length) {
        const reasons = {
          not_kgCO2_with_comparable_grid_factor_provenance: "unit or factor boundary is incompatible",
          reporting_period_differs_from_assessment: "reporting period differs",
          grid_factor_or_operational_boundary_differs: "grid factor or operational boundary differs",
          calculated_value_missing_or_invalid: "calculated value is missing or invalid",
          no_factor_valid_for_period: "no electricity factor covers the full reporting period",
          no_fuel_factor_valid_for_selected_period: "no fuel factor covers the full reporting period",
          multiple_fuel_factors_valid_for_selected_period: "multiple fuel factors match this period",
          user_supplied_fuel_efficiency_required_for_estimate: "user mileage is required to estimate fuel use",
          no_supported_waste_category_treatment_method: "no supported factor and method for this treatment",
          metric_kgCO2e_not_in_operational_CO2_subtotal: "Transportation uses a petrol well-to-wheel kg CO2e factor, while this subtotal includes only comparable grid-operational kg CO2 results",
          emissions_metric_or_factor_boundary_not_compatible_with_verified_grid_CO2_subset: "Transportation uses a petrol well-to-wheel factor (tailpipe plus upstream fuel supply), unlike the electricity and water grid-operational CO2 boundary",
          incompatible_metric_or_boundary: "Transportation's well-to-wheel fuel-cycle boundary is not comparable with the grid-operational CO2 subtotal",
          not_kgCO2_with_comparable_grid_factor_provenance: "The metric or factor provenance is not comparable with the grid-operational CO2 subtotal",
        };
        supportingLines.push(`Excluded from that operational CO2 subtotal: ${exclusions.map((item) => `${categoryName(item.category)} (${reasons[item.reason] || explainUnavailable(item.reason, {})})`).join("; ")}.`);
      }
      addDetails(content, "Supporting calculation — operational CO2 only (not CO2e)", supportingLines);
    }
    if (body.total_kg_co2 != null && !activity?.emissions_kg_co2) {
      addLine(content, `Saved electricity result: ${body.total_kg_co2} kg CO2. This is not a four-category total.`);
    }
    addHeading(content, "Category results and calculation details");
    for (const category of categories) {
      const answer = body.answers?.[category] || { status: "unknown" };
      const label = category.charAt(0).toUpperCase() + category.slice(1);
      const domainKey = { electricity: "home_energy", transportation: "transport", water: "water", waste: "waste" }[category];
      const domain = body.domain_results?.[domainKey];
      const wasteActivity = category === "waste" && Array.isArray(domain?.activities) ? domain.activities[0] : null;
      const details = category === "transportation"
        ? [answer.vehicle_type, answer.fuel_type, answer.fuel_efficiency_km_per_litre ? `user-supplied mileage ${answer.fuel_efficiency_km_per_litre} km/L` : null, answer.ev_charging_in_household_electricity ? `EV included in home electricity: ${answer.ev_charging_in_household_electricity}` : null].filter(Boolean).join(", ")
        : category === "water" ? answer.water_system || ""
        : category === "waste" ? [answer.waste_category, answer.waste_treatment].filter(Boolean).join(" / ") : "";
      addLine(content, answer.status === "provided"
        ? `${label}: measured ${answer.quantity} ${answer.unit}${answer.activity_code ? ` (${answer.activity_code})` : ""}${details ? ` · ${details}` : ""}.`
        : `${label}: ${answer.status.replaceAll("_", " ")}.`);
      const treatmentResults = Array.isArray(wasteActivity?.material_treatment_results)
        ? wasteActivity.material_treatment_results : [];
      if (category === "waste" && answer.status === "provided") {
        const savedTreatments = Array.isArray(answer.waste_material_treatments) ? answer.waste_material_treatments : [];
        if (savedTreatments.length) {
          for (const entry of savedTreatments) {
            addLine(content, `Measured waste entry — ${wasteMaterialLabel(entry.material)}: ${entry.quantity_kg} kg; treatment: ${wasteTreatmentLabel(entry.treatment)}.`);
            const result = treatmentResults.find((item) => item.material === entry.material && item.treatment === entry.treatment);
            if (result?.status === "estimated") {
              addLine(content, `${wasteMaterialLabel(entry.material)} emissions: estimated for the supported treatment method.`);
            } else if (result?.status === "unavailable") {
              const why = explainUnavailable(result.reason, answer).replace(/[.?!]+$/, "");
              addLine(content, `${wasteMaterialLabel(entry.material)} emissions: unavailable — ${why}. No factor is applied to this entry.`);
            } else if (!result) {
              addLine(content, `${wasteMaterialLabel(entry.material)} emissions: no per-material calculation result is saved.`);
            }
          }
          if (wasteActivity?.unallocated_material_kg != null && Number(wasteActivity.unallocated_material_kg) > 0) {
            addLine(content, `Unallocated measured waste: ${wasteActivity.unallocated_material_kg} kg; no material or treatment is inferred, and no factor is applied.`);
          }
        } else if (answer.waste_material_breakdown && typeof answer.waste_material_breakdown === "object") {
          const weights = Object.entries(answer.waste_material_breakdown).filter(([, amount]) => amount != null && String(amount) !== "0");
          if (weights.length) {
            for (const [material, amount] of weights) {
              addLine(content, `Measured waste material — ${wasteMaterialLabel(material.replace(/_kg$/, ""))}: ${amount} kg; treatment: not recorded per material.`);
            }
          }
          const unallocated = wasteActivity?.unallocated_material_kg;
          if (unallocated != null && Number(unallocated) > 0) {
            addLine(content, `Unallocated measured waste: ${unallocated} kg; composition and treatment are not recorded.`);
          }
          addLine(content, "No per-material treatment split was saved; emissions for unsupported or unclassified mass remain unavailable, not zero.");
        } else if (answer.quantity != null) {
          addLine(content, `No material-specific quantities and treatments were saved with this assessment. The recorded total is ${answer.quantity} kg (${details || "category or treatment not recorded"}); material composition cannot be inferred.`);
        }
      }
      const renderTreatmentResults = (item) => {
        if (!Array.isArray(item?.material_treatment_results)) return;
        for (const entry of item.material_treatment_results) {
          const name = wasteMaterialLabel(entry.material);
          if (entry.status === "estimated" && !answer.waste_material_treatments?.length) {
            addLine(content, `${name}: ${entry.quantity_kg} kg; treatment ${wasteTreatmentLabel(entry.treatment)} — estimated composting calculation.`);
          } else if (entry.status === "unavailable" && !answer.waste_material_treatments?.length) {
            addLine(content, `${name}: ${entry.quantity_kg} kg; treatment ${wasteTreatmentLabel(entry.treatment)} — emissions unavailable (${explainUnavailable(entry.reason, answer).replace(/[.?!]+$/, "")}).`);
          }
        }
        if (!answer.waste_material_treatments?.length && item.unallocated_material_kg != null && Number(item.unallocated_material_kg) > 0) {
          addLine(content, `Unallocated measured waste: ${item.unallocated_material_kg} kg; treatment and emissions remain unknown.`);
        }
      };
      if (category === "waste" && body.period_start === "2025-09-01" && body.period_end === "2025-09-30"
        && answer.status === "provided" && /^54(?:\.0+)?$/.test(String(answer.quantity ?? "")) && answer.waste_category === "dry_recyclable"
        && answer.waste_treatment === "disposed" && !answer.waste_material_treatments?.length) {
        const scenario = wasteScenarioShares.map((item) => ({
          ...item,
          mass: exactPercentOf(answer.quantity, item.percent),
        }));
        if (scenario.every((item) => item.mass != null)) {
          addLine(content, `Illustrative treatment allocation only (assumed, not measured): ${scenario.map((item) => `${item.percent}% ${item.treatment} = ${item.mass} kg`).join("; ")}. No waste emissions are calculated from this allocation.`, "coverage-note mb-2");
          addDetails(content, "Waste scenario assumptions and limitations", [
            "The 50% recycling, 40% landfill, and 10% incineration shares sum to 100%. They are provisional scenario assumptions, not recorded treatment measurements. Changing these shares or the actual material composition changes the scenario.",
            "NITI Aayog, Scenarios Towards Viksit Bharat and Net Zero — Sectoral Insights: Waste (Vol. 8, 2026), describes national municipal-waste composition and inventory scenarios. Those data are not a measured composition or per-household emission factor for this dry-recyclable record.",
            "The German Environment Agency's 2019 India waste study describes its general Bengaluru municipal solid waste mix as approximate guidance and notes dry waste could contain non-recyclable or low-quality material. It cannot establish this household's paper, plastic, glass, metal, or other fractions.",
            "The 2006 IPCC Guidelines for National Greenhouse Gas Inventories, Volume 5, Chapters 3 and 5, require waste-type composition and disposal-site/history parameters for landfill estimates; incineration methods require material-specific dry-matter, carbon, fossil-carbon, and oxidation inputs. Recycling-process emissions or avoided-production credits are not quantified here.",
            "Waste emissions therefore remain unavailable for this scenario. Unquantified treatment or material mass is not treated as zero and is not included in the combined estimate.",
          ]);
        }
      }
      if (category !== "electricity" && domain?.status === "estimated" && domain.emissions != null && domain.emissions_unit) {
        const item = domain.activities?.[0];
        const factor = item?.factor || {};
        const sources = [factor.source_name, factor.water_source_name, factor.grid_factor?.source_name].filter(Boolean).join("; ") || "documented default source";
        const calculation = item?.estimated_fuel_litres != null
          ? (item.fuel_efficiency_km_per_litre != null
            ? `Estimated fuel: ${item.estimated_fuel_litres} L = ${answer.quantity} ${answer.unit} / ${item.fuel_efficiency_km_per_litre} km/L; user-supplied mileage, not a default. `
            : `Estimated fuel consumption: ${item.estimated_fuel_litres} L; mileage details are not present in this saved snapshot. `)
          : "";
        if (category === "water" && item?.water_energy_proxy_kwh != null) {
          addLine(content, `Estimated water emissions (historical proxy): ${domain.emissions} ${emissionsUnitLabel(domain.emissions_unit)} for ${body.period_start} to ${body.period_end}.`, "mb-2 fw-semibold");
          addLine(content, "This estimate uses a historical Bengaluru 2016/17 water-system energy benchmark. It is not a current supplier-specific water emissions factor or verified current water-system performance. Actual emissions may differ.", "alert alert-warning");
          addDetails(content, "Water proxy calculation details", [
            `Historical proxy energy: ${item.water_energy_proxy_kwh} kWh. Energy intensity: ${item.water_energy_intensity_kwh_per_kl || factor.water_energy_intensity_kwh_per_kl || "not supplied"} kWh/kL.`,
            factorDescription(factor),
          ]);
        } else {
          addLine(content, `${label} emissions estimate for ${body.period_start} to ${body.period_end}: ${domain.emissions} ${emissionsUnitLabel(domain.emissions_unit)}. ${calculation}${factorDescription(factor)}`);
        }
      } else if (category !== "electricity" && answer.status === "provided" && domain?.status === "unavailable") {
        const item = domain.activities?.[0];
        if (category === "waste") renderTreatmentResults(item);
        if (category === "waste" && item?.measured_material_kg) {
          const known = Object.entries(item.measured_material_kg).map(([material, amount]) => `${material.replace("_kg", "")}: ${amount} kg`).join(", ");
          addLine(content, `User-entered waste material weights: ${known || "none"}; unallocated measured mass: ${item.unallocated_material_kg} kg. No emissions are assigned to unclassified mass.`);
        }
        const estimatedFuel = item?.estimated_fuel_litres != null
          ? ` Fuel consumption estimate: ${item.estimated_fuel_litres} L, using your ${item.fuel_efficiency_km_per_litre} km/L value; this remains an estimate.` : "";
        const waterProxy = category === "water" && item?.water_energy_proxy_kwh != null
          ? ` Historical water-system energy proxy: ${item.water_energy_proxy_kwh} kWh; emissions remain unavailable.` : "";
        const wasteReason = category === "waste" ? (domain.reason || item?.reason) : null;
        const reasonDisclosure = wasteReason ? ` Reason: ${explainUnavailable(wasteReason, answer)}` : "";
        addLine(content, `${label} emissions: Unavailable. ${reasonDisclosure || explainUnavailable(item?.reason || domain.reason, answer)}${waterProxy}${estimatedFuel}`);
        if (category === "water" && item?.water_energy_proxy_kwh != null) {
          addLine(content, "This estimate uses a historical Bengaluru 2016/17 water-system energy benchmark. It is not a current supplier-specific water emissions factor or verified current water-system performance. Actual emissions may differ.", "alert alert-warning");
        }
      } else if (category !== "electricity" && answer.status === "provided" && domain?.status === "estimated") {
        addLine(content, `${label} emissions: Unavailable; the saved result has no valid emissions value and unit.`);
      }
      if (category === "waste" && domain?.status === "estimated") renderTreatmentResults(domain.activities?.[0]);
      if (category === "waste" && domain?.status === "estimated" && domain.activities?.[0]?.measured_material_kg) {
        const item = domain.activities[0];
        const known = Object.entries(item.measured_material_kg).map(([material, amount]) => `${material.replace("_kg", "")}: ${amount} kg`).join(", ");
        addLine(content, `User-entered waste material weights: ${known || "none"}; unallocated measured mass: ${item.unallocated_material_kg} kg.`);
        if (item.unquantified_quantity_kg != null) {
          addLine(content, `The composting estimate applies only to ${item.calculated_quantity_kg} kg of measured organic/wet waste. ${item.unquantified_quantity_kg} kg is outside this calculation and is not treated as zero emissions.`);
        } else if (item.material_breakdown_note) {
          addLine(content, item.material_breakdown_note);
        }
      }
    }
    const recommendations = Array.isArray(body.recommendations) ? body.recommendations : [];
    if (recommendations.length) {
      addLine(overviewContent, `Recommendations generated: ${recommendations.map((item) => item.title).join("; ")}. Expected emissions benefit is not estimated.`);
    } else addLine(overviewContent, "No recommendations were triggered by the answers in this assessment.");
    overviewContent.append(methodologyDetails);
    results.hidden = false;
    if (emptyResults) emptyResults.hidden = true;
  };

  const assessmentForm = document.querySelector("[data-personal-assessment-form]");
  const assessmentLoadState = document.querySelector("[data-assessment-load-state]");
  const setAssessmentLoadState = (message, mode = "info", retry = false) => {
    if (!assessmentLoadState) return;
    assessmentLoadState.hidden = false;
    assessmentLoadState.className = `alert alert-${mode} mt-3`;
    const messageNode = assessmentLoadState.querySelector("[data-assessment-load-message]");
    const retryButton = assessmentLoadState.querySelector("[data-assessment-load-retry]");
    if (messageNode) messageNode.textContent = message;
    if (retryButton) retryButton.hidden = !retry;
  };
  let latestLoadVersion = 0;
  const loadLatestAssessment = async () => {
    const version = ++latestLoadVersion;
    setAssessmentLoadState("Loading your latest saved assessment…");
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch("/api/v1/sustainability/assessments/latest", {
        credentials: "same-origin", signal: controller.signal,
      });
      if (!response.ok) throw new Error("Saved assessment could not be loaded.");
      const payload = await response.json();
      if (version !== latestLoadVersion) return;
      if (!payload || !Object.prototype.hasOwnProperty.call(payload, "assessment")) {
        throw new Error("Saved assessment response is invalid.");
      }
      if (payload.assessment == null) {
        const results = document.querySelector("[data-assessment-results]");
        const emptyResults = document.querySelector("[data-assessment-empty]");
        if (results) results.hidden = true;
        if (emptyResults) emptyResults.hidden = false;
        setAssessmentLoadState("No previous assessment found. Save an assessment to see your results here.");
        return;
      }
      const saved = payload.assessment;
      if (!saved.period_start || !saved.period_end || !saved.answers || !saved.domain_results) {
        throw new Error("Saved assessment response is incomplete.");
      }
      renderAssessment(saved);
      setAssessmentLoadState("Showing the latest saved assessment snapshot. Historical results are not recalculated.");
    } catch (error) {
      if (version !== latestLoadVersion) return;
      setAssessmentLoadState("Unable to load saved results. The assessment form is still available.", "warning", true);
    } finally {
      clearTimeout(timeout);
    }
  };
  const loadRetry = assessmentLoadState?.querySelector("[data-assessment-load-retry]");
  loadRetry?.addEventListener("click", () => loadLatestAssessment());
  if (assessmentForm) initializeAnswers(assessmentForm).catch((error) => {
    const target = assessmentForm.querySelector("[data-assessment-error]"); target.textContent = error.message; target.hidden = false;
  });
  if (assessmentForm) assessmentForm.addEventListener("invalid", (event) => {
    const panel = event.target.closest?.("[data-assessment-panel]");
    if (panel && panel.hidden) activateAssessmentTab(panel.dataset.assessmentPanel);
  }, true);
  if (assessmentForm) assessmentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const success = assessmentForm.querySelector("[data-assessment-success]");
    const errorBox = assessmentForm.querySelector("[data-assessment-error]");
    success.hidden = true; errorBox.hidden = true;
    if (!assessmentForm.reportValidity()) return;
    const form = new FormData(assessmentForm);
    const periodStart = form.get("period_start"); const periodEnd = form.get("period_end");
    if (periodEnd < periodStart) { errorBox.textContent = "Reporting period end must be on or after start."; errorBox.hidden = false; return; }
    const wasteSection = assessmentForm.querySelector('[data-answer-category="waste"]');
    const wasteCategory = wasteSection?.querySelector("[data-waste-category]")?.value;
    const wasteTreatment = wasteSection?.querySelector("[data-waste-treatment]")?.value;
    if ((wasteCategory && !wasteTreatment) || (!wasteCategory && wasteTreatment)) {
      errorBox.textContent = "Select both a waste category and treatment, or leave both blank.";
      errorBox.hidden = false;
      return;
    }
    const treatmentQuantities = [...(wasteSection?.querySelectorAll?.("[data-waste-treatment-quantity]") || [])];
    const treatmentRows = treatmentQuantities.map((quantity) => ({
      quantity: quantity.value.trim(),
      treatment: wasteSection.querySelector(`[data-waste-treatment-material="${quantity.dataset.wasteTreatmentQuantity}"]`)?.value || "",
    }));
    if (treatmentRows.some((row) => row.quantity && !row.treatment)) {
      errorBox.textContent = "Choose the actual treatment for each material quantity, or select Unknown / not recorded.";
      errorBox.hidden = false;
      return;
    }
    if (treatmentRows.some((row) => !row.quantity && row.treatment)) {
      errorBox.textContent = "Enter a measured quantity for each selected material treatment.";
      errorBox.hidden = false;
      return;
    }
    if (treatmentRows.some((row) => row.quantity) && (wasteCategory || wasteTreatment)) {
      errorBox.textContent = "Use either the legacy whole-total category/treatment or per-material entries, not both.";
      errorBox.hidden = false;
      return;
    }
    const household = form.get("household_size");
    const payload = {
      period_start: periodStart,
      period_end: periodEnd,
      profile: {
        household_size: household ? Number(household) : null,
        general_location: form.get("general_location") || null,
        living_arrangement: form.get("living_arrangement"),
      },
      answers: readAnswers(assessmentForm),
      habits: Object.fromEntries(["uses_led_lighting", "public_transport_available", "known_water_leak", "separates_waste"].map((key) => [key, form.get(key)])),
    };
    const button = assessmentForm.querySelector('button[type="submit"]'); button.disabled = true;
    latestLoadVersion += 1;
    let responseReceived = false;
    try {
      const key = idempotencyKey(payload);
      const response = await fetch("/api/v1/sustainability/assessments", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "Idempotency-Key": key },
        body: JSON.stringify(payload),
      });
      responseReceived = true;
      const body = await response.json();
      if (!response.ok) throw new Error(formatAssessmentError(body.detail));
      success.textContent = "Assessment saved. Its historical results will not be recalculated."; success.hidden = false;
      renderAssessment(body);
      activateAssessmentTab("results");
      setAssessmentLoadState("Showing the saved assessment result snapshot. Historical results are not recalculated.");
      pendingAssessmentAttempt = null;
    } catch (error) { errorBox.textContent = error.message || "Assessment could not be saved."; errorBox.hidden = false; }
    finally {
      if (responseReceived) pendingAssessmentAttempt = null;
      button.disabled = false;
    }
  });
  if (assessmentForm) await loadLatestAssessment();

  const checkinForm = document.querySelector("[data-monthly-checkin-form]");
  const recommendationsContainer = checkinForm?.querySelector("[data-checkin-recommendations]");
  const checkinMonth = checkinForm?.querySelector('[name="month"]');
  const selectedCheckinPanel = checkinForm?.querySelector("[data-checkin-selected-record]");
  const checkinSaveButton = checkinForm?.querySelector('button[type="submit"]');
  let recommendations = [];
  let checkinRecords = [];
  const monthLabel = (month) => {
    const match = /^(\d{4})-(\d{2})$/.exec(String(month || ""));
    if (!match || Number(match[2]) < 1 || Number(match[2]) > 12) return String(month || "Unknown month");
    return new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, 1)).toLocaleDateString("en", {
      month: "long", year: "numeric", timeZone: "UTC",
    });
  };
  const measurementText = (category, answer) => {
    const name = { electricity: "Electricity", transportation: "Transportation", water: "Water", waste: "Waste" }[category] || category;
    if (!answer || answer.status !== "provided" || answer.quantity == null || !answer.unit) {
      const status = answer?.status === "not_applicable" ? "not applicable" : answer?.status === "unknown" ? "not recorded" : "unavailable";
      return `${name}: ${status}.`;
    }
    const activity = category === "transportation" && answer.activity_code
      ? `; activity type: ${answer.activity_code.replace(/^transportation\./, "").replaceAll("_", " ")}` : "";
    return `${name}: ${answer.quantity} ${answer.unit}${activity}.`;
  };
  const renderSelectedCheckin = () => {
    if (!checkinForm || !checkinMonth || !selectedCheckinPanel) return;
    const selectedMonth = checkinMonth.value;
    selectedCheckinPanel.replaceChildren();
    if (!selectedMonth) {
      addLine(selectedCheckinPanel, "Choose a reporting month to view its saved measurements or enter a new check-in.");
      return;
    }
    const saved = checkinRecords.find((item) => String(item.month_start || "").slice(0, 7) === selectedMonth);
    if (checkinSaveButton) {
      checkinSaveButton.textContent = saved ? "Saved snapshot is immutable" : "Save monthly snapshot";
      checkinSaveButton.disabled = Boolean(saved);
    }
    const controls = [...checkinForm.querySelectorAll("input, select, textarea, button")];
    for (const control of controls) {
      if (control === checkinMonth) continue;
      control.disabled = Boolean(saved);
    }
    const heading = document.createElement("h3");
    heading.className = "h6";
    heading.textContent = monthLabel(selectedMonth);
    selectedCheckinPanel.append(heading);
    if (!saved) {
      addLine(selectedCheckinPanel, `No check-in is saved for ${selectedMonth} in this account. Enter the measurements below to create an immutable monthly snapshot.`, "mb-0");
      return;
    }
    addLine(selectedCheckinPanel, `Saved snapshot for ${saved.month_start} through ${saved.month_end}. Historical snapshots are immutable.`, "fw-semibold");
    for (const category of categories) addLine(selectedCheckinPanel, measurementText(category, saved.answers?.[category]));
    if (saved.implementation_frequency) addLine(selectedCheckinPanel, `Implementation consistency: ${saved.implementation_frequency.replaceAll("_", " ")}.`);
    const statuses = Object.entries(saved.recommendation_statuses || {});
    if (statuses.length) addLine(selectedCheckinPanel, `Recommendation statuses saved: ${statuses.length}.`);
  };
  const loadRecommendations = async () => {
    if (!checkinForm) return;
    const response = await fetch("/api/v1/sustainability/recommendations", { credentials: "same-origin" });
    if (!response.ok) throw new Error("Recommendations are unavailable.");
    recommendations = (await response.json()).recommendations;
    recommendationsContainer.replaceChildren();
    if (!recommendations.length) { recommendationsContainer.textContent = "No saved recommendations yet."; return; }
    for (const recommendation of recommendations) {
      const wrapper = document.createElement("div"); wrapper.className = "row g-2 align-items-center mb-2";
      const label = document.createElement("label"); label.className = "col-md-7 form-label mb-0"; label.textContent = recommendation.title;
      const select = document.createElement("select"); select.className = "col-md-5 form-select form-control"; select.dataset.recommendationId = recommendation.id; select.setAttribute("aria-label", `Monthly status: ${recommendation.title}`);
      for (const [value, text] of [["not_started", "Not started"], ["in_progress", "In progress"], ["implemented", "Implemented"], ["discontinued", "Discontinued"]]) option(select, value, text);
      select.value = recommendation.status;
      wrapper.append(label, select); recommendationsContainer.append(wrapper);
    }
  };
  const renderCheckinHistory = async () => {
    if (!checkinForm) return;
    const [compareResponse, historyResponse] = await Promise.all([
      fetch("/api/v1/sustainability/checkins/comparison", { credentials: "same-origin" }),
      fetch("/api/v1/sustainability/checkins", { credentials: "same-origin" }),
    ]);
    if (!compareResponse.ok || !historyResponse.ok) throw new Error("Monthly history is unavailable.");
    const comparison = await compareResponse.json();
    const historyBody = await historyResponse.json();
    checkinRecords = Array.isArray(historyBody.checkins) ? historyBody.checkins : [];
    if (checkinMonth && !checkinMonth.value) {
      const now = new Date();
      checkinMonth.value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
    }
    renderSelectedCheckin();
    const compare = checkinForm.parentElement.querySelector("[data-checkin-comparison]");
    const charts = checkinForm.parentElement.querySelector("[data-checkin-charts]");
    const history = checkinForm.parentElement.querySelector("[data-checkin-history]");
    compare.replaceChildren(); history.replaceChildren();
    if (window.EcoTrackMonthlyCharts) window.EcoTrackMonthlyCharts.render(charts, comparison);
    else addLine(charts, "Monthly charts are unavailable in this browser session.");
    if (comparison.status === "not_enough_data") addLine(compare, "Save two consecutive monthly snapshots to compare measured activity.");
    else if (comparison.status !== "compared") addLine(compare, "The latest check-ins are not comparable because a month is missing.");
    else {
      addLine(compare, `Comparing ${comparison.previous_month} with ${comparison.current_month} · measured activity only.`);
      for (const [category, result] of Object.entries(comparison.comparisons)) {
        const label = category.charAt(0).toUpperCase() + category.slice(1);
        addLine(compare, result.status !== "compared"
          ? `${label}: ${result.status.replaceAll("_", " ")}`
          : category === "recommendation_implementation_rate"
          ? `${label}: ${result.current} marked implemented (previous ${result.previous}).`
          : `${label}: ${result.direction.replaceAll("_", " ")} · change ${result.change} ${result.unit}`);
      }
    }
    if (!checkinRecords.length) addLine(history, "No saved check-ins in this account yet.");
    else checkinRecords.forEach((item) => {
      const entry = document.createElement("article");
      entry.className = "border rounded p-3 mb-2";
      const heading = document.createElement("h3");
      heading.className = "h6";
      heading.textContent = monthLabel(String(item.month_start || "").slice(0, 7));
      entry.append(heading);
      for (const category of categories) addLine(entry, measurementText(category, item.answers?.[category]));
      const view = document.createElement("button");
      view.type = "button";
      view.className = "btn btn-quiet btn-sm";
      view.textContent = "View this saved month";
      view.setAttribute("aria-label", `View measurements for ${monthLabel(String(item.month_start || "").slice(0, 7))}`);
      view.addEventListener("click", () => {
        if (checkinMonth) {
          checkinMonth.value = String(item.month_start || "").slice(0, 7);
          renderSelectedCheckin();
        }
      });
      entry.append(view);
      history.append(entry);
    });
  };
  if (checkinForm) {
    checkinMonth?.addEventListener("change", renderSelectedCheckin);
    initializeAnswers(checkinForm).catch((error) => { recommendationsContainer.textContent = error.message; });
    loadRecommendations().catch((error) => { recommendationsContainer.textContent = error.message; });
    renderCheckinHistory().catch(() => {
      const compare = checkinForm.parentElement.querySelector("[data-checkin-comparison]");
      const charts = checkinForm.parentElement.querySelector("[data-checkin-charts]");
      const history = checkinForm.parentElement.querySelector("[data-checkin-history]");
      compare.replaceChildren(); history.replaceChildren();
      addLine(compare, "Monthly comparison is temporarily unavailable.");
      addLine(charts, "Saved monthly charts are temporarily unavailable. Please try again later.");
      addLine(history, "Monthly history is temporarily unavailable.");
    });
    checkinForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const success = checkinForm.querySelector("[data-checkin-success]");
      const errorBox = checkinForm.querySelector("[data-checkin-error]");
      success.hidden = true; errorBox.hidden = true;
      if (!checkinForm.reportValidity()) return;
      const form = new FormData(checkinForm);
      const month = form.get("month");
      if (!month) return;
      const payload = {
        month_start: `${month}-01`,
        answers: readAnswers(checkinForm),
        recommendation_statuses: Object.fromEntries([...checkinForm.querySelectorAll("[data-recommendation-id]")].map((select) => [select.dataset.recommendationId, select.value])),
        implementation_frequency: form.get("implementation_frequency"),
        obstacles: form.get("obstacles") || null,
        progress_notes: form.get("progress_notes") || null,
      };
      const button = checkinForm.querySelector('button[type="submit"]'); button.disabled = true;
      try {
        const response = await fetch("/api/v1/sustainability/checkins", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify(payload),
        });
        const body = await response.json();
        if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Please review the monthly measurements.");
        success.textContent = `Monthly snapshot saved for ${body.month_start}. Earlier snapshots are preserved.`; success.hidden = false;
        await renderCheckinHistory();
      } catch (error) { errorBox.textContent = error.message || "Check-in could not be saved."; errorBox.hidden = false; }
      finally { button.disabled = checkinRecords.some((item) => String(item.month_start || "").slice(0, 7) === month); }
    });
  }
});
