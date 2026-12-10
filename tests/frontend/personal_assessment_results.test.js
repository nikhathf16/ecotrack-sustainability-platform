const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.textContent = "";
    this.className = "";
    this.dataset = {};
    this.attributes = {};
    this.tabIndex = 0;
    this.classList = {
      toggle: (name, enabled) => {
        const classes = new Set(this.className.split(/\s+/).filter(Boolean));
        if (enabled) classes.add(name); else classes.delete(name);
        this.className = [...classes].join(" ");
      },
    };
  }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = [...children]; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  focus() { this.focused = true; }
  querySelector(selector) { return this.nodes?.[selector] || null; }
}

const root = path.join(__dirname, "../..");
const source = fs.readFileSync(path.join(root, "app/static/js/sustainability-workflows.js"), "utf8");
const assessmentTemplate = fs.readFileSync(path.join(root, "app/templates/_assessment_answers.html"), "utf8");
const categories = ["electricity", "transportation", "water", "waste"];

function assessment(overrides = {}) {
  return {
    id: "saved-assessment-id",
    period_start: "2026-11-01",
    period_end: "2026-11-30",
    coverage_status: "unavailable",
    known_emissions_kg_co2: null,
    total_kg_co2: null,
    answers: {
      electricity: { status: "provided", quantity: "249.999", unit: "kWh" },
      transportation: { status: "provided", quantity: "78", unit: "vehicle_km", activity_code: "transportation.personal_road_vehicle_distance", fuel_type: "petrol", vehicle_type: "two_wheeler", fuel_efficiency_km_per_litre: "50" },
      water: { status: "provided", quantity: "154", unit: "L", water_system: "bengaluru_centralized_2016_17" },
      waste: { status: "provided", quantity: "54", unit: "kg", waste_category: "dry_recyclable", waste_treatment: "recycled" },
    },
    domain_results: {
      home_energy: { status: "unavailable", activities: [{ status: "unavailable", reason: "no_factor_valid_for_period", emissions_kg_co2: null }] },
      transport: { status: "estimated", metric: "co2e", emissions: "4.595292", emissions_unit: "kgCO2e",
        accounting_boundary: "road_fuel_well_to_wheel", period_start: "2026-11-01", period_end: "2026-11-30",
        activities: [{ status: "estimated", emissions: "4.595292", emissions_unit: "kgCO2e",
          estimated_fuel_litres: "1.560000", fuel_efficiency_km_per_litre: "50",
          factor: {
            value: "2.9457", activity_unit: "L", emissions_unit: "kgCO2e", source_name: "Smart Freight Centre India",
            version: "sfc-india-default-ghg-v1.0-may-2025", source_version: "V1.0-May-2025; GLEC Framework v3.1",
            source_url: "https://smart-freight-centre-media.s3.amazonaws.com/documents/India_Default_GHG_Emission_Values_SFC_INDIA_V1_3.pdf",
            geography: "India", reference_period: "Published May 2025; no formal validity interval",
            publication_date: "2025-05-01",
            application_period_policy: "EcoTrack policy: apply to periods starting on/after publication month; not source validity",
            factor_components: { ttw_kg_co2e_per_litre: "2.232", wtt_kg_co2e_per_litre: "0.7137", wtw_kg_co2e_per_litre: "2.9457", wtt_uplift_basis: "GLEC Framework v3.1 European TTW-to-WTW ratio" },
            methodology: "TTW + WTT = WTW; WTT uses the GLEC European uplift ratio",
          },
        }] },
      water: { status: "unavailable", reason: "no_factor_valid_for_period", emissions: null, activities: [{
        status: "unavailable", reason: "no_factor_valid_for_period", water_energy_proxy_kwh: "0.303380",
        factor: { water_energy_intensity_kwh_per_kl: "1.97", water_source_name: "Bengaluru 2016/17 study" },
      }] },
      waste: { status: "unavailable", reason: "no_supported_waste_category_treatment_method", emissions: null, activities: [{
        status: "unavailable", reason: "no_supported_waste_category_treatment_method", amount: "54", unit: "kg",
      }] },
    },
    calculation_summary: {
      combined_emissions_summary: {
        status: "partial", label: "Combined emissions subtotal (partial; category coverage is incomplete)",
        value: "50.985000", unit: "kgCO2e", period_start: "2026-11-01", period_end: "2026-11-30",
        included_categories: ["electricity", "water"],
        category_contributions: [
          { category: "electricity", value_kg_co2e: "49.500000", source_unit: "kgCO2", conversion: "CO2 GWP100 = 1; numeric value preserved" },
          { category: "water", value_kg_co2e: "1.485000", source_unit: "kgCO2", conversion: "CO2 GWP100 = 1; numeric value preserved" },
        ],
        excluded_categories: [{ category: "transportation", reason: "incompatible_metric_or_boundary" }],
        reason: null,
        basis: "Verified same-period CO2 subset converted with GWP100(CO2)=1; not a complete footprint.",
      },
      complete_four_category_total: {
        status: "unavailable", label: "Complete four-category emissions total", value: null, unit: "kgCO2e",
        required_categories: categories, included_categories: [],
        excluded_categories: [
          { category: "electricity", reason: "cross_category_accounting_boundary_not_proven" },
          { category: "water", reason: "no_factor_valid_for_period" },
          { category: "waste", reason: "no_supported_waste_category_treatment_method" },
        ],
        reason: "compatible_calculated_results_and_common_accounting_boundary_not_established",
      },
      partial_total: {
        status: "calculated", value: "50.985000", unit: "kgCO2",
        period_start: "2026-11-01", period_end: "2026-11-30",
        included_categories: ["electricity", "water"],
        excluded_categories: [{ category: "transportation", reason: "metric_kgCO2e_not_in_operational_CO2_subtotal" }, { category: "waste", reason: "no_supported_waste_category_treatment_method" }],
        basis: "Same-period operational CO2 subset; not the complete four-category footprint.",
      },
      complete_footprint_status: "incomplete",
    },
    recommendations: [],
    ...overrides,
  };
}

