const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.join(__dirname, "../..");
const source = fs.readFileSync(path.join(root, "app/static/js/app.js"), "utf8");

class Element {
  constructor(tagName = "") { this.tagName = tagName; this.children = []; this.hidden = false; this.textContent = ""; this.listeners = {}; this.attributes = {}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  get text() { return [this.textContent, ...this.children.map((child) => child.text || child.textContent || "")].join(" "); }
}

const response = (body) => ({ ok: true, json: async () => body });

test("dashboard renders saved transport and water estimates with accurate partial and complete totals", async () => {
  const elements = new Map();
  const get = (selector) => {
    if (!elements.has(selector)) elements.set(selector, new Element());
    return elements.get(selector);
  };
  const dashboard = { querySelector: get };
  const assessment = {
    id: "personal-latest",
    created_at: "2025-12-01T00:00:00+00:00",
    period_start: "2025-11-01",
    period_end: "2025-11-30",
    coverage_status: "partial",
    known_emissions_kg_co2: "168.774671",
    answers: {
      electricity: { status: "provided", quantity: "250", unit: "kWh" },
      transportation: { status: "provided", quantity: "78", unit: "vehicle_km" },
      water: { status: "provided", quantity: "154", unit: "L" },
      waste: { status: "provided", quantity: "54", unit: "kg" },
    },
    domain_results: {
      home_energy: { status: "calculated", activities: [{ activity_key: "grid_electricity_kwh", status: "calculated", amount: "250", emissions_kg_co2: "168.774671", factor: { value: "0.675098683", reference_period: "FY 2025-26", source_name: "CEA" } }] },
      transport: { status: "estimated", emissions: "4.595292", emissions_unit: "kgCO2e", activities: [{ estimated_fuel_litres: "1.560000", factor: { source_name: "Smart Freight Centre India", source_version: "V1.0-May-2025" } }] },
      water: { status: "estimated", emissions: "0.204811", emissions_unit: "kgCO2", activities: [{ water_energy_proxy_kwh: "0.303380", factor: { water_source_name: "Bengaluru 2016/17 study", water_source_version: "2016-17-case-study", grid_factor: { source_name: "Central Electricity Authority", source_version: "22.0" } } }] },
      waste: { status: "unavailable", reason: "no_supported_waste_category_treatment_method", emissions: null },
    },
    calculation_summary: {
      complete_four_category_total: { status: "unavailable", value: null, excluded_categories: [
        { category: "water", reason: "historical_water_proxy_not_compatible_with_complete_four_category_total" },
        { category: "waste", reason: "no_supported_waste_category_treatment_method" },
      ] },
      combined_emissions_summary: { status: "partial", value: "168.979482", unit: "kgCO2e", included_categories: ["electricity", "water"], excluded_categories: [
        { category: "transportation", reason: "emissions_metric_or_factor_boundary_not_compatible_with_verified_grid_CO2_subset" },
      ] },
    },
  };
  let ready;
  const document = {
    addEventListener: (name, callback) => { if (name === "DOMContentLoaded") ready = callback; },
    querySelector: (selector) => selector === 'meta[name="csrf-token"]' ? { content: "csrf" } : selector === "[data-dashboard]" ? dashboard : null,
    createElement: () => new Element(),
    createElementNS: () => new Element(),
  };
  vm.runInNewContext(source, {
    document,
    fetch: async (url) => {
      if (url === "/api/v1/carbon/summary") return response({ latest_assessment: null });
      if (url === "/api/v1/carbon/assessments") return response([]);
      if (url === "/api/v1/sustainability/assessments/latest") return response({ assessment });
      throw new Error(`Unexpected URL ${url}`);
    },
    AbortController,
    setTimeout,
    clearTimeout,
    Date,
  });
  ready();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const rendered = get("[data-personal-category-results]").text;
  assert.match(rendered, /Estimated transportation emissions: 4\.595292 kg CO2e/);
  assert.match(rendered, /Estimated fuel use: 1\.560000 L/);
  assert.match(rendered, /Transportation factor source: Smart Freight Centre India \(V1\.0-May-2025\)/);
  assert.match(rendered, /Estimated water emissions \(historical proxy\): 0\.204811 kg CO2/);
  assert.match(rendered, /not a current supplier-specific water factor/);
  assert.match(rendered, /Water proxy benchmark source: Bengaluru 2016\/17 study/);
  assert.match(rendered, /Water proxy grid factor source: Central Electricity Authority/);
  assert.match(rendered, /Electricity factor source: CEA/);
  assert.match(rendered, /Waste emissions: Unavailable — no supported waste category treatment method/);
  assert.match(rendered, /Complete four-category total: unavailable/);
  assert.match(rendered, /Compatible partial subtotal: 168\.979482 kg CO2e; included electricity, water/);
  assert.match(rendered, /Excluded from partial subtotal: transportation/);
});

test("dashboard selects latest personal assessment and charts one point per reporting period", async () => {
  const elements = new Map();
  const get = (selector) => {
    if (!elements.has(selector)) elements.set(selector, new Element());
    return elements.get(selector);
  };
  const dashboard = { querySelector: get };
  const personal = {
    id: "personal-december-latest", created_at: "2026-01-02T12:00:00+00:00",
    period_start: "2025-12-01", period_end: "2025-12-31", coverage_status: "partial",
    answers: { electricity: { status: "provided", quantity: "200", unit: "kWh" } },
    domain_results: { home_energy: { status: "calculated", activities: [{ activity_key: "grid_electricity_kwh", amount: "200", unit: "kWh", status: "calculated", emissions_kg_co2: "135.019737", factor: { value: "0.675098683", reference_period: "FY 2025-26", source_name: "CEA" } }] } },
  };
  const carbonApiLatest = {
    id: "carbon-december-later", created_at: "2026-01-03T12:00:00+00:00",
    period_start: "2025-12-01", period_end: "2025-12-31", coverage_status: "partial",
    domain_results: { home_energy: { status: "calculated", activities: [{ activity_key: "grid_electricity_kwh", amount: "233", unit: "kWh", status: "calculated", emissions_kg_co2: "157.297993", factor: { value: "0.675098683", reference_period: "FY 2025-26", source_name: "CEA" } }] } },
  };
  const carbonRows = [
    carbonApiLatest,
    { ...carbonApiLatest, id: "carbon-december-earlier", created_at: "2026-01-01T12:00:00+00:00", domain_results: { home_energy: { status: "calculated", activities: [{ activity_key: "grid_electricity_kwh", amount: "240", unit: "kWh", status: "calculated", emissions_kg_co2: "162", factor: { value: "0.675", reference_period: "FY 2025-26", source_name: "CEA" } }] } } },
    { ...carbonApiLatest, id: "carbon-january", created_at: "2026-02-01T12:00:00+00:00", period_start: "2026-01-01", period_end: "2026-01-31", domain_results: { home_energy: { status: "calculated", activities: [{ activity_key: "grid_electricity_kwh", amount: "180", unit: "kWh", status: "calculated", emissions_kg_co2: "121.5", factor: { value: "0.675", reference_period: "FY 2025-26", source_name: "CEA" } }] } } },
  ];
  let ready;
  const document = {
    addEventListener: (name, callback) => { if (name === "DOMContentLoaded") ready = callback; },
    querySelector: (selector) => selector === 'meta[name="csrf-token"]' ? { content: "csrf" } : selector === "[data-dashboard]" ? dashboard : null,
    createElement: (tag) => new Element(tag),
    createElementNS: (_namespace, tag) => new Element(tag),
  };
  vm.runInNewContext(source, {
    document,
    fetch: async (url) => {
      if (url === "/api/v1/carbon/summary") return response({ latest_assessment: carbonApiLatest });
      if (url === "/api/v1/carbon/assessments") return response(carbonRows);
      if (url === "/api/v1/sustainability/assessments/latest") return response({ assessment: personal });
      throw new Error(`Unexpected URL ${url}`);
    },
    AbortController, setTimeout, clearTimeout, Date, Map,
  });
  ready();
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(get("[data-summary-consumption]").textContent, "200 kWh");
  assert.equal(get("[data-summary-emissions]").textContent, "135.019737");
  assert.equal(get("[data-summary-period]").textContent, "2025-12-01 to 2025-12-31");
  const chart = get("[data-consumption-chart]").children[0];
  const duplicatePeriodLabels = chart.children.filter((child) => child.tagName === "text" && child.textContent === "2025-12-01");
  assert.equal(duplicatePeriodLabels.length, 1);
  assert.equal(chart.children.filter((child) => child.tagName === "circle").length, 2);
  // History remains append-only and still includes both December snapshots.
  assert.equal(get("[data-history-body]").children.length, 3);
});
