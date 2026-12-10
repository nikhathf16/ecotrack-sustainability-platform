const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.join(__dirname, "../..");
const source = fs.readFileSync(path.join(root, "app/static/js/chat.js"), "utf8");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.textContent = "";
    this.scrollHeight = 0;
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  append(...elements) { this.children.push(...elements); }
  replaceChildren(...elements) { this.children = elements; }
  remove() { this.removed = true; }
  querySelector(selector) {
    return selector === ".chat-empty"
      ? this.children.find((child) => child.className === "chat-empty") || null
      : null;
  }
  get text() {
    return [this.textContent, ...this.children.filter((child) => !child.removed).map((child) => child.text || child.textContent || "")].join(" ");
  }
}

const jsonResponse = (body, ok = true) => ({ ok, json: async () => body });

function createChat(fetchImpl) {
  const widget = new Element();
  const nodes = new Map();
  for (const selector of [
    "[data-chat-messages]", "[data-chat-form]", "[data-chat-input]",
    "[data-chat-send]", "[data-chat-clear]", "[data-chat-error]",
    "[data-chat-disclosure]", "[data-chat-privacy]",
  ]) nodes.set(selector, new Element());
  widget.dataset = {};
  widget.querySelector = (selector) => nodes.get(selector);
  const document = {
    ready: null,
    addEventListener(name, callback) { if (name === "DOMContentLoaded") this.ready = callback; },
    querySelector(selector) {
      if (selector === '[data-chat-widget]') return widget;
      if (selector === 'meta[name="csrf-token"]') return { content: "csrf-test" };
      return null;
    },
    createElement: () => new Element(),
  };
  vm.runInNewContext(source, { document, fetch: fetchImpl, window: { confirm: () => false } });
  document.ready();
  return { widget, nodes };
}

test("chat shows a small mock indicator, hides the repeated prefix, and supports Enter/Shift+Enter", async () => {
  const calls = [];
  const { nodes } = createChat(async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/history")) return jsonResponse({ mode: "mock", data: [{ role: "assistant", content: "[Development mock - not AI-generated] Saved electricity: 250 kWh." }] });
    return jsonResponse({ data: {
      mode: "mock",
      user_message: { role: "user", content: "Summarize my electricity" },
      assistant_message: { role: "assistant", content: "[Development mock - not AI-generated] You recorded 250 kWh." },
    } });
  });
  await new Promise((resolve) => setTimeout(resolve, 0));

  const messages = nodes.get("[data-chat-messages]");
  const input = nodes.get("[data-chat-input]");
  const send = nodes.get("[data-chat-send]");
  const indicator = nodes.get("[data-chat-disclosure]");
  const privacy = nodes.get("[data-chat-privacy]");
  assert.equal(indicator.textContent, "Development mock");
  assert.equal(privacy.hidden, true);
  assert.equal(privacy.textContent, "");
  assert.equal(messages.children[0].textContent, "Saved electricity: 250 kWh.");
  assert.doesNotMatch(messages.text, /Development mock - not AI-generated/);

  let prevented = false;
  input.value = "Summarize my electricity";
  input.listeners.keydown({ key: "Enter", shiftKey: true, isComposing: false, preventDefault() { prevented = true; } });
  assert.equal(prevented, false);
  assert.equal(calls.length, 1);

  let submitPromise;
  nodes.get("[data-chat-form]").requestSubmit = () => {
    submitPromise = nodes.get("[data-chat-form]").listeners.submit({ preventDefault() {} });
  };
  input.listeners.keydown({ key: "Enter", shiftKey: false, isComposing: false, preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  await submitPromise;
  assert.equal(calls.length, 2);
  assert.equal(JSON.parse(calls[1].options.body).content, "Summarize my electricity");
  assert.equal(send.textContent, "Send");
  assert.equal(send.disabled, false);
  assert.match(messages.text, /You recorded 250 kWh\./);
  assert.doesNotMatch(messages.text, /Development mock - not AI-generated/);
});

test("chat rejects blank input and prevents duplicate in-flight sends", async () => {
  const calls = [];
  let finishPost;
  const { nodes } = createChat((url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/history")) return Promise.resolve(jsonResponse({ mode: "mock", data: [] }));
    return new Promise((resolve) => { finishPost = () => resolve(jsonResponse({ data: {
      mode: "mock", user_message: { role: "user", content: "Hi" },
      assistant_message: { role: "assistant", content: "[Development mock - not AI-generated] Hello" },
    } })); });
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const form = nodes.get("[data-chat-form]");
  const input = nodes.get("[data-chat-input]");
  const send = nodes.get("[data-chat-send]");
  const submitPromises = [];
  form.requestSubmit = () => { submitPromises.push(form.listeners.submit({ preventDefault() {} })); };
  input.value = "   ";
  await form.listeners.submit({ preventDefault() {} });
  assert.equal(nodes.get("[data-chat-error]").textContent, "Enter a message before sending.");
  assert.equal(calls.length, 1);

  input.value = "Hi";
  form.requestSubmit();
  form.requestSubmit();
  assert.equal(calls.length, 2);
  assert.equal(send.disabled, true);
  assert.equal(input.disabled, true);
  finishPost();
  await Promise.all(submitPromises);
  assert.equal(send.disabled, false);
  assert.equal(input.disabled, false);
});

test("configured provider and fallback modes show accurate privacy disclosure", async () => {
  for (const mode of ["openai_compatible", "mock_fallback"]) {
    const { nodes } = createChat(async () => jsonResponse({ mode, data: [] }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    const indicator = nodes.get("[data-chat-disclosure]");
    const privacy = nodes.get("[data-chat-privacy]");
    assert.equal(indicator.textContent, mode === "mock_fallback" ? "Local mock fallback" : "Configured AI provider");
    assert.equal(privacy.hidden, false);
    assert.match(privacy.textContent, /saved activity summaries, recommendations, monthly check-in progress and recent chat messages are sent to that provider/);
  }
});