function renderedText(node) {
  return [node.textContent, ...(node.children || []).map(renderedText)].filter(Boolean).join("\n");
}

function descendants(node) {
  return [node, ...(node.children || []).flatMap(descendants)];
}

function mockPresentationSummary(snapshot) {
  const categories = ["electricity", "transportation", "water", "waste"];
  const sources = { electricity: "home_energy", transportation: "transport", water: "water", waste: "waste" };
  const contributions = [];
  const excluded = [];
  const milli = (text) => {
    const match = String(text ?? "").match(/^(\d+)(?:\.(\d+))?$/);
    if (!match) return null;
    const decimals = (match[2] || "").padEnd(6, "0").slice(0, 6);
    return BigInt(match[1]) * 1000000n + BigInt(decimals || "0");
  };
  let sum = 0n;
  for (const category of categories) {
    const key = sources[category];
    const domain = snapshot.domain_results?.[key];
    const activity = key === "home_energy"
      ? domain?.activities?.find((item) => item.activity_key === "grid_electricity_kwh") || domain?.activities?.find((item) => item.status === "calculated")
      : domain?.activities?.[0];
    const value = key === "home_energy" ? activity?.emissions_kg_co2 : domain?.emissions;
    const unit = key === "home_energy" ? "kgCO2" : domain?.emissions_unit;
    const factor = activity?.factor;
    const boundary = key === "home_energy"
      ? factor?.source_name?.startsWith("Central Electricity Authority") ? "grid_generation_operational_co2" : null
      : domain?.accounting_boundary || activity?.accounting_boundary || factor?.accounting_boundary;
    const factorItems = [factor, ...(factor?.grid_factor ? [factor.grid_factor] : [])].filter(Boolean);
    const factorSources = factorItems.flatMap((item) => [item.source_name || item.water_source_name].filter(Boolean));
    const start = key === "home_energy" ? snapshot.period_start : domain?.period_start;
    const end = key === "home_energy" ? snapshot.period_end : domain?.period_end;
    if (!value || !["calculated", "estimated"].includes(key === "home_energy" ? activity?.status : domain?.status)) {
      excluded.push({ category, reason: domain?.reason || activity?.reason || "calculation_unavailable" });
    } else if (start !== snapshot.period_start || end !== snapshot.period_end) {
      excluded.push({ category, reason: "reporting_period_not_explicitly_compatible_with_assessment" });
    } else if (!["kgCO2", "kgCO2e"].includes(unit) || !boundary || !factorSources.length) {
      excluded.push({ category, reason: "factor_source_or_accounting_boundary_not_saved" });
    } else {
      const valueInteger = milli(value);
      if (valueInteger === null) excluded.push({ category, reason: "calculated_value_missing_or_invalid" });
      else {
        sum += valueInteger;
        contributions.push({ category, value_kg_co2e: `${sum === 0n ? "0" : String(value).includes(".") ? String(value) : `${value}.000000`}`, source_unit: unit, status: key === "home_energy" ? "calculated" : domain.status, coverage_status: domain?.coverage_status || "complete", accounting_boundary: boundary, factor_provenance: factorItems.map((item) => ({ source_name: item.source_name || item.water_source_name, version: item.version || item.source_version || item.water_source_version })) });
      }
    }
  }
  const integerText = (amount) => `${amount / 1000000n}.${String(amount % 1000000n).padStart(6, "0")}`;
  return {
    status: contributions.length ? (excluded.length ? "partial" : "calculated") : "unavailable",
    value: contributions.length ? integerText(sum) : null,
    unit: contributions.length ? "kgCO2e" : null,
    period_start: snapshot.period_start,
    period_end: snapshot.period_end,
    included_categories: contributions.map((item) => item.category),
    category_contributions: contributions,
    excluded_categories: excluded,
    is_complete_personal_footprint: false,
  };
}

