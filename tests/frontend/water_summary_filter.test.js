const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const window = {};
const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/water-summary-filter.js"), "utf8");
vm.runInNewContext(source, { window }, { filename: "water-summary-filter.js" });
const filterEntries = window.EcoTrackWaterSummaryFilter.filterEntries;

const entry = (id, category, quantity, periodStart = "2026-05-01", periodEnd = periodStart, periodType = "daily") => ({
  id,
  module: "water",
  period_start: periodStart,
  period_end: periodEnd,
  payload: { category, quantity, unit: "L", period_type: periodType },
});

test("ALL combines distinct categories once with exact decimal arithmetic", () => {
  const records = [entry("bathing-1", "bathing", "42.5000"), entry("cooking-1", "cooking", "75.2500")];
  const result = filterEntries(records, { category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01" });
  assert.deepEqual(JSON.parse(JSON.stringify(result)), {
    status: "available", total_litres: "117.7500", by_category: { bathing: "42.5000", cooking: "75.2500" }, entry_count: 2,
  });
});

test("category filters retain original category selection", () => {
  const result = filterEntries([
    entry("bathing-1", "bathing", "42.5000"), entry("cooking-1", "cooking", "75.2500"),
  ], { category: "bathing", periodStart: "2026-05-01", periodEnd: "2026-05-01" });
  assert.equal(result.status, "available");
  assert.equal(result.total_litres, "42.5000");
  assert.deepEqual(JSON.parse(JSON.stringify(result.by_category)), { bathing: "42.5000" });
});

test("one ALL capture is presented as a whole-use total, and overlap with categories conflicts", () => {
  const whole = entry("whole-1", "ALL", "117.7500");
  const result = filterEntries([whole], {
    category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  });
  assert.equal(result.status, "available");
  assert.equal(result.total_litres, "117.7500");
  assert.deepEqual(JSON.parse(JSON.stringify(result.by_category)), { ALL: "117.7500" });

  const conflict = filterEntries([whole, entry("bathing-1", "bathing", "42.5")], {
    category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  });
  assert.equal(conflict.status, "conflict");
  assert.equal(filterEntries([whole], {
    category: "bathing", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  }).status, "conflict");
});

test("duplicate IDs are counted once and duplicate category readings fail closed", () => {
  const duplicate = entry("bathing-1", "bathing", "42.5");
  const deduped = filterEntries([duplicate, { ...duplicate, payload: { ...duplicate.payload } }], {
    category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  });
  assert.equal(deduped.total_litres, "42.5");
  assert.equal(deduped.entry_count, 1);

  const conflict = filterEntries([duplicate, entry("bathing-2", "bathing", "7")], {
    category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  });
  assert.equal(conflict.status, "conflict");
});

test("periods that only overlap are not combined", () => {
  const result = filterEntries([
    entry("monthly", "bathing", "100", "2026-05-01", "2026-05-31", "monthly"),
    entry("daily", "cooking", "5", "2026-05-02", "2026-05-02", "daily"),
  ], { category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-31" });
  assert.equal(result.status, "incompatible_period");
});

test("unknown stored categories and invalid periods fail closed", () => {
  assert.equal(filterEntries([entry("unknown", "steam", "10")], {
    category: "ALL", periodStart: "2026-05-01", periodEnd: "2026-05-01",
  }).status, "unavailable");
  assert.equal(filterEntries([], {
    category: "ALL", periodStart: "2026-05-02", periodEnd: "2026-05-01",
  }).status, "invalid_filter");
});
