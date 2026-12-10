const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

class Element {
  constructor(name) { this.name = name; this.children = []; this.attributes = {}; this.className = ""; this.textContent = ""; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = [...children]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
}

const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/monthly-chart-renderer.js"), "utf8");
const context = vm.createContext({
  document: {
    createElement: (name) => new Element(name),
    createElementNS: (_namespace, name) => new Element(name),
  },
});
vm.runInContext(source, context, { filename: "monthly-chart-renderer.js" });
const render = context.EcoTrackMonthlyCharts.render;

const apiResponse = {
  status: "compared",
  current_month: "2027-01-01",
  previous_month: "2026-12-01",
  comparisons: {
    electricity: { status: "compared", unit: "kWh" },
    transportation: { status: "incomparable" },
    water: { status: "compared", unit: "L" },
    waste: { status: "compared", unit: "kg" },
    electricity_emissions: { status: "missing_data" },
  },
  chart_series: {
    electricity: [
      { month: "2026-12", quantity: "290", unit: "kWh", activity_code: "" },
      { month: "2027-01", quantity: "200", unit: "kWh", activity_code: "" },
    ],
    transportation: [],
    water: [
      { month: "2026-12", quantity: "120", unit: "L", activity_code: "" },
      { month: "2027-01", quantity: "90", unit: "L", activity_code: "" },
    ],
    waste: [
      { month: "2026-12", quantity: "50", unit: "kg", activity_code: "" },
      { month: "2027-01", quantity: "30", unit: "kg", activity_code: "" },
    ],
  },
};
const descendants = (element) => [element, ...element.children.flatMap(descendants)];
const renderedCharts = () => {
  const target = new Element("div");
  render(target, apiResponse);
  return { target, cards: target.children.filter((child) => child.name === "article") };
};

test("renders three independent line charts from the comparison API response shape", () => {
  const { target, cards } = renderedCharts();
  assert.equal(cards.length, 3);
  const expected = [["290", "200", "kWh"], ["120", "90", "L"], ["50", "30", "kg"]];
  cards.forEach((card, index) => {
    const nodes = descendants(card);
    const svg = nodes.find((node) => node.name === "svg");
    assert.ok(svg, `chart ${index} has an SVG`);
    assert.equal(nodes.filter((node) => node.name === "polyline").length, 1);
    assert.equal(nodes.filter((node) => node.name === "circle").length, 2);
    const texts = nodes.map((node) => node.textContent);
    for (const label of ["December 2026", "January 2027", expected[index][0], expected[index][1], `Measured quantity (${expected[index][2]})`]) {
      assert.ok(texts.includes(label), `chart includes ${label}`);
    }
    assert.match(svg.attributes["aria-label"], new RegExp(expected[index][2]));
  });
  assert.match(target.children[3].textContent, /Transportation: incomparable/);
  assert.match(target.children[3].textContent, /no conversion is inferred/);
});

test("keeps explicit zero as a point and shows unavailable states for missing series", () => {
  const target = new Element("div");
  render(target, { chart_series: {
    electricity: [], transportation: [],
    water: [
      { month: "2026-12", quantity: "0", unit: "L" },
      { month: "2027-01", quantity: "5", unit: "L" },
    ],
    waste: [],
  }, comparisons: { transportation: { status: "incomparable" } } });
  const cards = target.children.filter((child) => child.name === "article");
  const waterNodes = descendants(cards[1]);
  assert.equal(waterNodes.filter((node) => node.name === "circle").length, 2);
  assert.ok(waterNodes.some((node) => node.textContent === "0"));
  assert.ok(descendants(cards[0]).some((node) => /Two or more consecutive/.test(node.textContent)));
  assert.ok(descendants(cards[2]).some((node) => /Two or more consecutive/.test(node.textContent)));
});

test("rejects malformed or incompatible chart values without drawing a line", () => {
  const target = new Element("div");
  render(target, { chart_series: {
    electricity: [
      { month: "2026-12", quantity: "290", unit: "kWh" },
      { month: "2027-01", quantity: "200", unit: "MWh" },
    ],
    water: [{ month: "2026-12", quantity: "not-a-number", unit: "L" }, { month: "2027-01", quantity: "2", unit: "L" }],
    waste: [],
  }, comparisons: {} });
  const cards = target.children.filter((child) => child.name === "article");
  for (const card of cards) assert.equal(descendants(card).filter((node) => node.name === "polyline").length, 0);
});

test("does not draw a series across missing months or changed activity codes", () => {
  const target = new Element("div");
  render(target, { chart_series: {
    electricity: [],
    water: [
      { month: "2026-11", quantity: "10", unit: "L" },
      { month: "2027-01", quantity: "5", unit: "L" },
    ],
    waste: [],
  }, comparisons: {} });
  const waterCard = target.children.find((child) => child.name === "article" && child.children[0].textContent === "Water consumption");
  assert.equal(descendants(waterCard).filter((node) => node.name === "polyline").length, 0);
});
