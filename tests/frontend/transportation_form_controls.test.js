const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

class Control {
  constructor() { this.children = []; this.listeners = {}; this.disabled = false; this.required = false; this.hidden = false; this.value = ""; }
  append(...items) { this.children.push(...items); if (this.value === "" && this.children.length === 1) this.value = items[0].value; }
  replaceChildren(...items) { this.children = [...items]; this.value = items[0]?.value || ""; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  dispatch(name) { this.listeners[name]?.({ type: name }); }
  get options() { return this.children; }
}

const window = {};
const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/transportation-form-controls.js"), "utf8");
vm.runInNewContext(source, {
  window, document: { createElement: () => ({ value: "", textContent: "" }) },
  AbortController, setTimeout, clearTimeout,
}, {
  filename: "transportation-form-controls.js",
});

const catalog = {
  transportation: [
    {
      code: "transportation.personal_road_vehicle_distance", display_name: "Road distance",
      allowed_units: ["vehicle_km"], allowed_attribute_fields: ["vehicle_type", "powertrain", "hybrid_classification"],
      required_attribute_fields: ["vehicle_type"], allowed_services: [], measurement_quality_options: ["direct_measurement"],
    },
  ],
  attribute_options: {
    vehicle_type: ["car", "two_wheeler"], fuel_type: ["petrol", "diesel"],
    powertrain: ["petrol", "diesel", "battery_electric", "hybrid"],
    hybrid_classification: ["plug_in_hybrid", "non_plug_in_hybrid", "unknown"], service: ["intracity_public_bus"],
    charging_included_in_household_electricity: ["included_in_household_electricity", "unknown"],
  },
};

const createFixture = () => {
  const root = new Control();
  const controls = {
    root, activity: new Control(), quantity: new Control(), unit: new Control(), quality: new Control(), date: new Control(),
    mileage: new Control(),
  };
  const wrappers = {};
  const attributes = {};
  for (const field of Object.keys(catalog.attribute_options)) {
    wrappers[field] = new Control();
    attributes[field] = new Control();
    wrappers[field].querySelector = () => attributes[field];
  }
  root.querySelector = (selector) => {
    const wrapped = selector.match(/^\[data-attribute-wrap="([^"]+)"\]$/);
    if (wrapped) return wrappers[wrapped[1]];
    const attribute = selector.match(/^\[data-attribute="([^"]+)"\]$/);
    if (attribute) return attributes[attribute[1]];
    return null;
  };
  controls.quantity.value = "12.3400";
  controls.date.value = "2026-05-02";
  return { root, controls, wrappers, attributes };
};

test("selection enables catalog-matched measurement controls and builds exact payload", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  assert.equal(fixture.controls.quantity.disabled, true);
  assert.equal(fixture.controls.unit.disabled, true);

  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  assert.equal(fixture.controls.quantity.disabled, false);
  assert.equal(fixture.controls.unit.disabled, false);
  assert.equal(fixture.controls.quality.disabled, false);
  assert.deepEqual(fixture.controls.unit.options.map((item) => item.value), ["vehicle_km"]);
  assert.deepEqual(fixture.controls.quality.options.map((item) => item.value), ["direct_measurement"]);
  assert.equal(fixture.wrappers.vehicle_type.hidden, false);
  assert.equal(fixture.attributes.vehicle_type.required, true);
  fixture.attributes.vehicle_type.value = "car";
  fixture.attributes.powertrain.value = "petrol";
  fixture.controls.mileage.value = "15";

  const payload = JSON.parse(JSON.stringify(controller.buildPayload()));
  assert.deepEqual(payload, {
    activity_date: "2026-05-02",
    answer: {
      activity_code: "transportation.personal_road_vehicle_distance", answer_status: "provided",
      quantity: { value: "12.3400", unit: "vehicle_km" }, measurement_quality: "direct_measurement",
      attributes: { vehicle_type: "car", powertrain: "petrol" },
    },
    mileage_km_per_litre: "15",
  });
});

test("catalog rejects removed transportation activities and unsupported road vehicles", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  const removed = {
    ...catalog.transportation[0],
    code: "transportation.public_intracity_bus_passenger_distance",
    display_name: "Public bus",
    allowed_units: ["passenger_km"],
  };
  assert.throws(() => controller.initialize({ ...catalog, transportation: [catalog.transportation[0], removed] }),
    /Only personal road vehicle distance/);
  assert.throws(() => controller.initialize({
    ...catalog, attribute_options: { ...catalog.attribute_options, vehicle_type: ["car", "bus"] },
  }), /Only personal road vehicle distance/);
});

