(() => {
  const categories = [
    { key: "electricity", title: "Electricity consumption" },
    { key: "water", title: "Water consumption" },
    { key: "waste", title: "Waste generated" },
  ];
  const monthNames = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const svgNamespace = "http://www.w3.org/2000/svg";
  const createSvgElement = (name, className, text) => {
    const element = document.createElementNS(svgNamespace, name);
    if (className) element.setAttribute("class", className);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const addText = (svg, x, y, value, className, anchor) => {
    const text = createSvgElement("text", className, value);
    text.setAttribute("x", String(x));
    text.setAttribute("y", String(y));
    if (anchor) text.setAttribute("text-anchor", anchor);
    svg.append(text);
    return text;
  };
  const monthLabel = (month) => {
    const match = /^(\d{4})-(\d{2})$/.exec(String(month));
    if (!match) return null;
    const monthNumber = Number(match[2]);
    return monthNumber >= 1 && monthNumber <= 12 ? `${monthNames[monthNumber - 1]} ${match[1]}` : null;
  };
  const nextMonth = (month) => {
    const match = /^(\d{4})-(\d{2})$/.exec(String(month));
    if (!match) return null;
    const year = Number(match[1]), monthNumber = Number(match[2]);
    if (monthNumber < 1 || monthNumber > 12) return null;
    return monthNumber === 12
      ? `${year + 1}-01`
      : `${year}-${String(monthNumber + 1).padStart(2, "0")}`;
  };
  const validSeries = (points) => {
    if (!Array.isArray(points) || points.length < 2) return false;
    const unit = points[0]?.unit;
    return typeof unit === "string" && unit.length > 0 && points.every((point, index) => {
      const value = Number(point?.quantity);
      return monthLabel(point?.month) !== null && point?.unit === unit &&
        typeof point?.quantity === "string" && point.quantity.trim() !== "" &&
        Number.isFinite(value) && value >= 0 &&
        (index === 0 || (nextMonth(points[index - 1].month) === point.month &&
          (point.activity_code ?? "") === (points[0].activity_code ?? "")));
    });
  };
  const appendUnavailable = (card, message) => {
    const note = document.createElement("p");
    note.className = "form-text";
    note.textContent = message;
    card.append(note);
  };
  const renderLineChart = (card, definition, points) => {
    if (!validSeries(points)) {
      appendUnavailable(card, "Two or more consecutive compatible measured months are required for a chart.");
      return;
    }
    const values = points.map((point) => Number(point.quantity));
    const minValue = Math.min(...values);
    const maxValue = Math.max(...values);
    const spread = maxValue - minValue;
    const padding = spread === 0 ? Math.max(Math.abs(maxValue) * 0.1, 1) : spread * 0.12;
    const lower = Math.max(0, minValue - padding);
    const upper = maxValue + padding || 1;
    const left = 74, right = 548, top = 26, bottom = 204;
    const plotWidth = right - left, plotHeight = bottom - top;
    const svg = document.createElementNS(svgNamespace, "svg");
    svg.setAttribute("viewBox", "0 0 580 264");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `${definition.title}, measured quantity in ${points[0].unit}: ${points.map((point) => `${monthLabel(point.month)} ${point.quantity} ${point.unit}`).join("; ")}`);

    for (let tick = 0; tick <= 4; tick += 1) {
      const y = top + plotHeight * tick / 4;
      const value = upper - (upper - lower) * tick / 4;
      const line = createSvgElement("line", "chart-grid-line");
      line.setAttribute("x1", String(left)); line.setAttribute("x2", String(right));
      line.setAttribute("y1", String(y)); line.setAttribute("y2", String(y));
      svg.append(line);
      addText(svg, left - 8, y + 4, Number(value.toPrecision(4)).toString(), "chart-axis-label", "end");
    }
    const axis = createSvgElement("line", "chart-grid-line");
    axis.setAttribute("x1", String(left)); axis.setAttribute("x2", String(left));
    axis.setAttribute("y1", String(top)); axis.setAttribute("y2", String(bottom));
    svg.append(axis);
    addText(svg, (left + right) / 2, 258, "Reporting month", "chart-axis-label", "middle");
    const axisTitle = addText(svg, 15, (top + bottom) / 2, `Measured quantity (${points[0].unit})`, "chart-axis-label", "middle");
    axisTitle.setAttribute("transform", `rotate(-90 15 ${(top + bottom) / 2})`);

    const coordinates = points.map((point, index) => {
      const x = points.length === 1 ? (left + right) / 2 : left + plotWidth * index / (points.length - 1);
      const y = bottom - (Number(point.quantity) - lower) / (upper - lower) * plotHeight;
      return { x, y, point };
    });
    const line = createSvgElement("polyline", "chart-line");
    line.setAttribute("points", coordinates.map(({ x, y }) => `${x},${y}`).join(" "));
    svg.append(line);
    coordinates.forEach(({ x, y, point }, index) => {
      const circle = createSvgElement("circle", "chart-point");
      circle.setAttribute("cx", String(x)); circle.setAttribute("cy", String(y)); circle.setAttribute("r", "5");
      svg.append(circle);
      addText(svg, x, y - 10, point.quantity, "chart-axis-label", index === 0 ? "start" : index === points.length - 1 ? "end" : "middle");
      addText(svg, x, bottom + 22, monthLabel(point.month), "chart-axis-label", index === 0 ? "start" : index === points.length - 1 ? "end" : "middle");
    });
    const chartContainer = document.createElement("div");
    chartContainer.className = "chart-container";
    chartContainer.append(svg);
    card.append(chartContainer);
  };

  const render = (container, comparison) => {
    if (!container) return;
    container.replaceChildren();
    const chartSeries = comparison && comparison.chart_series && typeof comparison.chart_series === "object" ? comparison.chart_series : {};
    categories.forEach((definition) => {
      const card = document.createElement("article");
      card.className = "ecotrack-card card-panel chart-card monthly-activity-chart";
      const heading = document.createElement("h3");
      heading.className = "h5";
      heading.textContent = definition.title;
      card.append(heading);
      renderLineChart(card, definition, chartSeries[definition.key]);
      container.append(card);
    });
    const transportation = document.createElement("p");
    transportation.className = "form-text monthly-transport-note";
    const transportStatus = comparison?.comparisons?.transportation?.status;
    transportation.textContent = transportStatus === "incomparable"
      ? "Transportation: incomparable because the saved measurements use different units or activity types; no conversion is inferred."
      : "Transportation: no comparable chart is available for the saved measurements.";
    container.append(transportation);
  };

  globalThis.EcoTrackMonthlyCharts = { render };
})();