function makeHarness({ latestAssessment = null, submitBody = assessment(), postResponses = [] } = {}) {
  const fields = {
    period_start: "2026-11-01", period_end: "2026-11-30", household_size: "",
    living_arrangement: "unknown", uses_led_lighting: "unknown",
    public_transport_available: "unknown", known_water_leak: "unknown", separates_waste: "unknown",
  };
  const sectionByCategory = Object.fromEntries(categories.map((category) => [category, {
    querySelector: (selector) => {
      if (selector === "[data-answer-status]") return { value: category === "transportation" ? "provided" : "unknown" };
      if (category === "transportation") return ({
        "[data-answer-quantity]": { value: "78" },
        "[data-transport-unit], [data-answer-unit]": { value: "vehicle_km" },
        "[data-transport-activity-code]": { value: "transportation.personal_road_vehicle_distance" },
        "[data-transport-road-vehicle-type]": { value: "two_wheeler" },
        "[data-transport-distance-fuel-type]": { value: "petrol" },
        "[data-transport-fuel-efficiency]": { value: "50" },
        "[data-transport-fuel-type]": { value: "" },
        "[data-transport-ev-inclusion]": { value: "" },
      })[selector] || null;
      return null;
    },
  }]));
  const form = new Element();
  form.querySelectorAll = () => [];
  form.reportValidity = () => true;
  form.querySelector = (selector) => {
    if (selector === "[data-transport-activity-code]") return null;
    if (selector.startsWith('[data-answer-category=')) {
      return sectionByCategory[selector.match(/data-answer-category="([^"]+)"/)[1]];
    }
    if (selector === "[data-assessment-success]") return success;
    if (selector === "[data-assessment-error]") return error;
    if (selector === 'button[type="submit"]') return submitButton;
    return null;
  };
  const success = new Element();
  const error = new Element();
  const submitButton = new Element();
  const results = new Element(); results.hidden = true;
  const emptyResults = new Element();
  const tabs = ["profile", "measurements", "results"].map((name) => {
    const tab = new Element(); tab.dataset.assessmentTab = name; tab.className = "workflow-step";
    tab.setAttribute("aria-selected", String(name === "profile")); return tab;
  });
  const panels = ["profile", "measurements", "results"].map((name, index) => {
    const panel = new Element(); panel.dataset.assessmentPanel = name; panel.hidden = index !== 0; return panel;
  });
  const content = new Element();
  const loadMessage = new Element();
  const retry = new Element();
  const loadState = new Element(); loadState.nodes = {
    "[data-assessment-load-message]": loadMessage,
    "[data-assessment-load-retry]": retry,
  };
  let ready;
  const document = {
    addEventListener: (_name, callback) => { ready = callback; },
    createElement: () => new Element(),
    querySelector: (selector) => ({
      'meta[name="csrf-token"]': { content: "csrf" },
      "[data-personal-assessment-form]": form,
      "[data-assessment-results]": results,
      "[data-assessment-empty]": emptyResults,
      "[data-personal-results]": content,
      "[data-assessment-load-state]": loadState,
    })[selector] || null,
    querySelectorAll: (selector) => selector === "[data-assessment-tab]" ? tabs
      : selector === "[data-assessment-panel]" ? panels : [],
  };
  const calls = [];
  const random = { value: 1 };
  vm.runInNewContext(source, {
    document,
    FormData: class { get(key) { return fields[key] ?? null; } },
    AbortController,
    setTimeout,
    clearTimeout,
    crypto: { getRandomValues: (array) => { array.fill(random.value++); return array; } },
    fetch: async (url, options = {}) => {
      calls.push({ url, options });
      if (url === "/api/v1/sustainability/assessments/latest") {
        if (latestAssessment && !latestAssessment.calculation_summary?.total_quantified_emissions_estimate) {
          latestAssessment.calculation_summary = latestAssessment.calculation_summary || {};
          latestAssessment.calculation_summary.total_quantified_emissions_estimate = mockPresentationSummary(latestAssessment);
        }
        return { ok: true, json: async () => ({ assessment: latestAssessment }) };
      }
      const response = postResponses.shift();
      if (response === "network_failure") throw new Error("Network unavailable");
      const body = typeof response === "function" ? response() : (response || submitBody);
      return { ok: true, json: async () => body };
    },
  }, { filename: "sustainability-workflows.js" });
  return { initialize: () => ready(), form, fields, results, emptyResults, tabs, panels, content, loadMessage, loadState, error, success, calls };
}

