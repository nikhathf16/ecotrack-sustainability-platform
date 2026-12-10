const recommendationCounts = (items) => ({
  total: items.length,
  pending: items.filter((item) => item.status === "not_started").length,
  inProgress: items.filter((item) => item.status === "in_progress").length,
  implemented: items.filter((item) => item.status === "implemented").length,
});

const renderRecommendationEmptyState = (container, documentRef = document) => {
  const message = documentRef.createElement("p");
  message.className = "mb-2";
  message.textContent = "No recommendations yet. Complete your Personal Assessment to receive personalized suggestions.";
  const link = documentRef.createElement("a");
  link.className = "btn btn-quiet mt-2";
  link.href = "/assessment";
  link.textContent = "Complete an assessment";
  container.replaceChildren(message, link);
};

const renderRecommendationErrorState = (container, onRetry, documentRef = document) => {
  const message = documentRef.createElement("p");
  message.className = "form-text";
  message.textContent = "Unable to load recommendations. Please try again.";
  const retry = documentRef.createElement("button");
  retry.type = "button";
  retry.className = "btn btn-quiet";
  retry.textContent = "Retry";
  retry.addEventListener("click", onRetry);
  container.replaceChildren(message, retry);
};

window.EcoTrackSustainabilityOverview = { recommendationCounts, renderRecommendationEmptyState, renderRecommendationErrorState };

