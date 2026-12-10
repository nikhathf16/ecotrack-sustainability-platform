const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const window = {};
class Element {
  constructor(name) { this.name = name; this.children = []; this.attributes = {}; this.listeners = {}; this.textContent = ""; this.value = ""; this.disabled = false; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = [...children]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
}
const source = fs.readFileSync(path.join(__dirname, "../../app/static/js/sustainability-overview.js"), "utf8");
vm.runInNewContext(source, {
  window,
  document: { readyState: "loading", addEventListener() {}, createElement: (name) => new Element(name) },
}, { filename: "sustainability-overview.js" });

test("recommendation dashboard counts saved in-progress and implemented statuses", () => {
  const response = {
    recommendations: [
      { id: "one", status: "in_progress" },
      { id: "two", status: "implemented" },
      { id: "three", status: "not_started" },
      { id: "four", status: "discontinued" },
    ],
  };
  assert.deepEqual(
    { ...window.EcoTrackSustainabilityOverview.recommendationCounts(response.recommendations) },
    { total: 4, pending: 1, inProgress: 1, implemented: 1 },
  );
});

test("empty recommendation response produces zero counts without invented records", () => {
  assert.deepEqual(
    { ...window.EcoTrackSustainabilityOverview.recommendationCounts([]) },
    { total: 0, pending: 0, inProgress: 0, implemented: 0 },
  );
});

test("empty recommendation state renders its assessment CTA in the dashboard container", () => {
  const container = new Element("div");
  window.EcoTrackSustainabilityOverview.renderRecommendationEmptyState(container, {
    createElement: (name) => new Element(name),
  });
  assert.equal(container.children.length, 2);
  assert.equal(container.children[0].textContent, "No recommendations yet. Complete your Personal Assessment to receive personalized suggestions.");
  assert.equal(container.children[1].name, "a");
  assert.equal(container.children[1].href, "/assessment");
  assert.equal(container.children[1].textContent, "Complete an assessment");
});

test("loads saved recommendations and reloads server status after immediate change", async () => {
  const calls = [];
  let savedStatus = "not_started";
  const recommendation = () => ({
    id: "saved-recommendation-1", code: "led_lighting", title: "Consider LED lighting",
    explanation: "You reported that LED lighting is not currently used.",
    suggested_alternative: "Review frequently used lights.", trigger: "uses_led_lighting=no",
    priority: "low", status: savedStatus, notes: null,
  });
  const container = new Element("div");
  const counts = new Element("p");
  const overview = new Element("section");
  let ready;
  const document = {
    readyState: "loading",
    addEventListener: (_name, callback) => { ready = callback; },
    createElement: (name) => new Element(name),
    getElementById: (id) => id === "overview" ? overview : null,
    querySelector: (selector) => {
      if (selector === 'meta[name="csrf-token"]') return { content: "synthetic-csrf" };
      if (selector === "[data-overview-recommendations]") return container;
      if (selector === "[data-recommendation-progress]") return counts;
      return null;
    },
  };
  const jsonResponse = (body, ok = true) => ({ ok, json: async () => body });
  const contextWindow = {};
  vm.runInNewContext(source, {
    window: contextWindow,
    document,
    AbortController,
    setTimeout,
    clearTimeout,
    crypto: { randomUUID: () => "synthetic-idempotency-key" },
    fetch: async (url, options = {}) => {
      calls.push({ url, options });
      if (url === "/api/v1/sustainability/checkins") return jsonResponse({ checkins: [] });
      if (url === "/api/v1/sustainability/checkins/comparison") return jsonResponse({ status: "not_enough_data", chart_series: {} });
      if (url === "/api/v1/sustainability/recommendations" && !options.method) return jsonResponse({ recommendations: [recommendation()] });
      if (url.includes("/api/v1/sustainability/recommendations/") && options.method === "POST") {
        savedStatus = JSON.parse(options.body).status;
        return jsonResponse({ recommendation: recommendation() });
      }
      return jsonResponse({ detail: "Unexpected test request" }, false);
    },
    Date,
    Math,
    encodeURIComponent,
  }, { filename: "sustainability-overview.js" });

  await ready();
  const descendants = (item) => [item, ...item.children.flatMap(descendants)];
  const nodes = descendants(container);
  assert.ok(nodes.some((item) => item.name === "h3" && item.textContent === "Consider LED lighting"));
  const status = nodes.find((item) => item.name === "select");
  assert.equal(status.value, "not_started");
  assert.deepEqual(status.children.map((item) => item.textContent), ["Pending", "In Progress", "Implemented", "Discontinued"]);
  status.value = "in_progress";
  await status.listeners.change();
  assert.equal(savedStatus, "in_progress");
  assert.equal(status.value, "in_progress");
  assert.equal(counts.textContent, "1 total · 0 pending · 1 in progress · 0 implemented");
  assert.equal(calls.filter((call) => call.url === "/api/v1/sustainability/recommendations" && !call.options.method).length, 2);
  assert.match(descendants(container).map((item) => item.textContent).join(" "), /Status saved and reloaded/);
});

const recommendationFixture = (status = "not_started", id = "recommendation-1") => ({
  id, code: "led_lighting", title: "Consider LED lighting",
  explanation: "You reported that LED lighting is not currently used.",
  suggested_alternative: "Review frequently used lights.", trigger: "uses_led_lighting=no",
  priority: "low", status, notes: null,
});

const runDedicatedRecommendationsPage = async (fetchMock, timer = setTimeout, readyState = "loading") => {
  const container = new Element("div");
  const progress = new Element("p");
  let ready;
  const document = {
    readyState,
    addEventListener: (_name, callback) => { ready = callback; },
    createElement: (name) => new Element(name),
    getElementById: () => null,
    querySelector: (selector) => {
      if (selector === 'meta[name="csrf-token"]') return { content: "synthetic-csrf" };
      if (selector === "[data-overview-recommendations]") return container;
      if (selector === "[data-recommendation-progress]") return progress;
      return null;
    },
  };
  vm.runInNewContext(source, {
    window: {}, document, fetch: fetchMock, AbortController,
    setTimeout: timer, clearTimeout, Date, Math, encodeURIComponent,
  }, { filename: "sustainability-overview.js" });
  if (readyState === "loading") await ready();
  else await new Promise((resolve) => setImmediate(resolve));
  return { container, progress };
};

const response = (body, { ok = true, status = 200 } = {}) => ({ ok, status, json: async () => body });
const descendants = (item) => [item, ...item.children.flatMap(descendants)];

test("dedicated page initializes without dashboard overview and renders every server recommendation", async () => {
  const page = await runDedicatedRecommendationsPage(async () => response({
    recommendations: [recommendationFixture("not_started", "one"), recommendationFixture("implemented", "two")],
  }));
  const nodes = descendants(page.container);
  assert.equal(nodes.filter((item) => item.name === "article").length, 2);
  assert.ok(nodes.some((item) => item.textContent === "Consider LED lighting"));
  assert.equal(page.container.attributes["aria-busy"], undefined);
  assert.equal(page.progress.textContent, "2 total · 1 pending · 0 in progress · 1 implemented");
});

test("initializes the recommendation loader if the script runs after DOMContentLoaded", async () => {
  let calls = 0;
  const page = await runDedicatedRecommendationsPage(async () => {
    calls += 1;
    return response({ recommendations: [recommendationFixture()] });
  }, setTimeout, "complete");
  assert.equal(calls, 1);
  assert.ok(descendants(page.container).some((item) => item.name === "article"));
});

test("empty API response renders the requested empty state and assessment link", async () => {
  const page = await runDedicatedRecommendationsPage(async () => response({ recommendations: [] }));
  const nodes = descendants(page.container);
  assert.ok(nodes.some((item) => item.textContent === "No recommendations yet. Complete your Personal Assessment to receive personalized suggestions."));
  assert.ok(nodes.some((item) => item.name === "a" && item.href === "/assessment"));
});

test("401, 403, 500, and malformed responses leave loading and offer retry", async () => {
  for (const result of [
    response({ detail: "unauthenticated" }, { ok: false, status: 401 }),
    response({ detail: "forbidden" }, { ok: false, status: 403 }),
    response({ detail: "failure" }, { ok: false, status: 500 }),
    response({ recommendations: { malformed: true } }),
    { ok: true, status: 200, json: async () => { throw new Error("invalid JSON"); } },
  ]) {
    const page = await runDedicatedRecommendationsPage(async () => result);
    const nodes = descendants(page.container);
    assert.ok(nodes.some((item) => item.textContent === "Unable to load recommendations. Please try again."));
    assert.ok(nodes.some((item) => item.name === "button" && item.textContent === "Retry"));
    assert.equal(page.container.attributes["aria-busy"], undefined);
  }
});

test("Retry repeats the owner-scoped request and renders the returned recommendations", async () => {
  let calls = 0;
  const page = await runDedicatedRecommendationsPage(async () => {
    calls += 1;
    return calls === 1
      ? response({ detail: "temporary error" }, { ok: false, status: 500 })
      : response({ recommendations: [recommendationFixture()] });
  });
  const retry = descendants(page.container).find((item) => item.name === "button");
  await retry.listeners.click();
  assert.equal(calls, 2);
  assert.ok(descendants(page.container).some((item) => item.name === "article"));
});

test("a stalled API request times out and renders the retryable error state", async () => {
  const page = await runDedicatedRecommendationsPage(
    () => new Promise(() => {}),
    (callback) => { callback(); return 1; },
  );
  assert.ok(descendants(page.container).some((item) => item.textContent === "Unable to load recommendations. Please try again."));
  assert.ok(descendants(page.container).some((item) => item.name === "button" && item.textContent === "Retry"));
});
