(() => {
  const humanize = (value) => String(value).replaceAll("_", " ");
  const numberText = (value) => value === null || value === undefined ? "Unavailable" : String(value);
  const formatEmissionUnit = (unit) => ({ kgCO2: "kg CO2", kgCO2e: "kg CO2e" }[unit] || unit || "");
  const roadActivity = "transportation.personal_road_vehicle_distance";
  const roadVehicles = new Set(["two_wheeler", "car"]);

  // Saved records are rendered from their immutable calculation snapshots; this
  // helper deliberately performs no calculation and preserves Decimal strings.
  const filterTransportationEntries = (entries) => entries.filter((entry) => {
    const payload = entry?.payload && typeof entry.payload === "object" ? entry.payload : {};
    const answer = payload.answer && typeof payload.answer === "object" ? payload.answer : payload;
    const attributes = answer.attributes && typeof answer.attributes === "object" ? answer.attributes : {};
    const code = answer.activity_code || payload.activity_code;
    const vehicleType = attributes.vehicle_type || payload.vehicle_type;
    return code === roadActivity && roadVehicles.has(vehicleType);
  });

  const savedCalculationLines = (entry, module) => {
    const payload = entry?.payload && typeof entry.payload === "object" ? entry.payload : {};
    const result = entry?.calculation_result && typeof entry.calculation_result === "object" ? entry.calculation_result : null;
    const activities = Array.isArray(result?.activities) ? result.activities.filter((item) => item && typeof item === "object") : [];
    const lines = [];
    const period = entry?.period_start === entry?.period_end ? entry?.period_start : `${entry?.period_start || "Date unavailable"} to ${entry?.period_end || "Date unavailable"}`;
    const status = entry?.calculation_status || "unavailable";
    lines.push(`Reporting period: ${period} · Calculation status: ${humanize(status)}`);

    if (result && ["estimated", "calculated"].includes(result.status) && result.emissions !== null && result.emissions !== undefined) {
      const proxy = module === "water" && activities.some((activity) => activity.water_energy_proxy_kwh !== undefined);
      const label = proxy ? "Estimated water emissions (historical proxy)" : `${status === "estimated" ? "Estimated" : "Calculated"} ${module} emissions`;
      lines.push(`${label}: ${numberText(result.emissions)} ${formatEmissionUnit(result.emissions_unit)}`.trim());
    } else {
      const reason = result?.reason || entry?.calculation_reason;
      lines.push(`Emissions: Unavailable${reason ? ` · ${humanize(reason)}` : ""}`);
    }

    for (const activity of activities) {
      if (activity.estimated_fuel_litres !== undefined) {
        lines.push(`Estimated fuel consumption: ${activity.estimated_fuel_litres} L · User-supplied mileage: ${activity.fuel_efficiency_km_per_litre ?? "Unavailable"} km/L. Fuel use is estimated, not measured.`);
      }
      if (activity.emissions_components) {
        const c = activity.emissions_components;
        lines.push(`Estimated petrol emissions: TTW ${numberText(c.ttw_kg_co2e)} + WTT ${numberText(c.wtt_kg_co2e)} = WTW ${numberText(c.wtw_kg_co2e)} kg CO2e.`);
      }
      if (activity.water_energy_proxy_kwh !== undefined) {
        lines.push(`Historical water proxy energy: ${activity.water_energy_proxy_kwh} kWh.`);
        lines.push(activity.factor?.assumption || "Historical Bengaluru 2016/17 water-system proxy; not a current supplier-specific factor or verified current performance.");
      }
      if (activity.measured_material_kg && typeof activity.measured_material_kg === "object") {
        const materials = Object.entries(activity.measured_material_kg).map(([material, value]) => `${humanize(material.replace(/_kg$/, ""))}: ${value} kg`).join(", ");
        lines.push(`User-entered material weights: ${materials || "none"}; unallocated measured mass: ${numberText(activity.unallocated_material_kg)} kg. ${activity.material_breakdown_note || "No factor is applied to other measured or unallocated material."}`);
      }
      if (activity.coverage_status === "partial" && activity.unquantified_quantity_kg !== undefined) {
        lines.push(`${numberText(activity.calculated_quantity_kg)} kg of measured material is quantified by this method; ${activity.unquantified_quantity_kg} kg remains unquantified and is not treated as zero emissions.`);
      }
      if (activity.assumption) lines.push(`Assumption and limitation: ${activity.assumption}`);

      const factor = activity.factor && typeof activity.factor === "object" ? activity.factor : {};
      if (factor.source_name || factor.water_source_name) lines.push(`Emission factor source: ${factor.source_name || factor.water_source_name}${factor.source_version ? ` · ${factor.source_version}` : ""}`);
      if (factor.value !== undefined) lines.push(`Emission factor: ${factor.value} ${factor.emissions_unit || ""} per ${factor.activity_unit || "unit"}`.trim());
      if (factor.factor_components?.wtw_kg_co2e_per_litre) {
        const c = factor.factor_components;
        lines.push(`Petrol factors: TTW ${c.ttw_kg_co2e_per_litre}, WTT ${c.wtt_kg_co2e_per_litre}, WTW ${c.wtw_kg_co2e_per_litre} kg CO2e/L.`);
      }
      if (factor.publication_date) lines.push(`Factor publication: ${factor.publication_date}${factor.application_period_policy ? ` · ${factor.application_period_policy}` : ""}`);
      if (factor.grid_factor?.source_name) lines.push(`Grid factor source: ${factor.grid_factor.source_name}${factor.grid_factor.source_version || factor.grid_factor.version ? ` · ${factor.grid_factor.source_version || factor.grid_factor.version}` : ""}`);
      if (factor.grid_factor?.value !== undefined) lines.push(`Grid factor: ${factor.grid_factor.value} kg CO2/kWh`);
      if (factor.methodology) lines.push(`Calculation method: ${factor.methodology}`);
    }

    const answer = payload.answer && typeof payload.answer === "object" ? payload.answer : {};
    const quantity = module === "transportation" ? answer.quantity : { value: payload.quantity, unit: payload.unit };
    if (quantity?.value !== undefined && quantity?.value !== null) lines.push(`Measured activity: ${quantity.value} ${quantity.unit || ""}`.trim());
    if (module === "waste") lines.push(`Waste category: ${humanize(payload.category || "unknown")} · Treatment: ${humanize(payload.treatment || "unknown")}`);
    return lines;
  };

  if (typeof window !== "undefined") {
    window.EcoTrackSavedActivityResults = { filterTransportationEntries, savedCalculationLines, formatEmissionUnit };
  }
})();

