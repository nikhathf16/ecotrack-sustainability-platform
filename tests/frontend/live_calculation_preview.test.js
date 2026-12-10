const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const read = (name) => fs.readFileSync(path.join(__dirname, "../../", name), "utf8");
const activityTemplate = read("app/templates/activity_page.html");
const electricityTemplate = read("app/templates/electricity.html");
const activityScript = read("app/static/js/environmental-activities.js");
const electricityScript = read("app/static/js/electricity.js");
const activityApi = read("app/api/v1/environmental_activities.py");
const carbonApi = read("app/api/v1/carbon.py");
const activityService = read("app/services/environmental_activity_service.py");
const sustainabilityService = read("app/services/sustainability_service.py");

test("existing category pages expose preview regions and wire debounced authenticated CSRF requests", () => {
  assert.match(activityTemplate, /data-calculation-preview/);
  assert.match(electricityTemplate, /data-electricity-preview/);
  assert.match(activityScript, /setTimeout\(updateCategoryPreview, 350\)/);
  assert.match(activityScript, /\/api\/v1\/environmental-activities\/preview\/\$\{previewModule\}/);
  assert.match(activityScript, /"X-CSRF-Token": csrfToken/);
  assert.match(activityScript, /AbortController/);
  assert.match(electricityScript, /\/api\/v1\/carbon\/preview\/electricity/);
  assert.match(electricityScript, /setTimeout\(updatePreview, 300\)/);
  assert.match(electricityScript, /"X-CSRF-Token": csrf/);
  for (const module of ["transportation", "water", "waste"]) {
    assert.ok(activityApi.includes(`@router.post("/preview/${module}")`));
  }
  assert.ok(carbonApi.includes('@router.post("/preview/electricity")'));
  assert.match(activityService, /def preview_user_calculation\(/);
  assert.match(activityService, /_transport_estimate\(db, period_start, period_end, category_answer\)/);
  assert.match(activityService, /_water_estimate\(db, period_start, period_end, category_answer\)/);
  assert.match(activityService, /_waste_estimate\(period_start, period_end, category_answer\)/);
  assert.match(activityTemplate, /id="water-unit" name="unit"[\s\S]*?value="kL"/);
  assert.match(activityScript, /unit: values\.get\("unit"\)/);
  assert.match(activityService, /quantity_litres = measured_quantity \* Decimal\("1000"\) if input_unit == "kL"/);
  for (const material of ["paper_kg", "plastic_kg", "glass_kg", "metal_kg", "organic_wet_kg", "other_unclassified_kg"]) {
    assert.ok(activityTemplate.includes(`data-waste-material="${material}"`));
  }
  assert.match(activityScript, /waste_material_breakdown: materialWeights/);
  assert.match(sustainabilityService, /unallocated_material_kg/);
});

test("preview rendering preserves unavailable states and category-specific disclosures", () => {
  assert.match(electricityScript, /Emissions unavailable for this period/);
  assert.match(electricityScript, /valid_from/);
  assert.match(activityScript, /Estimated fuel consumption/);
  assert.match(activityScript, /TTW .*WTT .*WTW/s);
  assert.match(activityScript, /historical Bengaluru 2016\/17/);
  assert.match(activityScript, /Emissions unavailable/);
  assert.doesNotMatch(activityScript, /quantity\s*\*\s*factor|factor\s*\*\s*quantity/);
  assert.doesNotMatch(electricityScript, /amount\s*\*\s*factor|factor\s*\*\s*amount/);
});