test("latest saved assessment renders on load and intentional identical submissions use fresh keys while network retry reuses its key", async () => {
  const template = fs.readFileSync(path.join(root, "app/templates/personal_assessment.html"), "utf8");
  const answerTemplate = fs.readFileSync(path.join(root, "app/templates/_assessment_answers.html"), "utf8");
  assert.match(template, /data-assessment-load-state/);
  assert.match(template, /role="tablist"[\s\S]*data-assessment-tab="profile"[\s\S]*data-assessment-tab="measurements"[\s\S]*data-assessment-tab="results"/);
  assert.match(template, /data-assessment-panel="results"/);
  assert.match(template, /href="\/recommendations">View recommendations<\/a>/);
  assert.match(answerTemplate, /data-transport-distance-fields/);
  assert.match(answerTemplate, /data-transport-road-vehicle-type/);
  assert.match(answerTemplate, /data-transport-distance-fuel-type/);
  assert.match(answerTemplate, /data-transport-fuel-efficiency/);
  assert.match(answerTemplate, /data-transport-mileage-label/);
  assert.match(source, /\["two_wheeler", "car"\]\.includes\(roadVehicle\.value\)/);
  assert.match(source, /Your car's mileage \(km per litre\)/);
  assert.match(source, /mileageInput\.required = estimateMileage/);
  assert.match(source, /roadVehicle\.value === "car" \? "100"/);

  const saved = assessment();
  const page = makeHarness({ latestAssessment: saved, postResponses: ["network_failure", saved, saved] });
  await page.initialize();
  assert.equal(page.results.hidden, false);
  assert.equal(page.tabs[2].getAttribute("aria-selected"), "false", "saved results do not hide assessment navigation or force a different tab");
  page.tabs[2].listeners.click();
  assert.equal(page.panels[2].hidden, false, "Results tab reveals the existing saved snapshot");
  assert.equal(page.tabs[2].getAttribute("aria-selected"), "true");
  assert.equal(page.panels[1].hidden, true);
  assert.match(renderedText(page.content), /Total quantified emissions estimate \(available category results\)\n4\.595292 kg CO2e/);
  assert.match(page.loadMessage.textContent, /latest saved assessment snapshot/);
  let rendered = renderedText(page.content);
  assert.match(rendered, /November 2026/);
  assert.match(rendered, /Estimated emissions overview/);
  assert.match(rendered, /Total quantified emissions estimate \(available category results\)\n4\.595292 kg CO2e/);
  assert.match(rendered, /not a complete personal carbon footprint/);
  assert.match(rendered, /Calculation methodology and limitations/);
  for (const label of ["Electricity", "Transportation", "Water", "Waste"]) assert.match(rendered, new RegExp(label));
  assert.equal(descendants(page.content).filter((element) => element.className === "col-12 col-md-6").length, 4);
  assert.match(rendered, /Not quantified/);
  assert.match(rendered, /Strict four-category conditions not met:.*Electricity.*Water.*Waste/);
  assert.match(rendered, /Transportation uses a petrol well-to-wheel kg CO2e factor, while this subtotal includes only comparable grid-operational kg CO2 results/);
  assert.match(rendered, /This estimate uses a historical Bengaluru 2016\/17 water-system energy benchmark\. It is not a current supplier-specific water emissions factor or verified current water-system performance\. Actual emissions may differ\./);
  assert.match(rendered, /Water emissions: Unavailable/);
  assert.match(rendered, /No verified emissions method is configured for this waste category and treatment/);
  assert.doesNotMatch(rendered, /no_supported_waste_category_treatment_method/);
  assert.match(rendered, /Estimated fuel: 1\.560000 L = 78 vehicle_km \/ 50 km\/L/);
  assert.match(rendered, /2\.232/);
  assert.match(rendered, /0\.7137/);
  assert.match(rendered, /GLEC Framework v3\.1 European TTW-to-WTW ratio/);
  assert.match(rendered, /No source-defined validity interval/);
  assert.match(rendered, /Separate compatible partial subtotal \(kg CO2e; not all four categories\): 50\.985000/);
  assert.match(rendered, /Electricity: 49\.500000 kg CO2e/);
  assert.match(rendered, /Water: 1\.485000 kg CO2e/);
  assert.match(rendered, /Supporting calculation — operational CO2 only \(not CO2e\)/);
  assert.match(rendered, /The values may be numerically equal because every included contribution is CO2 and GWP100\(CO2\) = 1/);
  assert.doesNotMatch(rendered, /101\.970000/);
  assert.ok(rendered.indexOf("Total quantified emissions estimate (available category results)") < rendered.indexOf("Separate compatible partial subtotal"));
  assert.doesNotMatch(rendered, /Unavailable[^\n]*0(?:\.0+)? kg CO2/);

  await page.form.listeners.submit({ preventDefault() {} });
  assert.match(page.error.textContent, /Network unavailable/);
  const postCalls = () => page.calls.filter((item) => item.url === "/api/v1/sustainability/assessments");
  const firstKey = postCalls()[0].options.headers["Idempotency-Key"];
  await page.form.listeners.submit({ preventDefault() {} });
  assert.equal(postCalls()[1].options.headers["Idempotency-Key"], firstKey, "retry reuses the same logical attempt key");
  await page.form.listeners.submit({ preventDefault() {} });
  assert.notEqual(postCalls()[2].options.headers["Idempotency-Key"], firstKey, "new intentional identical submission gets a new key");
  assert.equal(page.results.hidden, false);
});

test("no previous assessment shows a graceful empty state without disabling the form", async () => {
  const page = makeHarness({ latestAssessment: null });
  await page.initialize();
  assert.equal(page.results.hidden, true);
  assert.equal(page.emptyResults.hidden, false);
  page.tabs[2].listeners.click();
  assert.equal(page.panels[2].hidden, false, "Results tab remains available when no snapshot exists");
  assert.equal(page.emptyResults.hidden, false);
  assert.equal(page.panels[1].hidden, true);
  assert.match(page.loadMessage.textContent, /No previous assessment found/);
  assert.equal(typeof page.form.listeners.submit, "function");
});

test("legacy snapshots missing proxy, fuel, reason and combined fields render without recalculation", async () => {
  const legacy = assessment({
    calculation_summary: undefined,
    domain_results: {
      home_energy: { status: "unavailable", activities: [] },
      transport: { status: "unavailable", activities: [{ status: "unavailable", reason: "no_fuel_factor_valid_for_selected_period" }] },
      water: { status: "unavailable", activities: [{ status: "unavailable", reason: "no_factor_valid_for_period" }] },
      waste: { status: "unavailable", activities: [{ status: "unavailable", reason: "no_supported_waste_category_treatment_method" }] },
    },
  });
  const page = makeHarness({ latestAssessment: legacy });
  await page.initialize();
  const rendered = renderedText(page.content);
  assert.equal(page.results.hidden, false);
  assert.match(rendered, /Total quantified emissions estimate \(available category results\)\nNot quantified/);
  assert.match(rendered, /The strict compatibility subtotal is absent from this historical snapshot/);
  assert.match(rendered, /Transportation emissions: Unavailable/);
  assert.match(rendered, /Water emissions: Unavailable/);
  assert.match(rendered, /Waste emissions: Unavailable/);
  assert.doesNotMatch(rendered, /undefined kg|Unavailable[^\n]*0(?:\.0+)? kg/);
});

test("calculated water proxy is labelled estimated with its historical warning and provenance details", async () => {
  const saved = assessment({
    domain_results: {
      ...assessment().domain_results,
      water: {
        status: "estimated", metric: "co2", emissions: "0.205000", emissions_unit: "kgCO2",
        period_start: "2026-11-01", period_end: "2026-11-30",
        activities: [{
          status: "estimated", water_energy_proxy_kwh: "0.303380", emissions: "0.205000", emissions_unit: "kgCO2",
          factor: {
            water_energy_intensity_kwh_per_kl: "1.97",
            water_source_name: "Bengaluru 2016/17 centralized water-system study",
            water_source_version: "2016-17-case-study",
            water_reference_period: "2016/17; historical proxy, not current utility performance",
            methodology: "Measured litres / 1000 x 1.97 kWh/kL x date-valid CEA grid factor",
            assumption: "Not supplier-specific; excludes non-electric fuel",
            grid_factor: {
              value: "0.675098683", activity_unit: "kWh", emissions_unit: "kgCO2",
              source_name: "Central Electricity Authority, CO2 Baseline Database",
              source_version: "22.0", version: "cea-v22.0", geography: "India unified grid",
              valid_from: "2026-04-01", valid_to: "2027-03-31",
              methodology: "CEA grid factor",
            },
          },
        }],
      },
    },
  });
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);
  assert.match(rendered, /Estimated water emissions \(historical proxy\): 0\.205000 kg CO2/);
  assert.match(rendered, /This estimate uses a historical Bengaluru 2016\/17 water-system energy benchmark/);
  assert.match(rendered, /Central Electricity Authority, CO2 Baseline Database/);
  assert.match(rendered, /Measured litres \/ 1000 x 1\.97 kWh\/kL x date-valid CEA grid factor/);
  assert.match(rendered, /Not supplier-specific; excludes non-electric fuel/);
  assert.doesNotMatch(rendered, /Verified water emissions/);
});