document.addEventListener("DOMContentLoaded", () => {
  const root = document.querySelector("[data-environmental-trackers]");
  if (!root) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const labels = {
    drinking: "Drinking", cooking: "Cooking", bathing: "Bathing", laundry: "Laundry",
    toilet: "Toilet", cleaning: "Cleaning", gardening: "Gardening", other: "Other",
    organic_wet: "Organic/wet", dry_recyclable: "Dry/recyclable", plastic: "Plastic",
    paper: "Paper", e_waste: "E-waste",
  };
  const display = (value) => String(value).replaceAll("_", " ");
  // Keep API Decimal strings intact; presentation must not round measured quantities.
  const number = (value) => value === null || value === undefined ? "Unavailable" : String(value);
  const putLine = (container, text) => {
    const line = document.createElement("div");
    line.textContent = text;
    container.append(line);
  };
  const errorText = async (response) => {
    let body = {};
    try { body = await response.json(); } catch { /* handled below */ }
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((item) => item.msg || "Invalid input").join(". ");
    return "The activity could not be saved. Please review the entry and try again.";
  };
  const idempotencyKey = async (module, payload) => {
    if (!crypto.subtle) throw new Error("Secure idempotency is unavailable in this browser context.");
    const bytes = new TextEncoder().encode(JSON.stringify({ module, payload }));
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return `activity-${Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
  };

  const renderSummary = async () => {
    const response = await fetch("/api/v1/environmental-activities/summary", { credentials: "same-origin" });
    if (!response.ok) throw new Error("Activity summaries are temporarily unavailable.");
    const body = await response.json();
    const calculationDetails = root.querySelector("[data-saved-calculations]");
    if (calculationDetails) {
      calculationDetails.replaceChildren();
      const module = root.dataset.environmentalPage;
      const entriesResponse = await fetch(`/api/v1/environmental-activities/entries?module=${encodeURIComponent(module)}`, { credentials: "same-origin" });
      if (!entriesResponse.ok) throw new Error("Saved calculation details are temporarily unavailable.");
      const entriesBody = await entriesResponse.json();
      const fetchedEntries = Array.isArray(entriesBody.entries) ? entriesBody.entries : [];
      const entries = module === "transportation"
        ? window.EcoTrackSavedActivityResults.filterTransportationEntries(fetchedEntries)
        : fetchedEntries;
      if (!entries.length) putLine(calculationDetails, "No saved calculation snapshots.");
      for (const entry of entries.slice(0, 10)) {
        const item = document.createElement("section");
        item.className = "saved-calculation";
        for (const line of window.EcoTrackSavedActivityResults.savedCalculationLines(entry, module)) putLine(item, line);
        calculationDetails.append(item);
      }
    }
    const transport = body.transportation;
    const transportSummary = root.querySelector("[data-transport-summary]");
    const transportBreakdown = root.querySelector("[data-transport-breakdown]");
    if (transportSummary && transportBreakdown) {
      transportBreakdown.replaceChildren();
      transportSummary.textContent = transport.entry_count
        ? `${transport.entry_count} saved entries` : "No recorded activity";
      for (const item of transport.by_activity) {
        putLine(transportBreakdown, `${display(item.activity_code.split(".").at(-1))}: ${number(item.quantity)} ${item.unit} · ${display(item.measurement_quality)}`);
      }
      for (const [month, rows] of Object.entries(transport.monthly)) {
        const parts = rows.map((row) => `${number(row.quantity)} ${row.unit} ${display(row.measurement_quality)}`).join(", ");
        putLine(transportBreakdown, `${month}: ${parts}`);
      }
      if (transport.unmeasured_entry_count > 0) {
        putLine(transportBreakdown, `${transport.unmeasured_entry_count} saved entr${transport.unmeasured_entry_count === 1 ? "y needs" : "ies need"} a valid measured quantity and unit before it can appear in totals.`);
      }
    }

    const water = body.water;
    const waterSummary = root.querySelector("[data-water-summary]");
    const waterBreakdown = root.querySelector("[data-water-breakdown]");
    if (waterSummary) waterSummary.textContent = water.aggregation_status === "conflict"
      ? water.aggregation_reason === "whole_use_and_category_overlap"
        ? "Whole-use ALL totals overlap category readings; this period is incomparable and no combined total is shown."
        : "Overlapping readings need reconciliation; no combined total is shown."
      : water.entry_count
      ? `${number(water.total_litres)} L recorded` : "No recorded activity";
    if (waterBreakdown) {
      waterBreakdown.replaceChildren();
      for (const [category, quantity] of Object.entries(water.by_category)) putLine(waterBreakdown, `${labels[category] || display(category)}: ${number(quantity)} L`);
      for (const [month, quantity] of Object.entries(water.daily_recorded_litres_by_month)) {
        putLine(waterBreakdown, `${month} · daily readings recorded (partial period): ${number(quantity)} L`);
      }
      for (const [month, quantity] of Object.entries(water.full_month_readings_litres_by_month)) {
        putLine(waterBreakdown, `${month} · full-month readings for recorded categories: ${number(quantity)} L`);
      }
      for (const [period, quantity] of Object.entries(water.whole_use_litres_by_period || {})) {
        putLine(waterBreakdown, `Whole-use total (ALL) · ${period}: ${number(quantity)} L`);
      }
    }

    const waste = body.waste;
    const wasteSummary = root.querySelector("[data-waste-summary]");
    const wasteBreakdown = root.querySelector("[data-waste-breakdown]");
    if (wasteSummary) wasteSummary.textContent = waste.entry_count
      ? `${number(waste.total_kg)} kg recorded · ${number(waste.recycled_kg)} kg recorded as recycled` : "No recorded activity";
    if (wasteBreakdown) {
      wasteBreakdown.replaceChildren();
      for (const [category, quantity] of Object.entries(waste.by_category)) putLine(wasteBreakdown, `${labels[category] || display(category)}: ${number(quantity)} kg`);
      for (const [month, quantity] of Object.entries(waste.monthly_kg)) putLine(wasteBreakdown, `${month}: ${number(quantity)} kg`);
    }
  };

  const transportForm = root.querySelector("[data-transport-form]");
  const codeSelect = root.querySelector("[data-transport-code]");
  const unitSelect = root.querySelector("[data-transport-unit]");
  const qualitySelect = root.querySelector("[data-transport-quality]");
  const transportQuantity = root.querySelector("[data-transport-quantity]");
  const transportDate = root.querySelector("[data-transport-date]");
  const transportControls = transportForm && window.EcoTrackTransportationForm
    ? window.EcoTrackTransportationForm.createController({
      root, activity: codeSelect, quantity: transportQuantity, unit: unitSelect,
      quality: qualitySelect, date: transportDate, mileage: root.querySelector("[data-transport-mileage]"),
    })
    : null;
  const transportCatalogStatus = root.querySelector("[data-transport-catalog-status]");
  const transportCatalogError = root.querySelector("[data-transport-catalog-error]");
  const transportCatalogRetry = root.querySelector("[data-transport-catalog-retry]");
  const loadCatalog = async () => {
    if (!transportForm) return;
    if (!window.EcoTrackTransportationForm?.loadCatalog) {
      transportCatalogStatus.textContent = "Transportation controls could not be loaded.";
      transportCatalogError.textContent = "Reload this page. If it continues, contact support.";
      transportCatalogError.hidden = false;
      transportCatalogRetry.textContent = "Reload transportation page";
      transportCatalogRetry.hidden = false;
      return;
    }
    await window.EcoTrackTransportationForm.loadCatalog({
      fetchCatalog: fetch,
      initialize: (catalog) => {
        if (!transportControls) throw new Error("Transportation form controls could not be initialized.");
        transportControls.initialize(catalog);
      },
      status: transportCatalogStatus,
      error: transportCatalogError,
      retry: transportCatalogRetry,
    });
  };
  transportCatalogRetry?.addEventListener("click", () => {
    if (!window.EcoTrackTransportationForm?.loadCatalog) {
      window.location.reload();
      return;
    }
    void loadCatalog();
  });

  const payloadFor = (module, form) => {
    const values = new FormData(form);
    const decimal = (value) => value;
    if (module === "transportation") {
      if (!transportControls) throw new Error("Transportation form controls are unavailable.");
      return transportControls.buildPayload();
    }
    if (module === "water") return {
      period_start: values.get("period_start"), period_end: values.get("period_end"),
      period_type: values.get("period_type"), category: values.get("category"),
      quantity: decimal(values.get("quantity")), unit: values.get("unit"), measurement_quality: values.get("measurement_quality"),
      water_system: values.get("water_system") || "unknown",
    };
    const materialWeights = Object.fromEntries([...form.querySelectorAll("[data-waste-material]")]
      .filter((control) => control.value !== "")
      .map((control) => [control.dataset.wasteMaterial, control.value]));
    return {
      activity_date: values.get("activity_date"), category: values.get("category"),
      quantity: decimal(values.get("quantity")), unit: "kg", treatment: values.get("treatment"),
      measurement_quality: values.get("measurement_quality"),
      ...(Object.keys(materialWeights).length ? { waste_material_breakdown: materialWeights } : {}),
    };
  };

  const preview = root.querySelector("[data-calculation-preview]");
  const previewState = preview?.querySelector("[data-calculation-preview-state]");
  const previewDetails = preview?.querySelector("[data-calculation-preview-details]");
  const previewForm = root.querySelector("[data-transport-form], [data-water-form], [data-waste-form]");
  const previewModule = root.dataset.environmentalPage;
  let previewTimer;
  let previewSequence = 0;
  let previewController;
  const previewLine = (text) => {
    const line = document.createElement("p");
    line.className = "mb-1";
    line.textContent = text;
    previewDetails.append(line);
  };
  const paintCalculationPreview = (body, module) => {
    previewDetails.replaceChildren();
    const calculation = body.calculation_result || {};
    const activities = Array.isArray(calculation.activities) ? calculation.activities : [];
    const activity = activities[0] || {};
    const reason = body.calculation_reason || calculation.reason || activity.reason;
    if (body.calculation_status === "estimated" || body.calculation_status === "calculated") {
      const label = module === "water" ? "Estimated water emissions (historical proxy)" :
        module === "transportation" ? "Estimated transportation emissions" : "Estimated waste emissions";
      previewState.textContent = `${label}: ${calculation.emissions ?? "Unavailable"} ${window.EcoTrackSavedActivityResults.formatEmissionUnit(calculation.emissions_unit)}.`.trim();
    } else {
      previewState.textContent = `Emissions unavailable${reason ? `: ${String(reason).replaceAll("_", " ")}` : " for these inputs"}.`;
    }
    if (activity.estimated_fuel_litres !== undefined) {
      previewLine(`Estimated fuel consumption: ${activity.estimated_fuel_litres} L, using supplied mileage ${activity.fuel_efficiency_km_per_litre} km/L. This is an estimate, not measured fuel use.`);
    }
    if (module === "water" && activity.input_quantity !== undefined) {
      previewLine(`Measured water: ${activity.input_quantity} ${activity.input_unit}; normalized for calculations as ${activity.normalized_quantity_litres} L.`);
    }
    if (activity.measured_material_kg) {
      const known = Object.entries(activity.measured_material_kg).map(([material, quantity]) => `${material.replace(/_kg$/, "")}: ${quantity} kg`).join(", ");
      previewLine(`User-entered material weights: ${known || "none"}; unallocated measured mass: ${activity.unallocated_material_kg} kg. No factor is applied to this breakdown.`);
    }
    if (activity.emissions_components) {
      const components = activity.emissions_components;
      previewLine(`TTW ${components.ttw_kg_co2e} + WTT ${components.wtt_kg_co2e} = WTW ${components.wtw_kg_co2e} kg CO2e.`);
    }
    if (activity.water_energy_proxy_kwh !== undefined) {
      previewLine(`Historical proxy energy: ${activity.water_energy_proxy_kwh} kWh.`);
      previewLine("This uses a historical Bengaluru 2016/17 water-system energy benchmark, not a current supplier-specific factor or verified current performance.");
    }
    const factor = activity.factor;
    if (factor?.source_name || factor?.water_source_name) {
      previewLine(`Source: ${factor.source_name || factor.water_source_name}${factor.source_version ? ` · ${factor.source_version}` : ""}${factor.value !== undefined ? ` · factor ${factor.value} ${factor.emissions_unit || ""}/${factor.activity_unit || "unit"}` : ""}`);
      if (factor.valid_from || factor.valid_to) previewLine(`Factor validity: ${factor.valid_from || "not specified"} to ${factor.valid_to || "not specified"}.`);
      if (factor.publication_date) previewLine(`Publication: ${factor.publication_date}. ${factor.application_period_policy || ""}`);
      if (factor.factor_components) {
        previewLine(`Factor components: TTW ${factor.factor_components.ttw_kg_co2e_per_litre}, WTT ${factor.factor_components.wtt_kg_co2e_per_litre}, WTW ${factor.factor_components.wtw_kg_co2e_per_litre} kg CO2e/L.`);
      }
      if (factor.grid_factor) {
        previewLine(`Grid factor: ${factor.grid_factor.source_name} · ${factor.grid_factor.value} kg CO2/kWh · valid ${factor.grid_factor.valid_from} to ${factor.grid_factor.valid_to}.`);
      }
      if (factor.methodology) previewLine(`Method: ${factor.methodology}`);
      if (factor.assumption) previewLine(`Assumption: ${factor.assumption}`);
    }
    if (activity.assumption) previewLine(activity.assumption);
  };
  const updateCategoryPreview = async () => {
    if (!previewState || !previewDetails || !previewForm) return;
    const sequence = ++previewSequence;
    previewController?.abort();
    previewController = null;
    previewDetails.replaceChildren();
    let payload;
    try {
      payload = payloadFor(previewModule, previewForm);
      if (!previewForm.checkValidity()) {
        previewState.textContent = "Complete the required fields with valid measured values to preview emissions.";
        return;
      }
    } catch (error) {
      previewState.textContent = error.message || "Complete the required activity fields to preview emissions.";
      return;
    }
    previewController = new AbortController();
    let timedOut = false;
    const timeoutId = setTimeout(() => { timedOut = true; previewController?.abort(); }, 15000);
    previewState.textContent = "Calculating preview…";
    try {
      const response = await fetch(`/api/v1/environmental-activities/preview/${previewModule}`, {
        method: "POST", credentials: "same-origin", signal: previewController.signal,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify(payload),
      });
      let body;
      try { body = await response.json(); } catch { throw new Error("The calculation preview returned an invalid response."); }
      if (!response.ok) {
        const details = Array.isArray(body.detail) ? body.detail.map((item) => item.msg || "Invalid input").join(". ") : body.detail;
        throw new Error(typeof details === "string" ? details : "Preview inputs were rejected. Check the measurement and reporting period.");
      }
      if (sequence !== previewSequence) return;
      paintCalculationPreview(body, previewModule);
    } catch (error) {
      if (sequence !== previewSequence) return;
      previewDetails.replaceChildren();
      previewState.textContent = timedOut ? "Calculation preview timed out. Change an input to retry."
        : error.name === "AbortError" ? "Calculation preview was canceled. Change an input to retry."
          : error.message || "Calculation preview failed. Change an input to retry.";
    } finally {
      clearTimeout(timeoutId);
    }
  };
  const scheduleCategoryPreview = () => {
    clearTimeout(previewTimer);
    ++previewSequence;
    previewController?.abort();
    previewState && (previewState.textContent = "Waiting for input…");
    previewTimer = setTimeout(updateCategoryPreview, 350);
  };
  previewForm?.addEventListener("input", scheduleCategoryPreview);
  previewForm?.addEventListener("change", scheduleCategoryPreview);

  const bindForm = (module, selector) => {
    const form = root.querySelector(selector);
    if (!form) return;
    let saving = false;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!form.reportValidity() || saving) return;
      const button = form.querySelector("button[type=submit]");
      const keyName = module === "transportation" ? "transport" : module;
      const success = form.querySelector(`[data-${keyName}-success]`);
      const error = form.querySelector(`[data-${keyName}-error]`);
      success.hidden = true;
      error.hidden = true;
      saving = true;
      button.disabled = true;
      try {
        const payload = payloadFor(module, form);
        const key = await idempotencyKey(module, payload);
        const response = await fetch(`/api/v1/environmental-activities/${module}`, {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken, "Idempotency-Key": key },
          body: JSON.stringify(payload),
        });
        if (!response.ok) throw new Error(await errorText(response));
        const saved = await response.json();
        const calculation = saved.calculation_result;
        success.textContent = saved.calculation_status === "estimated" && calculation?.emissions !== null && calculation?.emissions !== undefined
          ? `Activity saved. Estimated emissions: ${calculation.emissions} ${calculation.emissions_unit || ""}.`.trim()
          : `Activity saved. Emissions unavailable${saved.calculation_reason ? `: ${display(saved.calculation_reason)}` : "."}`;
        success.hidden = false;
        form.reset();
        if (module === "transportation") transportControls.update();
        await renderSummary();
        scheduleCategoryPreview();
      } catch (exception) {
        error.textContent = exception.message || "The activity could not be saved.";
        error.hidden = false;
      } finally {
        saving = false;
        button.disabled = false;
      }
    });
  };

  const waterType = root.querySelector('[data-water-form] select[name="period_type"]');
  const waterStart = root.querySelector('[data-water-form] input[name="period_start"]');
  const waterEnd = root.querySelector('[data-water-form] input[name="period_end"]');
  const updateWaterEnd = () => {
    if (!waterStart.value) return;
    if (waterType.value === "daily") {
      waterEnd.value = waterStart.value;
      return;
    }
    const [year, month] = waterStart.value.split("-").map(Number);
    waterStart.value = `${year}-${String(month).padStart(2, "0")}-01`;
    waterEnd.value = new Date(Date.UTC(year, month, 0)).toISOString().slice(0, 10);
  };
  waterType?.addEventListener("change", updateWaterEnd);
  waterStart?.addEventListener("change", updateWaterEnd);

  const waterFilterForm = root.querySelector("[data-water-filter-form]");
  waterFilterForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!waterFilterForm.reportValidity()) return;
    const result = root.querySelector("[data-water-filter-result]");
    result.textContent = "Loading the selected saved period…";
    try {
      if (!window.EcoTrackWaterSummaryFilter) throw new Error("Water period summaries are unavailable.");
      const response = await fetch("/api/v1/environmental-activities/entries?module=water", {
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error("Saved water readings are temporarily unavailable.");
      const body = await response.json();
      const summary = window.EcoTrackWaterSummaryFilter.filterEntries(body.entries, {
        category: root.querySelector("[data-water-filter-category]").value,
        periodStart: root.querySelector("[data-water-filter-start]").value,
        periodEnd: root.querySelector("[data-water-filter-end]").value,
      });
      if (summary.status === "incompatible_period") {
        result.textContent = "Saved readings overlap this selection but do not share its exact reporting period. They are not combined.";
      } else if (summary.status === "conflict") {
        result.textContent = "Whole-use ALL totals overlap category readings, or duplicate/conflicting readings exist. This selection is incomparable and no total is shown.";
      } else if (summary.status === "empty") {
        result.textContent = "No saved readings match this category and exact reporting period.";
      } else if (summary.status !== "available") {
        result.textContent = "The selected readings cannot be safely summarized.";
      } else {
        const category = root.querySelector("[data-water-filter-category]").value;
        const breakdown = category === "ALL"
          ? ` (${Object.entries(summary.by_category).map(([name, value]) => `${name === "ALL" ? "Whole-use total" : labels[name] || display(name)}: ${value} L`).join("; ")})`
          : "";
        result.textContent = `${summary.total_litres} L across ${summary.entry_count} saved reading${summary.entry_count === 1 ? "" : "s"}${breakdown}.`;
      }
    } catch (error) {
      result.textContent = error.message || "The selected water summary could not be loaded.";
    }
  });

  bindForm("transportation", "[data-transport-form]");
  bindForm("water", "[data-water-form]");
  bindForm("waste", "[data-waste-form]");
  if (transportForm) {
    void loadCatalog();
  }
  renderSummary().catch((error) => {
    root.querySelectorAll(".activity-summary").forEach((summary) => {
      summary.textContent = "Activity summary unavailable";
    });
    root.querySelectorAll(".activity-breakdown").forEach((breakdown) => breakdown.replaceChildren());
    root.dataset.summaryError = error.message;
  });
});
