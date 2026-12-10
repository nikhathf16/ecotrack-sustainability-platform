(() => {
  const allowedUnits = new Set(["kWh", "L", "kg", "km", "vehicle_km", "passenger_km"]);
  const attributeFields = new Set([
    "vehicle_type", "fuel_type", "powertrain", "hybrid_classification", "service",
    "charging_included_in_household_electricity",
  ]);

  const makeOption = (value, label) => {
    const item = document.createElement("option");
    item.value = value;
    item.textContent = label;
    return item;
  };
  const optionLabel = (field, value) => field === "vehicle_type"
    ? ({ two_wheeler: "2-wheeler", car: "Car" }[value] || value)
    : value;

  const loadCatalog = async ({ fetchCatalog, initialize, status, error, retry, timeoutMs = 12000 }) => {
    status.textContent = "Loading supported transportation activities…";
    error.hidden = true;
    retry.hidden = true;
    const requestController = new AbortController();
    let timeoutId;
    const timeout = new Promise((resolve, reject) => {
      timeoutId = setTimeout(() => {
        requestController.abort();
        const failure = new Error("Loading transportation choices timed out. Please retry.");
        failure.name = "TimeoutError";
        reject(failure);
      }, timeoutMs);
    });
    const operation = (async () => {
      const response = await fetchCatalog("/api/v1/environmental-activities/catalog", {
        credentials: "same-origin", cache: "no-store", signal: requestController.signal,
      });
      if (!response.ok) throw new Error("Transportation activity definitions are unavailable.");
      initialize(await response.json());
    })();

    try {
      await Promise.race([operation, timeout]);
      status.textContent = "Select an activity to enable its supported measurement fields.";
      return true;
    } catch (failure) {
      const message = failure.name === "TimeoutError"
        ? failure.message
        : failure.name === "AbortError"
          ? "Loading transportation choices timed out. Please retry."
          : `${failure.message || "Transportation activity choices are unavailable."} Please retry.`;
      status.textContent = "Activity choices are not ready.";
      error.textContent = message;
      error.hidden = false;
      retry.hidden = false;
      return false;
    } finally {
      clearTimeout(timeoutId);
    }
  };

  const createController = (controls) => {
    let definitions = [];
    let attributeOptions = {};
    let initialized = false;

    const update = () => {
      const definition = definitions.find((item) => item.code === controls.activity.value);
      const enabled = Boolean(definition);
      const powertrain = controls.root.querySelector('[data-attribute="powertrain"]');
      const selectedPowertrain = powertrain?.value || "";
      const vehicle = controls.root.querySelector('[data-attribute="vehicle_type"]');
      const mileageRequired = Boolean(enabled && definition.code === "transportation.personal_road_vehicle_distance" &&
        ["two_wheeler", "car"].includes(vehicle?.value) && selectedPowertrain === "petrol");
      const mileageWrap = controls.root.querySelector("[data-transport-mileage-wrap]");
      if (mileageWrap && controls.mileage) mileageWrap.hidden = !mileageRequired;
      if (controls.mileage) {
        controls.mileage.disabled = !mileageRequired;
        controls.mileage.required = mileageRequired;
        controls.mileage.max = mileageRequired && vehicle?.value === "car" ? "100" : "";
        if (!mileageRequired) controls.mileage.value = "";
      }
      const mileageLabel = typeof mileageWrap?.querySelector === "function"
        ? mileageWrap.querySelector("[data-transport-mileage-label]") : null;
      if (mileageLabel) mileageLabel.textContent = "Your mileage (km/L)";
      const mileageHelp = typeof mileageWrap?.querySelector === "function"
        ? mileageWrap.querySelector("[data-transport-mileage-help]") : null;
      if (mileageHelp) mileageHelp.textContent = "Required for petrol 2-wheeler or car distance estimates. Enter your own mileage; no default is substituted.";
      const hybridMode = Boolean(enabled && selectedPowertrain === "hybrid" &&
        definition.allowed_attribute_fields.includes("hybrid_classification"));
      controls.quantity.disabled = !enabled;
      controls.unit.disabled = !enabled;
      controls.quality.disabled = !enabled;
      controls.unit.replaceChildren();
      controls.quality.replaceChildren();

      for (const [field, options] of Object.entries(attributeOptions)) {
        const wrapper = controls.root.querySelector(`[data-attribute-wrap="${field}"]`);
        const select = controls.root.querySelector(`[data-attribute="${field}"]`);
        if (!wrapper || !select) throw new Error("Transportation form is missing a catalog attribute control.");
        const previous = select.value;
        const allowed = enabled && definition.allowed_attribute_fields.includes(field) &&
          (field !== "hybrid_classification" || hybridMode);
        wrapper.hidden = !allowed;
        select.replaceChildren(makeOption("", "Select"));
        const choices = field === "service" ? definition?.allowed_services || [] : options;
        for (const value of allowed ? choices : []) select.append(makeOption(value, optionLabel(field, value)));
        select.disabled = !allowed;
        select.required = Boolean(allowed && definition.required_attribute_fields.includes(field));
        select.value = allowed && choices.includes(previous) ? previous : "";
      }

      if (!enabled) return;
      for (const unit of definition.allowed_units) controls.unit.append(makeOption(unit, unit));
      for (const quality of definition.measurement_quality_options) controls.quality.append(makeOption(quality, quality));
      controls.unit.value = definition.allowed_units[0];
      controls.quality.value = definition.measurement_quality_options[0];
      const hybrid = controls.root.querySelector('[data-attribute="hybrid_classification"]');
      if (hybrid) hybrid.required = Boolean(hybridMode && (
        definition.required_attribute_fields.includes("hybrid_classification") ||
        definition.allowed_attribute_fields.includes("hybrid_classification")
      ));
    };

    const initialize = (catalog) => {
      if (!catalog || !Array.isArray(catalog.transportation) || !catalog.transportation.length ||
          !catalog.attribute_options || typeof catalog.attribute_options !== "object") {
        throw new Error("The transportation catalog response is incomplete.");
      }
      if (catalog.transportation.length !== 1 ||
          catalog.transportation[0]?.code !== "transportation.personal_road_vehicle_distance" ||
          !Array.isArray(catalog.attribute_options.vehicle_type) ||
          catalog.attribute_options.vehicle_type.length !== 2 ||
          !["two_wheeler", "car"].every((value) => catalog.attribute_options.vehicle_type.includes(value))) {
        throw new Error("Only personal road vehicle distance for a 2-wheeler or car is supported.");
      }
      const fields = Object.keys(catalog.attribute_options);
      if (fields.some((field) => !attributeFields.has(field) || !Array.isArray(catalog.attribute_options[field]) ||
          !controls.root.querySelector(`[data-attribute-wrap="${field}"]`) ||
          !controls.root.querySelector(`[data-attribute="${field}"]`))) {
        throw new Error("Transportation catalog attributes do not match the form controls.");
      }
      if (catalog.transportation.some((item) => !item || typeof item.code !== "string" ||
          typeof item.display_name !== "string" || !Array.isArray(item.allowed_units) || !item.allowed_units.length ||
          item.allowed_units.some((unit) => !allowedUnits.has(unit)) ||
          !Array.isArray(item.allowed_attribute_fields) || !Array.isArray(item.required_attribute_fields) ||
          !Array.isArray(item.allowed_services) || !Array.isArray(item.measurement_quality_options) ||
          !item.measurement_quality_options.length ||
          item.allowed_attribute_fields.some((field) => !fields.includes(field)) ||
          item.required_attribute_fields.some((field) => !item.allowed_attribute_fields.includes(field)))) {
        throw new Error("Transportation catalog contains an unsupported or incomplete activity definition.");
      }

      definitions = catalog.transportation;
      attributeOptions = catalog.attribute_options;
      controls.activity.replaceChildren(makeOption("", "Select an activity"));
      for (const definition of definitions) controls.activity.append(makeOption(definition.code, definition.display_name));
      controls.activity.value = "";
      if (!initialized) {
        controls.activity.addEventListener("change", update);
        const powertrain = controls.root.querySelector('[data-attribute="powertrain"]');
        powertrain?.addEventListener("change", update);
        const vehicle = controls.root.querySelector('[data-attribute="vehicle_type"]');
        vehicle?.addEventListener("change", update);
        initialized = true;
      }
      update();
    };

    const buildPayload = () => {
      const definition = definitions.find((item) => item.code === controls.activity.value);
      if (!definition) throw new Error("Select a supported transportation activity first.");
      const quantity = controls.quantity.value;
      if (!/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(quantity)) {
        throw new Error("Enter a valid non-negative measured quantity.");
      }
      const attributes = {};
      for (const field of definition.allowed_attribute_fields) {
        if (field === "hybrid_classification" &&
            controls.root.querySelector('[data-attribute="powertrain"]').value !== "hybrid") continue;
        const selected = controls.root.querySelector(`[data-attribute="${field}"]`).value;
        if (selected) attributes[field] = selected;
      }
      const vehicle = controls.root.querySelector('[data-attribute="vehicle_type"]')?.value;
      const powertrain = controls.root.querySelector('[data-attribute="powertrain"]')?.value;
      const mileageRequired = definition.code === "transportation.personal_road_vehicle_distance" &&
        ["two_wheeler", "car"].includes(vehicle) && powertrain === "petrol";
      let mileage = null;
      if (mileageRequired) {
        mileage = controls.mileage?.value || "";
        if (!/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(mileage) || Number(mileage) <= 0 ||
            (vehicle === "car" && Number(mileage) > 100)) {
          throw new Error(vehicle === "car"
            ? "Enter your petrol car's mileage greater than zero and no more than 100 km/L."
            : "Enter user-supplied mileage greater than zero (km/L) for a petrol two-wheeler.");
        }
      }
      const payload = {
        activity_date: controls.date.value,
        answer: {
          activity_code: definition.code,
          answer_status: "provided",
          quantity: { value: quantity, unit: controls.unit.value },
          measurement_quality: controls.quality.value,
          attributes,
        },
      };
      if (mileageRequired) payload.mileage_km_per_litre = mileage;
      return payload;
    };

    return { initialize, update, buildPayload };
  };

  window.EcoTrackTransportationForm = { createController, loadCatalog };
})();
