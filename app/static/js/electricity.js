document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector("[data-electricity-form]");
  if (!form) return;
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const field = (name) => form.elements.namedItem(name);
  const errorBox = form.querySelector("[data-electricity-error]");
  const successBox = form.querySelector("[data-electricity-success]");
  const show = (node, text) => { node.textContent = text; node.hidden = false; };
  let saving = false;

  const preview = form.querySelector("[data-electricity-preview]");
  const previewState = preview?.querySelector("[data-electricity-preview-state]");
  const previewDetails = preview?.querySelector("[data-electricity-preview-details]");
  let previewTimer;
  let previewSequence = 0;
  let previewController;
  const previewLine = (text) => {
    const line = document.createElement("p");
    line.className = "mb-1";
    line.textContent = text;
    previewDetails.append(line);
  };
  const updatePreview = async () => {
    if (!previewState || !previewDetails) return;
    const amount = field("amount").value;
    const periodStart = field("period_start").value;
    const periodEnd = field("period_end").value;
    previewDetails.replaceChildren();
    if (amount === "" || !Number.isFinite(Number(amount)) || Number(amount) < 0) {
      previewState.textContent = "Enter a valid non-negative electricity quantity to preview emissions.";
      return;
    }
    if (!periodStart || !periodEnd) {
      previewState.textContent = "Select both reporting dates to check factor validity.";
      return;
    }
    if (periodEnd < periodStart) {
      previewState.textContent = "Period end must be on or after period start.";
      return;
    }
    const sequence = ++previewSequence;
    previewController?.abort();
    previewController = new AbortController();
    let timedOut = false;
    const timeoutId = setTimeout(() => { timedOut = true; previewController?.abort(); }, 15000);
    previewState.textContent = "Calculating electricity preview…";
    try {
      const response = await fetch("/api/v1/carbon/preview/electricity", {
        method: "POST", credentials: "same-origin", signal: previewController.signal,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ amount, period_start: periodStart, period_end: periodEnd }),
      });
      const body = await response.json();
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : "Preview inputs are invalid.";
        throw new Error(detail);
      }
      if (sequence !== previewSequence) return;
      if (body.calculation_status !== "calculated" || body.emissions_kg_co2 === null) {
        previewState.textContent = "Emissions unavailable for this period.";
        previewLine(`Reason: ${String(body.calculation_reason || "no_factor_valid_for_period").replaceAll("_", " ")}.`);
        return;
      }
      previewState.textContent = `Preview for ${body.period_start} to ${body.period_end}: ${body.emissions_kg_co2} kg CO2.`;
      if (body.factor) {
        previewLine(`Factor: ${body.factor.value} kg CO2/kWh · ${body.factor.source_name} · ${body.factor.version}`);
        previewLine(`Valid ${body.factor.valid_from} to ${body.factor.valid_to}.`);
      }
    } catch (error) {
      if (sequence !== previewSequence) return;
      previewState.textContent = timedOut ? "Electricity preview timed out. Change an input to retry."
        : error.name === "AbortError" ? "Electricity preview was canceled. Change an input to retry."
          : error.message || "Electricity preview could not be calculated. Please retry by changing a field.";
    } finally {
      clearTimeout(timeoutId);
    }
  };
  const schedulePreview = () => {
    clearTimeout(previewTimer);
    ++previewSequence;
    previewController?.abort();
    previewState && (previewState.textContent = "Waiting for input…");
    previewTimer = setTimeout(updatePreview, 300);
  };
  for (const name of ["amount", "period_start", "period_end"]) {
    field(name).addEventListener("input", schedulePreview);
    field(name).addEventListener("change", schedulePreview);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (saving) return;
    errorBox.hidden = true;
    successBox.hidden = true;
    if (!form.reportValidity()) return;
    if (field("period_end").value < field("period_start").value) {
      show(errorBox, "Period end must be on or after period start.");
      return;
    }
    const button = form.querySelector('button[type="submit"]');
    saving = true;
    button.disabled = true;
    try {
      const response = await fetch("/api/v1/carbon/assessments", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({
          period_start: field("period_start").value,
          period_end: field("period_end").value,
          activities: [{ domain: "home_energy", activity_key: "grid_electricity_kwh", amount: field("amount").value, unit: "kWh" }],
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Assessment could not be saved. Check the fields and try again.");
      const result = document.querySelector("[data-electricity-result]");
      const activity = body.domain_results?.home_energy?.activities?.find((item) => item.activity_key === "grid_electricity_kwh");
      document.querySelector("[data-electricity-result-emissions]").textContent = activity?.status === "calculated"
        ? `${activity.emissions_kg_co2} kg CO2` : "Electricity emissions unavailable for this period.";
      document.querySelector("[data-electricity-result-coverage]").textContent = `Saved for ${body.period_start} to ${body.period_end}. Coverage: ${body.coverage_status}. This is not a complete footprint.`;
      document.querySelector("[data-electricity-result-source]").textContent = activity?.factor
        ? `Factor source: ${activity.factor.source_name}; ${activity.factor.version}; valid ${activity.factor.valid_from} to ${activity.factor.valid_to}.`
        : "No period-valid factor was applied.";
      result.hidden = false;
      show(successBox, "Assessment saved. Its calculation and factor snapshot are preserved in history.");
      form.reset();
      schedulePreview();
    } catch (error) {
      show(errorBox, error.message || "Assessment could not be saved.");
    } finally {
      saving = false;
      button.disabled = false;
    }
  });
});