test("partial compost estimate identifies the organic mass used and leaves remaining waste unquantified", async () => {
  const saved = assessment();
  saved.answers.waste = {
    status: "provided", quantity: "10", unit: "kg", waste_category: "organic_wet", waste_treatment: "composted",
    waste_material_breakdown: { organic_wet_kg: "4", paper_kg: "2", other_unclassified_kg: "1" },
  };
  saved.domain_results.waste = {
    status: "estimated", metric: "co2e", emissions: "0.661120", emissions_unit: "kgCO2e",
    coverage_status: "partial", accounting_boundary: "waste_composting_direct_process_ghg",
    period_start: saved.period_start, period_end: saved.period_end,
    activities: [{
      status: "estimated", emissions: "0.661120", emissions_unit: "kgCO2e",
      measured_material_kg: { organic_wet_kg: "4", paper_kg: "2", other_unclassified_kg: "1" },
      unallocated_material_kg: "3", calculated_quantity_kg: "4", unquantified_quantity_kg: "6",
      coverage_status: "partial", factor: { source_name: "IPCC default compost method", assumption: "Generic IPCC default." },
    }],
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /The composting estimate applies only to 4 kg of measured organic\/wet waste/);
  assert.match(rendered, /6 kg is outside this calculation and is not treated as zero emissions/);
});

test("a complete four-category total replaces the partial subtotal and remains separate from supporting CO2", async () => {
  const saved = assessment();
  saved.calculation_summary.complete_four_category_total = {
    status: "calculated", value: "58.000000", unit: "kgCO2e",
    period_start: "2026-11-01", period_end: "2026-11-30",
    category_contributions: categories.map((category, index) => ({
      category, value_kg_co2e: `${index + 1}.000000`, source_unit: index === 1 || index === 3 ? "kgCO2e" : "kgCO2",
    })),
  };
  saved.calculation_summary.total_quantified_emissions_estimate = {
    status: "calculated", value: "58.000000", unit: "kgCO2e",
    period_start: "2026-11-01", period_end: "2026-11-30",
    included_categories: categories,
    category_contributions: categories.map((category, index) => ({
      category, value_kg_co2e: `${index + 1}.000000`, source_unit: index === 1 || index === 3 ? "kgCO2e" : "kgCO2",
      accounting_boundary: `${category}_boundary`, factor_provenance: [{ source_name: `${category} test factor`, version: "test-only" }],
    })),
    excluded_categories: [], is_complete_personal_footprint: false,
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);
  assert.match(rendered, /Strict compatible four-category result: 58\.000000 kg CO2e/);
  assert.match(rendered, /Total quantified emissions estimate \(available category results\)\n58\.000000 kg CO2e/);
  assert.doesNotMatch(rendered, /Partial compatible emissions subtotal/);
  assert.match(rendered, /Supporting calculation — operational CO2 only \(not CO2e\)/);
  assert.doesNotMatch(rendered, /58\.000000[^\n]*50\.985000|108\.985000/);
});

