const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const window = {};
const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/environmental-activities.js"), "utf8");
vm.runInNewContext(source, {
  window,
  document: { addEventListener() {} },
}, { filename: "environmental-activities.js" });

const renderLines = (entry, module) => window.EcoTrackSavedActivityResults.savedCalculationLines(entry, module).join("\n");

test("saved transportation snapshot shows estimate, period, supplied mileage, unit, factor and source", () => {
  const lines = renderLines({
    period_start: "2026-05-01", period_end: "2026-05-31", calculation_status: "estimated",
    payload: { answer: { activity_code: "transportation.personal_road_vehicle_distance",
      quantity: { value: "78", unit: "vehicle_km" }, attributes: { vehicle_type: "two_wheeler" } },
      mileage_km_per_litre: "50" },
    calculation_result: { status: "estimated", emissions: "4.595292", emissions_unit: "kgCO2e", activities: [{
      estimated_fuel_litres: "1.560000", fuel_efficiency_km_per_litre: "50",
      emissions_components: { ttw_kg_co2e: "3.481920", wtt_kg_co2e: "1.113372", wtw_kg_co2e: "4.595292" },
      factor: { source_name: "Smart Freight Centre India", source_version: "India Default GHG Emission Values V1.0",
        publication_date: "May 2025", factor_components: { ttw_kg_co2e_per_litre: "2.232",
          wtt_kg_co2e_per_litre: "0.7137", wtw_kg_co2e_per_litre: "2.9457" } },
    }] },
  }, "transportation");
  assert.match(lines, /Reporting period: 2026-05-01 to 2026-05-31/);
  assert.match(lines, /Estimated transportation emissions: 4\.595292 kg CO2e/);
  assert.match(lines, /Estimated fuel consumption: 1\.560000 L/);
  assert.match(lines, /User-supplied mileage: 50 km\/L/);
  assert.match(lines, /Measured activity: 78 vehicle_km/);
  assert.match(lines, /Smart Freight Centre India/);
  assert.match(lines, /TTW 2\.232, WTT 0\.7137, WTW 2\.9457/);
});

test("saved water snapshot identifies historical proxy, source, energy and emissions unit", () => {
  const lines = renderLines({
    period_start: "2026-05-01", period_end: "2026-05-01", calculation_status: "estimated",
    payload: { quantity: "42.5000", unit: "L", category: "bathing" },
    calculation_result: { status: "estimated", emissions: "0.123456", emissions_unit: "kgCO2", activities: [{
      water_energy_proxy_kwh: "0.083725", factor: {
        assumption: "Historical Bengaluru 2016/17 proxy; not current supplier performance.",
        water_source_name: "Bengaluru water system study", water_source_version: "2016/17",
        grid_factor: { source_name: "Synthetic test grid factor", source_version: "test-only", value: "1.472" },
      },
    }] },
  }, "water");
  assert.match(lines, /Estimated water emissions \(historical proxy\): 0\.123456 kg CO2/);
  assert.match(lines, /Historical water proxy energy: 0\.083725 kWh/);
  assert.match(lines, /Historical Bengaluru 2016\/17 proxy/);
  assert.match(lines, /Bengaluru water system study/);
  assert.match(lines, /Grid factor: 1\.472 kg CO2\/kWh/);
  assert.match(lines, /Measured activity: 42\.5000 L/);
});

test("saved waste snapshot separates compost estimate from unquantified recycling and mass", () => {
  const compost = renderLines({
    period_start: "2026-05-03", period_end: "2026-05-03", calculation_status: "estimated",
    payload: { quantity: "10", unit: "kg", category: "organic_wet", treatment: "composted" },
    calculation_result: { status: "estimated", emissions: "1.652800", emissions_unit: "kgCO2e", activities: [{
      calculated_quantity_kg: "10", unquantified_quantity_kg: "0", coverage_status: "partial",
      factor: { source_name: "2006 IPCC Guidelines" },
    }] },
  }, "waste");
  assert.match(compost, /Estimated waste emissions: 1\.652800 kg CO2e/);
  assert.match(compost, /Waste category: organic wet · Treatment: composted/);
  assert.match(compost, /2006 IPCC Guidelines/);

  const unsupported = renderLines({
    period_start: "2026-05-04", period_end: "2026-05-04", calculation_status: "unavailable",
    calculation_reason: "no_supported_waste_category_treatment_method",
    payload: { quantity: "54", unit: "kg", category: "dry_recyclable", treatment: "recycled" },
    calculation_result: { status: "unavailable", emissions: null, reason: "no_supported_waste_category_treatment_method", activities: [{
      measured_material_kg: { paper_kg: "1.2" }, unallocated_material_kg: "52.8",
      material_breakdown_note: "No factor is applied to materials or unallocated mass.",
    }] },
  }, "waste");
  assert.match(unsupported, /Emissions: Unavailable · no supported waste category treatment method/);
  assert.match(unsupported, /paper: 1\.2 kg/);
  assert.match(unsupported, /unallocated measured mass: 52\.8 kg/);
  assert.match(unsupported, /No factor is applied/);
  assert.doesNotMatch(unsupported, /emissions: 0(?:\.0+)?\b/i);
});

test("transportation saved list excludes legacy activity codes and unsupported vehicles", () => {
  const entries = [
    { payload: { answer: { activity_code: "transportation.personal_road_vehicle_distance", attributes: { vehicle_type: "car" } } } },
    { payload: { answer: { activity_code: "transportation.personal_road_vehicle_distance", attributes: { vehicle_type: "two_wheeler" } } } },
    { payload: { activity_code: "transportation.personal_road_vehicle_distance", vehicle_type: "car" } },
    { payload: { answer: { activity_code: "transportation.public_intracity_bus_passenger_distance", attributes: { vehicle_type: "car" } } } },
    { payload: { answer: { activity_code: "transportation.personal_road_vehicle_distance", attributes: { vehicle_type: "bus" } } } },
  ];
  assert.equal(window.EcoTrackSavedActivityResults.filterTransportationEntries(entries).length, 3);
});