test("non-hybrid powertrains clear, hide, disable, and omit hybrid classification", () => {
  for (const powertrain of ["petrol", "diesel", "battery_electric"]) {
    const fixture = createFixture();
    const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
    controller.initialize(catalog);
    fixture.controls.activity.value = catalog.transportation[0].code;
    fixture.controls.activity.dispatch("change");
    fixture.controls.quantity.value = "60";
    fixture.attributes.vehicle_type.value = "two_wheeler";
    fixture.attributes.powertrain.value = powertrain;
    fixture.attributes.powertrain.dispatch("change");
    if (powertrain === "petrol") fixture.controls.mileage.value = "50";

    assert.equal(fixture.wrappers.hybrid_classification.hidden, true);
    assert.equal(fixture.attributes.hybrid_classification.disabled, true);
    assert.equal(fixture.attributes.hybrid_classification.required, false);
    assert.equal(fixture.attributes.hybrid_classification.value, "");
    const payload = JSON.parse(JSON.stringify(controller.buildPayload()));
    assert.equal(payload.answer.quantity.value, "60");
    assert.equal(payload.answer.quantity.unit, "vehicle_km");
    assert.equal(Object.hasOwn(payload.answer.attributes, "hybrid_classification"), false);
  }
});

test("hybrid requires and submits its classification, then clears it when changed to petrol", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  fixture.controls.quantity.value = "60";
  fixture.attributes.vehicle_type.value = "two_wheeler";
  fixture.attributes.powertrain.value = "hybrid";
  fixture.attributes.powertrain.dispatch("change");
  assert.equal(fixture.wrappers.hybrid_classification.hidden, false);
  assert.equal(fixture.attributes.hybrid_classification.disabled, false);
  assert.equal(fixture.attributes.hybrid_classification.required, true);
  fixture.attributes.hybrid_classification.value = "unknown";
  assert.equal(JSON.parse(JSON.stringify(controller.buildPayload())).answer.attributes.hybrid_classification, "unknown");

  fixture.attributes.powertrain.value = "petrol";
  fixture.attributes.powertrain.dispatch("change");
  assert.equal(fixture.wrappers.hybrid_classification.hidden, true);
  assert.equal(fixture.attributes.hybrid_classification.disabled, true);
  assert.equal(fixture.attributes.hybrid_classification.value, "");
  fixture.controls.mileage.value = "50";
  assert.equal(Object.hasOwn(JSON.parse(JSON.stringify(controller.buildPayload())).answer.attributes,
    "hybrid_classification"), false);
});

test("petrol two-wheeler distance requires supplied mileage and submits it without conversion", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  fixture.controls.quantity.value = "78.00";
  fixture.attributes.vehicle_type.value = "two_wheeler";
  fixture.attributes.vehicle_type.dispatch("change");
  fixture.attributes.powertrain.value = "petrol";
  fixture.attributes.powertrain.dispatch("change");
  assert.equal(fixture.controls.mileage.disabled, false);
  assert.equal(fixture.controls.mileage.required, true);
  assert.throws(() => controller.buildPayload(), /user-supplied mileage greater than zero/i);
  fixture.controls.mileage.value = "50";
  const payload = JSON.parse(JSON.stringify(controller.buildPayload()));
  assert.equal(payload.answer.quantity.value, "78.00");
  assert.equal(payload.answer.quantity.unit, "vehicle_km");
  assert.equal(payload.mileage_km_per_litre, "50");
  fixture.attributes.powertrain.value = "diesel";
  fixture.attributes.powertrain.dispatch("change");
  assert.equal(fixture.controls.mileage.disabled, true);
  assert.equal(fixture.controls.mileage.required, false);
  assert.equal(fixture.controls.mileage.value, "");
  assert.equal(Object.hasOwn(controller.buildPayload(), "mileage_km_per_litre"), false);
});

test("petrol car distance requires user mileage, enforces its input bound, and submits the exact value", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  fixture.controls.quantity.value = "100";
  fixture.attributes.vehicle_type.value = "car";
  fixture.attributes.vehicle_type.dispatch("change");
  fixture.attributes.powertrain.value = "petrol";
  fixture.attributes.powertrain.dispatch("change");
  assert.equal(fixture.controls.mileage.disabled, false);
  assert.equal(fixture.controls.mileage.required, true);
  assert.equal(fixture.controls.mileage.max, "100");
  assert.throws(() => controller.buildPayload(), /petrol car's mileage/i);
  for (const invalid of ["0", "-1", "not-a-number", "100.001"]) {
    fixture.controls.mileage.value = invalid;
    assert.throws(() => controller.buildPayload(), /petrol car's mileage/i);
  }
  fixture.controls.mileage.value = "15.000";
  const payload = JSON.parse(JSON.stringify(controller.buildPayload()));
  assert.equal(payload.answer.quantity.value, "100");
  assert.equal(payload.answer.quantity.unit, "vehicle_km");
  assert.equal(payload.mileage_km_per_litre, "15.000");
});

test("resetting after a save disables controls until a new activity is selected", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  assert.equal(fixture.controls.quantity.disabled, false);
  fixture.controls.activity.value = "";
  controller.update();
  assert.equal(fixture.controls.quantity.disabled, true);
  assert.equal(fixture.controls.unit.disabled, true);
  assert.equal(fixture.controls.quality.disabled, true);
});

