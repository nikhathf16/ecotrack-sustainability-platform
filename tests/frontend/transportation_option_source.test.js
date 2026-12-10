const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const read = (relative) => fs.readFileSync(path.join(__dirname, "../..", relative), "utf8");

test("Transportation page defers to the restricted catalog and has no legacy activity options", () => {
  const template = read("app/templates/activity_page.html");
  const marker = template.indexOf('data-transport-code');
  const select = template.slice(marker, template.indexOf("</select>", marker));
  assert.ok(select.includes("Loading supported activities"));
  assert.ok(!select.includes('value="transportation.'));
  assert.ok(!template.includes("Road fuel consumed"));
  assert.ok(!template.includes("Public intracity bus passenger distance"));
  assert.ok(!template.includes("Metro/MRTS passenger distance"));
  assert.ok(!template.includes("Cycling distance"));
  assert.ok(template.includes("Personal road-vehicle distance is the supported activity"));

  const api = read("app/api/v1/environmental_activities.py");
  assert.ok(api.includes("code == TransportationActivityCode.PERSONAL_ROAD_VEHICLE_DISTANCE"));
  assert.ok(api.includes("RoadVehicleType.TWO_WHEELER.value, RoadVehicleType.CAR.value"));
  assert.ok(api.includes('response.headers["Cache-Control"] = "no-store, max-age=0"'));

  const loader = read("app/static/js/transportation-form-controls.js");
  assert.ok(loader.includes('cache: "no-store"'));
  assert.ok(loader.includes("catalog.transportation.length !== 1"));
  assert.ok(loader.includes("Only personal road vehicle distance"));
});

test("Personal Assessment shows the same single activity and exactly two road-vehicle types", () => {
  const template = read("app/templates/_assessment_answers.html");
  const marker = template.indexOf('data-transport-road-vehicle-type');
  const vehicleSelect = template.slice(marker, template.indexOf("</select>", marker));
  const values = [...vehicleSelect.matchAll(/<option[^>]*value="([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(values, ["two_wheeler", "car"]);
  assert.ok(!vehicleSelect.includes("bus"));
  assert.ok(!vehicleSelect.includes("other_supported_vehicle"));
  assert.ok(!template.includes("data-transport-fuel-fields"));
  assert.ok(!template.includes("data-transport-ev-fields"));

  const workflow = read("app/static/js/sustainability-workflows.js");
  assert.ok(workflow.includes('cache: "no-store"'));
  assert.ok(workflow.includes("catalog.transportation.length !== 1"));
  assert.ok(workflow.includes("transportation.personal_road_vehicle_distance"));
});
