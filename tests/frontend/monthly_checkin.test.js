const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/sustainability-workflows.js"), "utf8");

class Element {
  constructor(name = "div") {
    this.name = name;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.dataset = {};
    this.value = "";
    this.textContent = "";
    this.className = "";
    this.disabled = false;
    this.hidden = false;
    this.parentElement = null;
  }
  append(...children) { for (const child of children) { child.parentElement = this; this.children.push(child); } }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  querySelector(selector) { return this.nodes?.[selector] || null; }
  querySelectorAll(selector) { return this.nodeLists?.[selector] || []; }
  reportValidity() { return true; }
}

const answer = (quantity, unit, activity_code) => quantity == null
  ? { status: "unknown" }
  : { status: "provided", quantity, unit, ...(activity_code ? { activity_code } : {}) };

const savedCheckins = [
  {
    month_start: "2027-01-01", month_end: "2027-01-31",
    answers: {
      electricity: answer("200", "kWh"),
      transportation: answer("70", "vehicle_km", "transportation.personal_road_vehicle_distance"),
      water: answer("90", "L"), waste: answer("30", "kg"),
    }, recommendation_statuses: {}, implementation_frequency: "often",
  },
  {
    month_start: "2026-12-01", month_end: "2026-12-31",
    answers: {
      electricity: answer("290", "kWh"),
      transportation: answer("59.9978", "passenger_km", "transportation.public_intracity_bus_passenger_distance"),
      water: answer("120", "L"), waste: answer("50", "kg"),
    }, recommendation_statuses: {}, implementation_frequency: "sometimes",
  },
  {
    month_start: "2026-03-01", month_end: "2026-03-31",
    answers: {
      electricity: answer("180", "kWh"), transportation: answer(null),
      water: answer("100", "L"), waste: answer("45", "kg"),
    }, recommendation_statuses: {}, implementation_frequency: "rarely",
  },
];

const createPage = async (records = savedCheckins) => {
  const month = new Element("input"); month.value = "2026-12";
  const selected = new Element("section");
  const saveButton = new Element("button");
  const recs = new Element("div");
  const success = new Element("div");
  const error = new Element("div");
  const compare = new Element("section");
  const charts = new Element("section");
  const history = new Element("section");
  const page = new Element("main");
  const form = new Element("form");
  form.nodes = {
    '[name="month"]': month,
    "[data-checkin-selected-record]": selected,
    'button[type="submit"]': saveButton,
    "[data-checkin-recommendations]": recs,
    "[data-checkin-success]": success,
    "[data-checkin-error]": error,
  };
  form.nodeLists = {
    "[data-answer-category]": [],
    "input, select, textarea, button": [month, saveButton],
    "[data-recommendation-id]": [],
  };
  form.parentElement = page;
  page.nodes = {
    "[data-checkin-comparison]": compare,
    "[data-checkin-charts]": charts,
    "[data-checkin-history]": history,
  };
  let ready;
  const document = {
    readyState: "loading",
    addEventListener: (_name, callback) => { ready = callback; },
    createElement: (name) => new Element(name),
    querySelector: (selector) => ({ "[data-monthly-checkin-form]": form })[selector] || null,
    querySelectorAll: () => [],
  };
  const comparison = {
    status: "compared", previous_month: "2026-12-01", current_month: "2027-01-01",
    comparisons: { electricity: { status: "compared", direction: "lower_activity", change: "-90", unit: "kWh" } },
    chart_series: {
      electricity: [
        { month: "2026-12", quantity: "290", unit: "kWh", activity_code: "" },
        { month: "2027-01", quantity: "200", unit: "kWh", activity_code: "" },
      ],
      water: [
        { month: "2026-12", quantity: "120", unit: "L", activity_code: "" },
        { month: "2027-01", quantity: "90", unit: "L", activity_code: "" },
      ],
      waste: [
        { month: "2026-12", quantity: "50", unit: "kg", activity_code: "" },
        { month: "2027-01", quantity: "30", unit: "kg", activity_code: "" },
      ],
      transportation: [],
    },
  };
  const window = { EcoTrackMonthlyCharts: { render() {} } };
  vm.runInNewContext(source, {
    document, window, FormData: class { get() { return null; } },
    fetch: async (url) => {
      if (url === "/api/v1/sustainability/recommendations") return { ok: true, json: async () => ({ recommendations: [] }) };
      if (url === "/api/v1/sustainability/checkins/comparison") return { ok: true, json: async () => comparison };
      if (url === "/api/v1/sustainability/checkins") return { ok: true, json: async () => ({ checkins: records }) };
      throw new Error(`Unexpected request ${url}`);
    },
    Date, AbortController, setTimeout, clearTimeout, crypto: { getRandomValues: (value) => value },
  }, { filename: "sustainability-workflows.js" });
  await ready();
  // The page starts the history request without blocking DOMContentLoaded.
  // Let the mocked fetch/Promise.all continuation render the selected month.
  await new Promise((resolve) => setImmediate(resolve));
  return { month, selected, saveButton, history, page, form };
};

const textOf = (node) => [node.textContent, ...(node.children || []).map(textOf)].filter(Boolean).join("\n");
const descendants = (node) => [node, ...(node.children || []).flatMap(descendants)];

test("selecting saved December, January, and March check-ins displays owner-scoped measurements and protects immutable snapshots", async () => {
  const page = await createPage();
  let selectedText = textOf(page.selected);
  assert.match(selectedText, /December 2026/);
  assert.match(selectedText, /Saved snapshot for 2026-12-01 through 2026-12-31/);
  assert.match(selectedText, /Electricity: 290 kWh/);
  assert.match(selectedText, /Transportation: 59\.9978 passenger_km; activity type: public intracity bus passenger distance/);
  assert.match(selectedText, /Water: 120 L/);
  assert.match(selectedText, /Waste: 50 kg/);
  assert.equal(page.saveButton.disabled, true);

  const historyButtons = descendants(page.history).filter((element) => element.name === "button");
  assert.notEqual(textOf(page.history), "", `history should render saved months; got ${textOf(page.history)}`);
  const januaryButton = historyButtons.find((element) => /January 2027/.test(element.getAttribute("aria-label") || ""));
  assert.ok(januaryButton);
  januaryButton.listeners.click();
  assert.equal(page.month.value, "2027-01");
  selectedText = textOf(page.selected);
  assert.match(selectedText, /Electricity: 200 kWh/);
  assert.match(selectedText, /Transportation: 70 vehicle_km/);
  assert.match(selectedText, /Water: 90 L/);
  assert.match(selectedText, /Waste: 30 kg/);
  assert.equal(page.saveButton.disabled, true);

  const marchButton = historyButtons.find((element) => /March 2026/.test(element.getAttribute("aria-label") || ""));
  assert.ok(marchButton);
  marchButton.listeners.click();
  assert.equal(page.month.value, "2026-03");
  assert.match(textOf(page.selected), /Electricity: 180 kWh/);
  assert.equal(page.saveButton.disabled, true);
});

test("a missing month clearly offers a new snapshot without altering existing months", async () => {
  const page = await createPage();
  page.month.value = "2026-11";
  page.month.listeners.change();
  assert.match(textOf(page.selected), /No check-in is saved for 2026-11 in this account/);
  assert.match(textOf(page.selected), /create an immutable monthly snapshot/);
  assert.equal(page.saveButton.disabled, false);
});