test("catalog loader requests the API contract and initializes dependent fields", async () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  const status = new Control();
  const error = new Control();
  const retry = new Control();
  error.hidden = true;
  retry.hidden = true;
  let request;
  const loaded = await window.EcoTrackTransportationForm.loadCatalog({
    fetchCatalog: async (url, options) => {
      request = { url, credentials: options.credentials, cache: options.cache, signal: options.signal };
      return { ok: true, json: async () => catalog };
    },
    initialize: (body) => controller.initialize(body), status, error, retry,
  });
  assert.equal(loaded, true);
  assert.equal(request.url, "/api/v1/environmental-activities/catalog");
  assert.equal(request.credentials, "same-origin");
  assert.equal(request.cache, "no-store");
  assert.equal(status.textContent, "Select an activity to enable its supported measurement fields.");
  assert.equal(error.hidden, true);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  assert.equal(fixture.controls.quantity.disabled, false);
  assert.deepEqual(fixture.controls.quality.options.map((item) => item.value), ["direct_measurement"]);
  assert.deepEqual(fixture.attributes.vehicle_type.options.map((item) => item.value), ["", "car", "two_wheeler"]);
  assert.deepEqual(fixture.attributes.vehicle_type.options.map((item) => item.textContent), ["Select", "Car", "2-wheeler"]);
  assert.deepEqual(fixture.attributes.powertrain.options.map((item) => item.value),
    ["", "petrol", "diesel", "battery_electric", "hybrid"]);
});

test("catalog failure is visible and the retry action can initialize successfully", async () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  const status = new Control();
  const error = new Control();
  const retry = new Control();
  error.hidden = true;
  retry.hidden = true;
  let attempts = 0;
  const run = () => window.EcoTrackTransportationForm.loadCatalog({
    fetchCatalog: async () => {
      attempts += 1;
      return attempts === 1 ? { ok: false } : { ok: true, json: async () => catalog };
    },
    initialize: (body) => controller.initialize(body), status, error, retry,
  });
  assert.equal(await run(), false);
  assert.equal(status.textContent, "Activity choices are not ready.");
  assert.equal(error.hidden, false);
  assert.match(error.textContent, /unavailable.*retry/i);
  assert.equal(retry.hidden, false);
  retry.addEventListener("click", run);
  await retry.listeners.click();
  assert.equal(attempts, 2);
  assert.equal(error.hidden, true);
  assert.equal(retry.hidden, true);
  assert.equal(status.textContent, "Select an activity to enable its supported measurement fields.");
});

test("a stalled catalog request times out to a visible retry state", async () => {
  const status = new Control();
  const error = new Control();
  const retry = new Control();
  error.hidden = true;
  retry.hidden = true;
  const loaded = await window.EcoTrackTransportationForm.loadCatalog({
    fetchCatalog: () => new Promise(() => {}), initialize: () => {}, status, error, retry, timeoutMs: 1,
  });
  assert.equal(loaded, false);
  assert.equal(status.textContent, "Activity choices are not ready.");
  assert.match(error.textContent, /timed out.*retry/i);
  assert.equal(retry.hidden, false);
});

test("missing, negative, non-numeric, and unsupported catalog measurements fail closed", () => {
  const fixture = createFixture();
  const controller = window.EcoTrackTransportationForm.createController(fixture.controls);
  controller.initialize(catalog);
  assert.throws(() => controller.buildPayload(), /Select a supported/);
  fixture.controls.activity.value = catalog.transportation[0].code;
  fixture.controls.activity.dispatch("change");
  for (const value of ["", "-1", "not-a-number"]) {
    fixture.controls.quantity.value = value;
    assert.throws(() => controller.buildPayload(), /valid non-negative measured quantity/);
  }
  assert.throws(() => controller.initialize({ ...catalog, transportation: [{
    ...catalog.transportation[0], allowed_units: ["miles"],
  }] }), /unsupported or incomplete/);
});
