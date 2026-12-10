document.addEventListener("htmx:configRequest", (event) => {
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  if (csrfToken) {
    event.detail.headers["X-CSRF-Token"] = csrfToken;
  }
});

document.addEventListener("DOMContentLoaded", () => {
  const dashboard = document.querySelector("[data-dashboard]");
  if (!dashboard) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  const form = dashboard.querySelector("[data-assessment-form]");
  const submitButton = dashboard.querySelector("[data-assessment-submit]");
  const submitLabel = dashboard.querySelector("[data-submit-label]");
  let assessments = [];
  let submitting = false;

  const parseResponse = async (response) => {
    let body;
    try {
      body = await response.json();
    } catch {
      throw new Error("EcoTrack returned an unreadable response. Please try again.");
    }
    if (!response.ok) {
      const detail = body.detail;
      if (typeof detail === "string") throw new Error(detail);
      if (Array.isArray(detail) && detail.length) {
        throw new Error(detail.map((item) => item.msg || "Invalid input").join(". "));
      }
      throw new Error("The request could not be completed.");
    }
    return body;
  };

  const formatNumber = (value, maximumFractionDigits = 6) => {
    if (value === null || value === undefined || value === "") return "--";
    const number = Number(value);
    if (!Number.isFinite(number)) return "--";
    return number.toLocaleString("en-IN", { maximumFractionDigits });
  };

  const formatPeriod = (assessment) => {
    if (!assessment) return "--";
    return `${assessment.period_start} to ${assessment.period_end}`;
  };

  const electricityData = (assessment) => {
    const home = assessment?.domain_results?.home_energy;
    const activity = home?.activities?.find((item) => item.activity_key === "grid_electricity_kwh");
    const personalAnswer = assessment?.answers?.electricity;
    return {
      activity,
      home,
      emissions: activity?.status === "calculated" ? activity.emissions_kg_co2 : null,
      consumption: activity?.amount ?? (personalAnswer?.status === "provided" ? personalAnswer.quantity : null),
    };
  };

  const factorData = (assessment) => electricityData(assessment).activity?.factor || null;

  const setSummary = (assessment) => {
    const status = dashboard.querySelector("[data-summary-status]");
    const emissions = dashboard.querySelector("[data-summary-emissions]");
    const consumption = dashboard.querySelector("[data-summary-consumption]");
    const period = dashboard.querySelector("[data-summary-period]");
    const factor = dashboard.querySelector("[data-summary-factor]");
    const source = dashboard.querySelector("[data-summary-source]");
    if (!assessment) {
      status.textContent = "No assessments";
      emissions.textContent = "--";
      consumption.textContent = "No saved assessment";
      period.textContent = "--";
      factor.textContent = "--";
      source.textContent = "--";
      renderPersonalCategoryResults(null);
      return;
    }
    const electricity = electricityData(assessment);
    const factorInfo = factorData(assessment);
    status.textContent = assessment.coverage_status === "complete" ? "Complete coverage" : assessment.answers ? "Partial personal assessment" : "Electricity only";
    emissions.textContent = electricity.emissions === null ? "Unavailable" : formatNumber(electricity.emissions);
    consumption.textContent = electricity.consumption === null ? "Unavailable" : `${formatNumber(electricity.consumption, 4)} kWh`;
    period.textContent = formatPeriod(assessment);
    if (factorInfo) {
      factor.textContent = `${formatNumber(factorInfo.value, 9)} kg CO2/kWh (${factorInfo.reference_period || "--"})`;
      source.textContent = factorInfo.source_name || "--";
    } else {
      factor.textContent = "Unavailable - factor not applicable";
      source.textContent = "Verified CEA factor not applied";
    }
    renderPersonalCategoryResults(assessment);
  };

  const renderPersonalCategoryResults = (assessment) => {
    const target = dashboard.querySelector("[data-personal-category-results]");
    if (!target) return;
    target.replaceChildren();
    const addLine = (text, className = "mb-1") => {
      const line = document.createElement("p");
      line.className = className;
      line.textContent = text;
      target.append(line);
    };
    if (!assessment?.answers) {
      addLine("No personal four-category assessment is available in the latest saved record.", "form-text");
      addLine("Complete four-category footprint: unavailable.", "form-text");
      return;
    }
    const domains = assessment.domain_results || {};
    const answers = assessment.answers || {};
    const unitLabel = (unit) => ({ kgCO2: "kg CO2", kgCO2e: "kg CO2e" }[unit] || unit || "unit unavailable");
    const reasonLabel = (reason) => String(reason || "").replaceAll("_", " ");
    const activity = (domain) => Array.isArray(domain?.activities) ? domain.activities[0] || {} : {};
    const addFactorSource = (label, factor) => {
      const source = factor?.source_name || factor?.water_source_name;
      if (!source) return;
      const version = factor.source_version || factor.version;
      addLine(`${label} source: ${source}${version ? ` (${version})` : ""}.`, "form-text");
    };
    const measured = (name) => {
      const answer = answers[name] || {};
      if (answer.status !== "provided" || answer.quantity === null || answer.quantity === undefined) {
        return `${name[0].toUpperCase()}${name.slice(1)} activity: ${String(answer.status || "unknown").replaceAll("_", " ")}.`;
      }
      return `${name[0].toUpperCase()}${name.slice(1)} activity: ${answer.quantity} ${answer.unit || ""} (${String(answer.status).replaceAll("_", " ")}).`;
    };
    for (const category of ["electricity", "transportation", "water", "waste"]) addLine(measured(category));

    const transport = domains.transport || {};
    const transportActivity = activity(transport);
    if (["estimated", "calculated"].includes(transport.status) && transport.emissions !== null && transport.emissions !== undefined) {
      addLine(`${transport.status === "estimated" ? "Estimated" : "Calculated"} transportation emissions: ${transport.emissions} ${unitLabel(transport.emissions_unit)}.`);
      if (transportActivity.estimated_fuel_litres !== null && transportActivity.estimated_fuel_litres !== undefined) {
        addLine(`Estimated fuel use: ${transportActivity.estimated_fuel_litres} L from saved distance and user-supplied mileage; not measured fuel use.`, "form-text");
      }
    } else addLine(`Transportation emissions: ${transport.status === "unknown" ? "Unknown" : "Unavailable"}${transport.reason ? ` — ${reasonLabel(transport.reason)}` : ""}.`);
    addFactorSource("Transportation factor", transportActivity.factor);

    const water = domains.water || {};
    const waterActivity = activity(water);
    const waterFactor = waterActivity.factor;
    const waterProxy = waterActivity.water_energy_proxy_kwh !== null && waterActivity.water_energy_proxy_kwh !== undefined;
    if (["estimated", "calculated"].includes(water.status) && water.emissions !== null && water.emissions !== undefined) {
      addLine(`${waterProxy ? "Estimated water emissions (historical proxy)" : `${water.status[0].toUpperCase()}${water.status.slice(1)} water emissions`}: ${water.emissions} ${unitLabel(water.emissions_unit)}.`);
      if (waterProxy) addLine(`Historical proxy energy: ${waterActivity.water_energy_proxy_kwh} kWh; not a current supplier-specific water factor.`, "form-text");
    } else addLine(`Water emissions: ${water.status === "unknown" ? "Unknown" : "Unavailable"}${water.reason ? ` — ${reasonLabel(water.reason)}` : ""}.`);
    addFactorSource("Water proxy benchmark", waterFactor);
    addFactorSource("Water proxy grid factor", waterFactor?.grid_factor);

    const waste = domains.waste || {};
    if (["estimated", "calculated"].includes(waste.status) && waste.emissions !== null && waste.emissions !== undefined) {
      addLine(`${waste.status === "estimated" ? "Estimated" : "Calculated"} waste emissions: ${waste.emissions} ${unitLabel(waste.emissions_unit)}.`);
    } else addLine(`Waste emissions: ${waste.status === "unknown" ? "Unknown" : "Unavailable"}${waste.reason ? ` — ${reasonLabel(waste.reason)}` : ""}.`);
    addFactorSource("Waste method", activity(waste).factor);

    addFactorSource("Electricity factor", activity(domains.home_energy).factor);

    const calculation = assessment.calculation_summary || {};
    const complete = calculation.complete_four_category_total || {};
    if (complete.status === "calculated" && complete.value !== null && complete.value !== undefined) {
      addLine(`Complete four-category total: ${complete.value} kg CO2e.`, "mb-1 fw-semibold");
    } else {
      addLine("Complete four-category total: unavailable.", "mb-1 fw-semibold");
      if (complete.excluded_categories?.length) addLine(`Not included: ${complete.excluded_categories.map((item) => `${item.category} (${reasonLabel(item.reason)})`).join("; ")}.`, "form-text");
    }
    const partial = calculation.combined_emissions_summary || {};
    if (partial.status === "partial" && partial.value !== null && partial.value !== undefined) {
      addLine(`Compatible partial subtotal: ${partial.value} ${unitLabel(partial.unit)}; included ${partial.included_categories?.join(", ") || "saved compatible categories"}.`, "mb-1");
      if (partial.excluded_categories?.length) addLine(`Excluded from partial subtotal: ${partial.excluded_categories.map((item) => `${item.category} (${reasonLabel(item.reason)})`).join("; ")}.`, "form-text");
    } else addLine("Compatible partial subtotal: unavailable.", "form-text");
  };

  const showAssessmentError = (message) => {
    const box = dashboard.querySelector("[data-assessment-error]");
    box.textContent = message;
    box.hidden = false;
  };

  const clearAssessmentError = () => {
    const box = dashboard.querySelector("[data-assessment-error]");
    box.textContent = "";
    box.hidden = true;
  };

  const validateForm = () => {
    const amount = dashboard.querySelector("[data-consumption]");
    const start = dashboard.querySelector("[data-period-start]");
    const end = dashboard.querySelector("[data-period-end]");
    let valid = true;
    const setError = (input, errorElement, message) => {
      input.classList.toggle("is-invalid", Boolean(message));
      errorElement.textContent = message || "";
      if (message) valid = false;
    };
    const amountNumber = Number(amount.value);
    setError(amount, dashboard.querySelector("[data-consumption-error]"),
      amount.value === "" ? "Enter electricity consumption in kWh." :
      !Number.isFinite(amountNumber) || amountNumber < 0 ? "Consumption must be zero or a positive number." : "");
    setError(start, dashboard.querySelector("[data-period-start-error]"), start.value ? "" : "Choose a period start date.");
    setError(end, dashboard.querySelector("[data-period-end-error]"),
      !end.value ? "Choose a period end date." :
      start.value && end.value < start.value ? "Period end must be on or after period start." : "");
    return valid;
  };

  const renderDetail = (assessment) => {
    const electricity = electricityData(assessment);
    const factor = factorData(assessment);
    const content = dashboard.querySelector("[data-dialog-content]");
    content.innerHTML = "";
    const grid = document.createElement("dl");
    grid.className = "detail-grid";
    const items = [
      ["Reporting period", formatPeriod(assessment)],
      ["Electricity", electricity.consumption === null ? "Unavailable" : `${formatNumber(electricity.consumption, 4)} kWh`],
      ["Electricity emissions", electricity.emissions === null ? "Unavailable" : `${formatNumber(electricity.emissions)} kg CO2`],
      ["Coverage", assessment.coverage_status],
      ["Emission factor", factor ? `${formatNumber(factor.value, 9)} kg CO2/kWh` : "Not applicable"],
      ["Factor source", factor?.source_name || "Unavailable"],
      ["Financial year", factor?.reference_period || "Unavailable"],
      ["Created", new Date(assessment.created_at).toLocaleString("en-IN")],
    ];
    items.forEach(([label, value]) => {
      const item = document.createElement("div");
      const term = document.createElement("dt");
      const detail = document.createElement("dd");
      term.textContent = label;
      detail.textContent = value;
      item.append(term, detail);
      grid.append(item);
    });
    content.append(grid);
  };

  const openDetail = async (assessmentId) => {
    try {
      const response = await fetch(`/api/v1/carbon/assessments/${assessmentId}`, { credentials: "same-origin" });
      const assessment = await parseResponse(response);
      renderDetail(assessment);
      const dialog = dashboard.querySelector("[data-assessment-dialog]");
      if (typeof dialog.showModal === "function") dialog.showModal();
    } catch (error) {
      showAssessmentError(error.message);
    }
  };

  const renderHistory = (rows) => {
    const table = dashboard.querySelector("[data-history-table]");
    const body = dashboard.querySelector("[data-history-body]");
    const loading = dashboard.querySelector("[data-history-loading]");
    const empty = dashboard.querySelector("[data-history-empty]");
    loading.hidden = true;
    body.replaceChildren();
    if (!rows.length) {
      table.hidden = true;
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    table.hidden = false;
    rows.forEach((assessment) => {
      const electricity = electricityData(assessment);
      const row = document.createElement("tr");
      const period = document.createElement("td");
      const consumption = document.createElement("td");
      const emissions = document.createElement("td");
      const coverage = document.createElement("td");
      const actionCell = document.createElement("td");
      const action = document.createElement("button");
      period.textContent = formatPeriod(assessment);
      consumption.textContent = electricity.consumption === null ? "Unavailable" : `${formatNumber(electricity.consumption, 4)} kWh`;
      emissions.textContent = electricity.emissions === null ? "Unavailable" : `${formatNumber(electricity.emissions)} kg CO2`;
      coverage.textContent = assessment.coverage_status === "complete" ? "Complete" : "Electricity only";
      action.type = "button";
      action.className = "btn btn-outline-light btn-sm table-action";
      action.textContent = "View details";
      action.addEventListener("click", () => openDetail(assessment.id));
      actionCell.append(action);
      row.append(period, consumption, emissions, coverage, actionCell);
      body.append(row);
    });
  };

  const renderChart = (container, rows, mode) => {
    container.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement("div");
      empty.className = "chart-empty";
      empty.textContent = "No assessment data is available yet.";
      container.append(empty);
      return;
    }
    // Assessment history is append-only, so intentional resubmissions can
    // produce several snapshots for one reporting period. Use only the latest
    // saved snapshot per period for trend points; keep every row in history.
    const latestByPeriod = new Map();
    rows.forEach((assessment) => {
      const key = `${assessment.period_start || ""}|${assessment.period_end || ""}`;
      const existing = latestByPeriod.get(key);
      const created = Date.parse(assessment.created_at || "") || 0;
      const existingCreated = existing ? Date.parse(existing.created_at || "") || 0 : -1;
      if (!existing || created > existingCreated) latestByPeriod.set(key, assessment);
    });
    const chartRows = [...latestByPeriod.values()].map((assessment) => {
      const data = electricityData(assessment);
      return {
        label: assessment.period_start,
        value: mode === "emissions" ? data.emissions : data.consumption,
      };
    }).filter((item) => item.value !== null && Number.isFinite(Number(item.value)))
      .sort((left, right) => left.label.localeCompare(right.label));
    if (!chartRows.length) {
      const empty = document.createElement("div");
      empty.className = "chart-empty";
      empty.textContent = "No calculated data is available for this chart.";
      container.append(empty);
      return;
    }
    const width = 560;
    const height = 220;
    const left = 58;
    const right = 16;
    const top = 18;
    const bottom = 42;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const maxValue = Math.max(...chartRows.map((item) => Number(item.value)), 1);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", mode === "emissions" ? "Electricity emissions by assessment period" : "Electricity consumption by assessment period");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    for (let index = 0; index <= 4; index += 1) {
      const y = top + (plotHeight * index / 4);
      const value = maxValue * (1 - index / 4);
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("x1", left);
      line.setAttribute("x2", width - right);
      line.setAttribute("y1", y);
      line.setAttribute("y2", y);
      line.setAttribute("class", "chart-grid-line");
      svg.append(line);
      const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("x", left - 8);
      label.setAttribute("y", y + 4);
      label.setAttribute("text-anchor", "end");
      label.setAttribute("class", "chart-axis-label");
      label.textContent = formatNumber(value, 2);
      svg.append(label);
    }
    const denominator = Math.max(chartRows.length - 1, 1);
    const points = chartRows.map((item, index) => {
      const x = chartRows.length === 1 ? left + plotWidth / 2 : left + (plotWidth * index / denominator);
      const y = top + plotHeight - (Number(item.value) / maxValue * plotHeight);
      return { x, y, item };
    });
    if (chartRows.length === 1) {
      const barWidth = 36;
      const bar = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      bar.setAttribute("x", points[0].x - barWidth / 2);
      bar.setAttribute("y", points[0].y);
      bar.setAttribute("width", barWidth);
      bar.setAttribute("height", top + plotHeight - points[0].y);
      bar.setAttribute("class", "chart-bar");
      bar.setAttribute("rx", "4");
      svg.append(bar);
    } else {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      line.setAttribute("points", points.map((point) => `${point.x},${point.y}`).join(" "));
      line.setAttribute("class", "chart-line");
      svg.append(line);
    }
    points.forEach((point) => {
      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("cx", point.x);
      circle.setAttribute("cy", point.y);
      circle.setAttribute("r", "5");
      circle.setAttribute("class", "chart-point");
      svg.append(circle);
      const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("x", point.x);
      label.setAttribute("y", height - 14);
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("class", "chart-axis-label");
      label.textContent = point.item.label;
      svg.append(label);
    });
    container.append(svg);
  };

  const loadDashboard = async () => {
    const historyLoading = dashboard.querySelector("[data-history-loading]");
    historyLoading.hidden = false;
    try {
      const [summaryResponse, historyResponse, personalResponse] = await Promise.all([
        fetch("/api/v1/carbon/summary", { credentials: "same-origin" }),
        fetch("/api/v1/carbon/assessments", { credentials: "same-origin" }),
        fetch("/api/v1/sustainability/assessments/latest", { credentials: "same-origin" }),
      ]);
      const summary = await parseResponse(summaryResponse);
      assessments = await parseResponse(historyResponse);
      let latest = summary.latest_assessment;
      if (personalResponse.ok) {
        const personal = (await personalResponse.json()).assessment;
        // Match the Results page: a saved personal assessment takes precedence
        // over a later Carbon API v1 electricity-only record. The Carbon API
        // record remains the fallback for accounts without a personal one.
        if (personal) latest = personal;
      }
      setSummary(latest);
      renderHistory(assessments);
      renderChart(dashboard.querySelector("[data-emissions-chart]"), assessments, "emissions");
      renderChart(dashboard.querySelector("[data-consumption-chart]"), assessments, "consumption");
    } catch (error) {
      historyLoading.hidden = true;
      const historyError = dashboard.querySelector("[data-history-error]");
      historyError.textContent = error.message;
      historyError.hidden = false;
      setSummary(null);
    }
  };

  if (form) form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submitting) return;
    clearAssessmentError();
    dashboard.querySelector("[data-assessment-success]").hidden = true;
    if (!validateForm()) return;
    const amount = dashboard.querySelector("[data-consumption]").value;
    const payload = {
      period_start: dashboard.querySelector("[data-period-start]").value,
      period_end: dashboard.querySelector("[data-period-end]").value,
      activities: [{
        domain: "home_energy",
        activity_key: "grid_electricity_kwh",
        amount,
        unit: "kWh",
      }],
    };
    submitting = true;
    submitButton.disabled = true;
    submitLabel.textContent = "Calculating...";
    try {
      const response = await fetch("/api/v1/carbon/assessments", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify(payload),
      });
      const assessment = await parseResponse(response);
      const electricity = electricityData(assessment);
      const factor = factorData(assessment);
      const success = dashboard.querySelector("[data-assessment-success]");
      success.textContent = electricity.emissions === null
        ? "Assessment saved, but the verified electricity factor was not applicable to this period."
        : "Assessment saved successfully.";
      success.hidden = false;
      const panel = dashboard.querySelector("[data-result-panel]");
      panel.hidden = false;
      dashboard.querySelector("[data-result-emissions]").textContent =
        electricity.emissions === null ? "Unavailable" : formatNumber(electricity.emissions);
      dashboard.querySelector("[data-result-consumption]").textContent =
        electricity.consumption === null ? "" : `Electricity: ${formatNumber(electricity.consumption, 4)} kWh`;
      dashboard.querySelector("[data-result-period]").textContent = `Reporting period: ${formatPeriod(assessment)}`;
      dashboard.querySelector("[data-result-factor]").textContent =
        factor ? `Factor: ${formatNumber(factor.value, 9)} kg CO2/kWh` : "Factor: unavailable";
      dashboard.querySelector("[data-result-source]").textContent =
        factor ? `Source: ${factor.source_name}; ${factor.reference_period}` : "";
      await loadDashboard();
    } catch (error) {
      showAssessmentError(error.message);
    } finally {
      submitting = false;
      submitButton.disabled = false;
      submitLabel.textContent = "Calculate and save assessment";
    }
  });

  dashboard.querySelector("[data-history-refresh]")?.addEventListener("click", loadDashboard);
  dashboard.querySelector("[data-dialog-close]")?.addEventListener("click", () => {
    dashboard.querySelector("[data-assessment-dialog]").close();
  });

  loadDashboard();
});