const initializeSustainabilityOverview = async () => {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const byId = (id) => document.getElementById(id);
  const overview = byId("overview");
  const recommendationContainer = document.querySelector("[data-overview-recommendations]");
  if (!overview && !recommendationContainer) return;

  const addText = (container, text) => {
    const line = document.createElement("p");
    line.className = "mb-2";
    line.textContent = text;
    container.append(line);
  };
  const createKey = () => crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const requestJson = async (url, options = {}) => {
    const controller = new AbortController();
    let timer;
    const request = fetch(url, { ...options, signal: controller.signal }).then(async (response) => {
      let body;
      try { body = await response.json(); }
      catch { throw new Error("The server returned an invalid response."); }
      if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `Request failed (${response.status}).`);
      return body;
    });
    const timeout = new Promise((_resolve, reject) => {
      timer = setTimeout(() => {
        controller.abort();
        reject(new Error("The request timed out."));
      }, 10000);
    });
    try { return await Promise.race([request, timeout]); }
    finally { clearTimeout(timer); }
  };
  if (overview) try {
    const [checkinsResponse, comparisonResponse] = await Promise.all([
      fetch("/api/v1/sustainability/checkins", { credentials: "same-origin" }),
      fetch("/api/v1/sustainability/checkins/comparison", { credentials: "same-origin" }),
    ]);
    if (!checkinsResponse.ok || !comparisonResponse.ok) throw new Error("Monthly check-ins are temporarily unavailable.");
    const checkins = (await checkinsResponse.json()).checkins;
    const comparison = await comparisonResponse.json();
    const progress = document.querySelector("[data-monthly-progress]");
    if (progress) {
      const currentMonth = new Date();
      const currentStart = `${currentMonth.getFullYear()}-${String(currentMonth.getMonth() + 1).padStart(2, "0")}-01`;
      const saved = checkins.find((item) => item.month_start === currentStart);
      if (saved) {
        const nextMonth = new Date(currentMonth.getFullYear(), currentMonth.getMonth() + 1, 1);
        progress.textContent = `Saved check-in for ${saved.month_start}. Next check-in: ${nextMonth.toLocaleString("en", { month: "long", year: "numeric" })}.`;
      } else progress.textContent = `No check-in saved for ${currentStart.slice(0, 7)} in this account.`;
    }
    const compareTarget = document.querySelector("[data-monthly-comparison]");
    if (compareTarget) {
      compareTarget.replaceChildren();
      if (comparison.status !== "compared") addText(compareTarget, comparison.status === "not_enough_data"
        ? "Save two consecutive check-ins to compare measured activity."
        : "Latest monthly periods are incomparable; no change is inferred.");
      else {
        addText(compareTarget, `Measured activity comparison: ${comparison.previous_month} to ${comparison.current_month}.`);
        for (const [category, result] of Object.entries(comparison.comparisons)) {
          const detail = result.status === "compared"
            ? `${result.direction.replaceAll("_", " ")}: ${result.change} ${result.unit}`
            : result.status.replaceAll("_", " ");
          addText(compareTarget, `${category.replaceAll("_", " ")}: ${detail}.`);
        }
      }
    }
    renderActivityTrends(comparison.chart_series || {});
  } catch (error) {
    const progress = document.querySelector("[data-monthly-progress]");
    if (progress) progress.textContent = "Monthly progress unavailable";
  }

  function renderActivityTrends(chartSeries) {
    const target = document.querySelector("[data-sustainability-trends]");
    if (!target) return;
    target.replaceChildren();
    const labels = { electricity: "Electricity", transportation: "Transportation", water: "Water", waste: "Waste" };
    for (const category of Object.keys(labels)) {
      const measured = chartSeries[category] || [];
      const figure = document.createElement("figure");
      figure.className = "sustainability-trend";
      const caption = document.createElement("figcaption");
      caption.textContent = labels[category];
      figure.append(caption);
      if (measured.length < 2) {
        const note = document.createElement("p");
        note.className = "form-text";
        note.textContent = "At least two consecutive measured months with matching units and activity types are required for a chart.";
        figure.append(note); target.append(figure); continue;
      }
      const values = measured.map((point) => Number(point.quantity));
      if (values.some((value) => !Number.isFinite(value))) {
        const note = document.createElement("p"); note.className = "form-text"; note.textContent = "Saved values could not be charted."; figure.append(note); target.append(figure); continue;
      }
      const max = Math.max(...values, 1);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 300 70"); svg.setAttribute("role", "img");
      svg.setAttribute("aria-label", `${labels[category]} measured monthly activity in ${measured[0].unit}`);
      const polyline = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      const coords = measured.map((point, index) => {
        const x = measured.length === 1 ? 150 : 8 + index * 284 / (measured.length - 1);
        const y = 58 - Number(point.quantity) / max * 48;
        return `${x},${y}`;
      }).join(" ");
      polyline.setAttribute("points", coords); polyline.setAttribute("class", "chart-line"); svg.append(polyline);
      const unit = document.createElement("span"); unit.className = "form-text"; unit.textContent = measured[0].unit;
      const accessibleValues = document.createElement("span"); accessibleValues.className = "visually-hidden";
      accessibleValues.textContent = measured.map((point) => `${point.month}: ${point.quantity} ${point.unit}`).join("; ");
      figure.append(svg, unit, accessibleValues); target.append(figure);
    }
  }

  const container = recommendationContainer;
  if (!container) return;
  const renderRecommendationCounts = (items) => {
    const counts = recommendationCounts(items);
    const progress = document.querySelector("[data-recommendation-progress]");
    if (progress) {
      progress.textContent = `${counts.total} total · ${counts.pending} pending · ${counts.inProgress} in progress · ${counts.implemented} implemented`;
    }
  };
  const isRecommendation = (item) => item &&
    typeof item.id === "string" && typeof item.title === "string" &&
    typeof item.explanation === "string" && typeof item.suggested_alternative === "string" &&
    typeof item.trigger === "string" && typeof item.priority === "string" &&
    ["not_started", "in_progress", "implemented", "discontinued"].includes(item.status);
  const renderLoading = () => {
    container.setAttribute("aria-busy", "true");
    container.textContent = "Loading recommendations…";
    const progress = document.querySelector("[data-recommendation-progress]");
    if (progress) progress.textContent = "Loading saved recommendations…";
  };
  const loadRecommendations = async () => {
    renderLoading();
    try {
    const body = await requestJson("/api/v1/sustainability/recommendations", { credentials: "same-origin" });
    if (!Array.isArray(body.recommendations) || !body.recommendations.every(isRecommendation)) {
      throw new Error("The server returned malformed recommendations.");
    }
    const items = body.recommendations;
    container.removeAttribute("aria-busy");
    container.replaceChildren();
    renderRecommendationCounts(items);
    if (!items.length) {
      renderRecommendationEmptyState(container);
      return;
    }
    const visibleItems = overview ? items.slice(0, 3) : items;
    for (const item of visibleItems) {
      const article = document.createElement("article");
      article.className = "recommendation-item";
      const heading = document.createElement("h3");
      heading.className = "h6";
      heading.textContent = item.title;
      const explanation = document.createElement("p");
      explanation.textContent = `Why this appears: ${item.explanation}`;
      const action = document.createElement("p");
      action.textContent = `Suggested next step: ${item.suggested_alternative}`;
      const trigger = document.createElement("p");
      trigger.className = "form-text";
      const priorityLabel = item.priority.charAt(0).toUpperCase() + item.priority.slice(1);
      trigger.textContent = `Priority: ${priorityLabel}. Expected emissions or financial benefits are not estimated.`;
      const row = document.createElement("div");
      row.className = "recommendation-actions";
      const status = document.createElement("select");
      status.className = "form-select form-control";
      status.setAttribute("aria-label", `Status for ${item.title}`);
      for (const [value, label] of [["not_started", "Pending"], ["in_progress", "In Progress"], ["implemented", "Implemented"], ["discontinued", "Discontinued"]]) {
        const option = document.createElement("option"); option.value = value; option.textContent = label; status.append(option);
      }
      status.value = item.status;
      const notes = document.createElement("textarea");
      notes.className = "form-control"; notes.maxLength = 2000; notes.rows = 2;
      notes.setAttribute("aria-label", `Notes for ${item.title}`); notes.placeholder = "Optional progress notes";
      notes.value = item.notes || "";
      const feedback = document.createElement("span"); feedback.setAttribute("role", "status");
      const saveStatus = async () => {
        status.disabled = true;
        feedback.setAttribute("role", "status");
        feedback.textContent = "Saving status…";
        const payload = { status: status.value, notes: notes.value || null };
        if (status.value === "in_progress" && !item.implementation_start_date) payload.implementation_start_date = new Date().toISOString().slice(0, 10);
        if (status.value === "implemented") {
          payload.implementation_start_date = item.implementation_start_date || new Date().toISOString().slice(0, 10);
          payload.completion_date = item.completion_date || new Date().toISOString().slice(0, 10);
        }
        let saved = false;
        try {
          const body = await requestJson(`/api/v1/sustainability/recommendations/${encodeURIComponent(item.id)}`, {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "Idempotency-Key": createKey() },
            body: JSON.stringify(payload),
          });
          saved = true;
          if (!isRecommendation(body.recommendation)) throw new Error("The saved recommendation response was malformed.");
          Object.assign(item, body.recommendation);
          const refreshed = await requestJson("/api/v1/sustainability/recommendations", { credentials: "same-origin" });
          if (!Array.isArray(refreshed.recommendations) || !refreshed.recommendations.every(isRecommendation)) throw new Error("The refreshed recommendation list was malformed.");
          const latestItems = refreshed.recommendations;
          const latest = latestItems.find((recommendation) => recommendation.id === item.id);
          if (!latest) throw new Error("Saved recommendation was missing from the refreshed list.");
          items.splice(0, items.length, ...latestItems);
          Object.assign(item, latest);
          status.value = item.status;
          renderRecommendationCounts(items);
          feedback.textContent = "Status saved and reloaded.";
        } catch (error) {
          feedback.setAttribute("role", "alert");
          if (saved) {
            status.value = item.status;
            renderRecommendationCounts(items);
            feedback.textContent = `Status was saved, but the latest list could not be reloaded: ${error.message || "Refresh to confirm."}`;
          } else {
            status.value = item.status;
            feedback.textContent = `Status was not saved: ${error.message || "Please try again."}`;
          }
        } finally { status.disabled = false; }
      };
      status.addEventListener("change", saveStatus);
      notes.addEventListener("change", saveStatus);
      row.append(status, feedback);
      article.append(notes);
      article.append(heading, explanation, action, trigger, row);
      container.append(article);
    }
    } catch (error) {
      container.removeAttribute("aria-busy");
      const progress = document.querySelector("[data-recommendation-progress]");
      if (progress) progress.textContent = "Recommendations unavailable.";
      renderRecommendationErrorState(container, () => loadRecommendations());
    }
  };
  await loadRecommendations();

};

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initializeSustainabilityOverview, { once: true });
} else {
  void initializeSustainabilityOverview();
}