test("renders the four-category gate and compatible partial subtotal without a mixed-unit aggregate", async () => {
  const saved = assessment({ period_start: "2025-09-01", period_end: "2025-09-30" });
  saved.domain_results.home_energy = {
    status: "calculated", activities: [{ status: "calculated", emissions_kg_co2: "172.150164", factor: { source_name: "CEA" } }],
  };
  saved.domain_results.transport = { status: "estimated", emissions: "3.780315", emissions_unit: "kgCO2e", period_start: "2025-09-01", period_end: "2025-09-30", activities: [{ status: "estimated" }] };
  saved.domain_results.water = { status: "estimated", emissions: "2.050774", emissions_unit: "kgCO2", accounting_boundary: "water_system_operational_electricity_historical_proxy", period_start: "2025-09-01", period_end: "2025-09-30", activities: [{ status: "estimated", water_energy_proxy_kwh: "3.04" }] };
  saved.domain_results.waste = { status: "unavailable", reason: "no_supported_waste_category_treatment_method", activities: [{ status: "unavailable" }] };
  saved.calculation_summary.indicative_known_emissions_aggregate = {
    status: "partial", value: "177.981253", unit: "mixed_kg_CO2_and_kg_CO2e",
    period_start: "2025-09-01", period_end: "2025-09-30",
    included_categories: ["electricity", "transportation", "water"],
    category_contributions: [
      { category: "electricity", value: "172.150164", unit: "kgCO2", status: "calculated" },
      { category: "transportation", value: "3.780315", unit: "kgCO2e", status: "estimated" },
      { category: "water", value: "2.050774", unit: "kgCO2", status: "estimated", disclosure: "Historical Bengaluru 2016/17 water-energy proxy; estimate, not current supplier-specific emissions." },
    ],
    excluded_categories: [{ category: "waste", reason: "no_supported_waste_category_treatment_method" }],
    basis: "Mixed CO2 and CO2e values are not standardized kgCO2e. This indicative aggregate is not a complete footprint.",
  };
  saved.calculation_summary.combined_emissions_summary = {
    status: "partial", value: "174.200938", unit: "kgCO2e", period_start: "2025-09-01", period_end: "2025-09-30",
    included_categories: ["electricity", "water"], category_contributions: [
      { category: "electricity", value_kg_co2e: "172.150164", source_unit: "kgCO2" },
      { category: "water", value_kg_co2e: "2.050774", source_unit: "kgCO2" },
    ], excluded_categories: [{ category: "transportation", reason: "boundary_incompatible" }, { category: "waste", reason: "unsupported" }],
    basis: "Same-period compatible partial subtotal.",
  };
  saved.calculation_summary.complete_four_category_total.period_start = "2025-09-01";
  saved.calculation_summary.complete_four_category_total.period_end = "2025-09-30";
  saved.calculation_summary.partial_total = {
    ...saved.calculation_summary.partial_total, value: "174.200938", unit: "kgCO2",
    period_start: "2025-09-01", period_end: "2025-09-30", included_categories: ["electricity", "water"],
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.match(rendered, /Separate compatible partial subtotal \(kg CO2e; not all four categories\): 174\.200938/);
  assert.match(rendered, /Water: 2\.050774 kg CO2e \(CO2 converted using GWP100 = 1\)/);
  assert.match(rendered, /Excluded from compatible subtotal: Transportation \(The category's factor boundary is not compatible with this subtotal\); Waste \(No supported calculation method is available for this category and treatment\)/);
  assert.match(rendered, /includes the estimated historical Bengaluru water-system proxy/);
  assert.match(rendered, /Operational CO2 subtotal: 174\.200938 kg CO2/);
  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.doesNotMatch(rendered, /177\.981253/);
  assert.doesNotMatch(rendered, /Indicative known-emissions aggregate/);
});

test("shows the assumed dry-waste split as an illustrative allocation without inventing emissions", async () => {
  const saved = assessment({ period_start: "2025-09-01", period_end: "2025-09-30" });
  saved.answers.waste.waste_treatment = "disposed";
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  const allocation = rendered.match(/Illustrative treatment allocation only \(assumed, not measured\): ([\s\S]*?)\. No waste emissions are calculated/)?.[1];
  assert.ok(allocation, "the scenario is explicitly identified as an assumption");
  assert.match(allocation, /50% recycling = 27 kg/);
  assert.match(allocation, /40% landfill = 21\.6 kg/);
  assert.match(allocation, /10% incineration = 5\.4 kg/);
  const shares = [...allocation.matchAll(/(\d+)%/g)].map((match) => Number(match[1]));
  assert.equal(shares.reduce((sum, share) => sum + share, 0), 100);
  assert.match(rendered, /No waste emissions are calculated from this allocation/);
  assert.match(rendered, /Waste emissions therefore remain unavailable for this scenario/);
  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.doesNotMatch(rendered, /waste emissions: 0(?:\.0+)? kg CO2e/i);
});

test("does not apply the historical illustrative treatment split to a new assessment", async () => {
  const saved = assessment();
  saved.answers.waste.waste_treatment = "disposed";
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.doesNotMatch(rendered, /Illustrative treatment allocation only/);
  assert.match(rendered, /Waste emissions: Unavailable/);
});

test("renders measured material treatment rows and discloses unsupported treatment methods", async () => {
  const saved = assessment();
  saved.answers.waste = {
    status: "provided", quantity: "10", unit: "kg",
    waste_material_treatments: [
      { material: "organic_wet", quantity_kg: "4", treatment: "composting" },
      { material: "paper_cardboard", quantity_kg: "2", treatment: "recycling" },
      { material: "plastic", quantity_kg: "1", treatment: "landfill" },
      { material: "other_unknown", quantity_kg: "1", treatment: "unknown" },
    ],
  };
  saved.domain_results.waste = {
    status: "estimated", metric: "co2e", emissions: "0.661120", emissions_unit: "kgCO2e",
    coverage_status: "partial", accounting_boundary: "waste_composting_direct_process_ghg",
    period_start: saved.period_start, period_end: saved.period_end,
    activities: [{
      status: "estimated", calculated_quantity_kg: "4", unquantified_quantity_kg: "6", unallocated_material_kg: "2",
      factor: { source_name: "IPCC composting method" },
      material_treatment_results: [
        { material: "organic_wet", quantity_kg: "4", treatment: "composting", status: "estimated" },
        { material: "paper_cardboard", quantity_kg: "2", treatment: "recycling", status: "unavailable", reason: "no_documented_household_recycling_process_factor_or_boundary" },
        { material: "plastic", quantity_kg: "1", treatment: "landfill", status: "unavailable", reason: "landfill_method_requires_site_and_historical_waste_stream_data" },
        { material: "other_unknown", quantity_kg: "1", treatment: "unknown", status: "unavailable", reason: "waste_treatment_not_recorded" },
      ],
    }],
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /Measured waste entry — Organic\/wet: 4 kg; treatment: composting/);
  assert.match(rendered, /Measured waste entry — Paper\/cardboard: 2 kg; treatment: recycling/);
  assert.match(rendered, /Measured waste entry — Paper\/cardboard: 2 kg; treatment: recycling/);
  assert.match(rendered, /Paper\/cardboard emissions: unavailable —/);
  assert.match(rendered, /Measured waste entry — Plastic: 1 kg; treatment: landfill/);
  assert.match(rendered, /Plastic emissions: unavailable —/);
  assert.match(rendered, /Measured waste entry — Other\/unknown: 1 kg; treatment: unknown\/not recorded/);
  assert.match(rendered, /Other\/unknown emissions: unavailable — The treatment method was not recorded/);
  assert.match(rendered, /Unallocated measured waste: 2 kg; no material or treatment is inferred, and no factor is applied/);
  assert.match(rendered, /no material or treatment is inferred, and no factor is applied/);
  assert.doesNotMatch(rendered, /waste emissions: 0(?:\.0+)? kg CO2e/i);
});

test("legacy June 2025 waste snapshot reports missing material detail without inferring a split", async () => {
  const saved = assessment({ period_start: "2025-06-01", period_end: "2025-06-30" });
  saved.answers.electricity = { status: "provided", quantity: "149.196809", unit: "kWh" };
  saved.answers.transportation = { status: "provided", quantity: "78", unit: "vehicle_km", fuel_type: "petrol", vehicle_type: "two_wheeler", fuel_efficiency_km_per_litre: "50" };
  saved.answers.water = { status: "provided", quantity: "154", unit: "L", water_system: "bengaluru_centralized_2016_17" };
  saved.answers.waste = { status: "provided", quantity: "52", unit: "kg", waste_category: "dry_recyclable", waste_treatment: "recycled" };
  saved.domain_results.home_energy = { status: "calculated", activities: [{ status: "calculated", emissions_kg_co2: "149.196809", factor: { source_name: "Central Electricity Authority" } }] };
  saved.domain_results.transport = { status: "estimated", metric: "co2e", emissions: "3.942706", emissions_unit: "kgCO2e", accounting_boundary: "road_fuel_well_to_wheel", period_start: "2025-06-01", period_end: "2025-06-30", activities: [{ status: "estimated", estimated_fuel_litres: "1.338000", factor: { source_name: "Smart Freight Centre India" } }] };
  saved.domain_results.water = { status: "estimated", metric: "co2", emissions: "2.807513", emissions_unit: "kgCO2", accounting_boundary: "water_system_operational_electricity_historical_proxy", period_start: "2025-06-01", period_end: "2025-06-30", activities: [{ status: "estimated", water_energy_proxy_kwh: "4.100000", factor: { water_source_name: "Bengaluru 2016/17 study" } }] };
  saved.domain_results.waste = {
    status: "unavailable", reason: "no_supported_waste_category_treatment_method", emissions: null,
    activities: [{ status: "unavailable", reason: "no_supported_waste_category_treatment_method", amount: "52", unit: "kg" }],
  };
  saved.calculation_summary.combined_emissions_summary = {
    status: "partial", value: "152.004322", unit: "kgCO2e", period_start: "2025-06-01", period_end: "2025-06-30",
    included_categories: ["electricity", "water"], category_contributions: [
      { category: "electricity", value_kg_co2e: "149.196809", source_unit: "kgCO2" },
      { category: "water", value_kg_co2e: "2.807513", source_unit: "kgCO2" },
    ], excluded_categories: [{ category: "transportation", reason: "metric_kgCO2e_not_in_operational_CO2_subtotal" }, { category: "waste", reason: "no_supported_waste_category_treatment_method" }],
    basis: "Same-period compatible grid-operational CO2 subset; partial only.",
  };
  saved.calculation_summary.complete_four_category_total = {
    status: "unavailable", value: null, unit: "kgCO2e", period_start: "2025-06-01", period_end: "2025-06-30",
    excluded_categories: [
      { category: "water", reason: "historical_water_proxy_not_compatible_with_complete_four_category_total" },
      { category: "waste", reason: "no_supported_waste_category_treatment_method" },
    ],
  };
  saved.calculation_summary.partial_total = {
    status: "calculated", value: "152.004322", unit: "kgCO2", period_start: "2025-06-01", period_end: "2025-06-30",
    included_categories: ["electricity", "water"], excluded_categories: saved.calculation_summary.combined_emissions_summary.excluded_categories,
    basis: "Same-period compatible grid-operational CO2 subset.",
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /Waste: measured 52 kg · dry_recyclable \/ recycled/);
  assert.match(rendered, /No material-specific quantities and treatments were saved with this assessment/);
  assert.match(rendered, /material composition cannot be inferred/);
  assert.match(rendered, /Electricity: 149\.196809 kg CO2e \(CO2 expressed as CO2e using GWP100\(CO2\) = 1\)/);
  assert.match(rendered, /Water: 2\.807513 kg CO2e \(CO2 expressed as CO2e using GWP100\(CO2\) = 1\)/);
  assert.match(rendered, /Transportation uses a petrol well-to-wheel kg CO2e factor, while this subtotal includes only comparable grid-operational kg CO2 results/);
  assert.match(rendered, /Waste emissions: Unavailable/);
  assert.match(rendered, /Recycling remains unquantified/);
  assert.match(rendered, /Total quantified emissions estimate \(available category results\)\n155\.947028 kg CO2e/);
  assert.match(rendered, /Separate compatible partial subtotal \(kg CO2e; not all four categories\): 152\.004322/);
  assert.match(rendered, /Estimated fuel consumption: 1\.338000 L; mileage details are not present in this saved snapshot/);
  assert.doesNotMatch(rendered, /undefined km\/L/);
  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.doesNotMatch(rendered, /52 kg[^\n]*(?:recycling =|landfill =|incineration =)/);
  assert.doesNotMatch(rendered, /Waste emissions: 0(?:\.0+)? kg CO2e/i);
});

test("December 2025 overview derives the quantified total and discloses partial compost and historical water", async () => {
  const saved = assessment({ period_start: "2025-12-01", period_end: "2025-12-31" });
  saved.answers.electricity = { status: "provided", quantity: "200", unit: "kWh" };
  saved.answers.transportation = { status: "provided", quantity: "100", unit: "vehicle_km", vehicle_type: "car", fuel_type: "petrol", fuel_efficiency_km_per_litre: "15" };
  saved.answers.water = { status: "provided", quantity: "35000", unit: "L", water_system: "bengaluru_centralized_2016_17" };
  saved.answers.waste = {
    status: "provided", quantity: "50", unit: "kg",
    waste_material_treatments: [
      { material: "organic_wet", quantity_kg: "23", treatment: "composting" },
      { material: "paper_cardboard", quantity_kg: "5", treatment: "recycling" },
    ],
  };
  saved.domain_results.home_energy = { status: "calculated", activities: [{ status: "calculated", emissions_kg_co2: "135.019737", factor: { source_name: "Central Electricity Authority, CEA Database" } }] };
  saved.domain_results.transport = {
    status: "estimated", emissions: "4.786792", emissions_unit: "kgCO2e", accounting_boundary: "road_fuel_well_to_wheel",
    period_start: saved.period_start, period_end: saved.period_end,
    activities: [{ status: "estimated", estimated_fuel_litres: "6.666667", factor: { source_name: "Smart Freight Centre India", version: "V1.0" } }],
  };
  saved.domain_results.water = {
    status: "estimated", emissions: "2.361981", emissions_unit: "kgCO2", accounting_boundary: "water_system_operational_electricity_historical_proxy",
    period_start: saved.period_start, period_end: saved.period_end,
    activities: [{ status: "estimated", water_energy_proxy_kwh: "68.950000", factor: { water_source_name: "Bengaluru 2016/17 study" } }],
  };
  saved.domain_results.waste = {
    status: "estimated", emissions: "3.801440", emissions_unit: "kgCO2e", coverage_status: "partial",
    accounting_boundary: "waste_composting_direct_process_ghg", period_start: saved.period_start, period_end: saved.period_end,
    activities: [{ status: "estimated", calculated_quantity_kg: "23", unquantified_quantity_kg: "27", unallocated_material_kg: "27", coverage_status: "partial",
      factor: { source_name: "IPCC composting method" }, material_treatment_results: [
        { material: "organic_wet", quantity_kg: "23", treatment: "composting", status: "estimated" },
        { material: "paper_cardboard", quantity_kg: "5", treatment: "recycling", status: "unavailable", reason: "no_documented_household_recycling_process_factor_or_boundary" },
      ],
    }],
  };
  saved.calculation_summary.total_quantified_emissions_estimate = undefined;
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /Total quantified emissions estimate \(available category results\)\n145\.969950 kg CO2e/);
  assert.match(rendered, /This is a quantified estimate based on available category results, not a complete personal carbon footprint\. Water uses a historical proxy, and only composted organic waste is quantified\./);
  assert.match(rendered, /Electricity\n135\.019737 kg CO2/);
  assert.match(rendered, /Transportation\n4\.786792 kg CO2e/);
  assert.match(rendered, /Water\n2\.361981 kg CO2/);
  assert.match(rendered, /Waste\n3\.801440 kg CO2e/);
  assert.match(rendered, /Calculation methodology and limitations/);
  assert.match(rendered, /Other measured materials and unallocated mass remain unquantified, not zero/);
  assert.match(rendered, /No household recycling-process factor and accounting boundary are configured/);
  assert.doesNotMatch(rendered, /complete personal carbon footprint: 145\.969950|145\.969950 kg CO2e[^\n]*complete footprint/i);
  assert.doesNotMatch(rendered, /no_documented_household_recycling_process_factor_or_boundary/);
  assert.doesNotMatch(rendered, /waste emissions: 0(?:\.0+)? kg CO2e/i);
});

test("saved material-treatment entries render as measured inputs and never as assumptions", async () => {
  const saved = assessment({ period_start: "2025-06-01", period_end: "2025-06-30" });
  saved.answers.waste = {
    status: "provided", quantity: "52", unit: "kg",
    waste_material_treatments: [
      { material: "paper_cardboard", quantity_kg: "12", treatment: "recycling" },
      { material: "plastic", quantity_kg: "3", treatment: "landfill" },
    ],
  };
  saved.domain_results.waste = {
    status: "unavailable", reason: "no_supported_waste_category_treatment_method", emissions: null,
    activities: [{ status: "unavailable", reason: "no_supported_waste_category_treatment_method", unallocated_material_kg: "37", material_treatment_results: [
      { material: "paper_cardboard", quantity_kg: "12", treatment: "recycling", status: "unavailable", reason: "no_documented_household_recycling_process_factor_or_boundary" },
      { material: "plastic", quantity_kg: "3", treatment: "landfill", status: "unavailable", reason: "landfill_method_requires_site_and_historical_waste_stream_data" },
    ] }],
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /Measured waste entry — Paper\/cardboard: 12 kg; treatment: recycling/);
  assert.match(rendered, /Measured waste entry — Plastic: 3 kg; treatment: landfill/);
  assert.match(rendered, /Unallocated measured waste: 37 kg; no material or treatment is inferred/);
  assert.match(rendered, /No factor is applied to this entry/);
  assert.doesNotMatch(rendered, /Illustrative treatment allocation only \(assumed, not measured\)/);
});

test("assessment form offers per-material treatment choices without a waste-factor assumption", () => {
  assert.match(assessmentTemplate, /\[\('paper_cardboard', 'Paper\/cardboard'\), \('plastic', 'Plastic'\), \('glass', 'Glass'\), \('metal', 'Metal'\), \('organic_wet', 'Organic\/wet'\), \('other_unknown', 'Other\/unknown'\)\]/);
  assert.match(assessmentTemplate, /data-waste-treatment-quantity="\{\{ material \}\}"/);
  assert.match(assessmentTemplate, /data-waste-treatment-material="\{\{ material \}\}"/);
  assert.match(assessmentTemplate, /option value="recycling"/);
  assert.match(assessmentTemplate, /option value="landfill"/);
  assert.match(assessmentTemplate, /option value="incineration"/);
  assert.match(assessmentTemplate, /option value="composting"/);
  assert.match(assessmentTemplate, /option value="unknown">Unknown \/ not recorded/);
  assert.match(assessmentTemplate, /Only measured organic\/wet waste recorded as composted has a sourced estimate/);
});

test("does not render a saved aggregate whose period differs from the displayed assessment", async () => {
  const saved = assessment();
  saved.calculation_summary.indicative_known_emissions_aggregate = {
    status: "partial", value: "177.981253", unit: "mixed_kg_CO2_and_kg_CO2e",
    period_start: "2025-09-01", period_end: "2025-09-30", included_categories: [],
    category_contributions: [], excluded_categories: [],
  };
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.doesNotMatch(rendered, /177\.981253/);
  assert.doesNotMatch(rendered, /177\.981253/);
});

test("indicates unavailable aggregate without replacing null categories with zero", async () => {
  const saved = assessment({
    calculation_summary: {
      indicative_known_emissions_aggregate: {
        status: "unavailable", value: null, unit: null, included_categories: [], category_contributions: [],
        excluded_categories: categories.map((category) => ({ category, reason: "calculation_unavailable" })),
      },
      complete_four_category_total: { status: "unavailable", value: null, unit: "kgCO2e", excluded_categories: [] },
    },
  });
  const page = makeHarness({ latestAssessment: saved });
  await page.initialize();
  const rendered = renderedText(page.content);

  assert.match(rendered, /No strict compatible four-category total is claimed/);
  assert.doesNotMatch(rendered, /Unavailable[^\n]*0(?:\.0+)? kg CO2e/);
});
