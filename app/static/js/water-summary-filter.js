(() => {
  const categories = new Set([
    "drinking", "cooking", "bathing", "laundry", "toilet", "cleaning", "gardening", "other",
  ]);

  const decimalParts = (value) => {
    if (typeof value !== "string") return null;
    const match = value.trim().match(/^(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/);
    if (!match) return null;
    let coefficient;
    try { coefficient = BigInt(`${match[1]}${match[2] || ""}`); } catch { return null; }
    let scale = (match[2] || "").length - Number(match[3] || 0);
    if (!Number.isSafeInteger(scale) || Math.abs(scale) > 100) return null;
    if (scale < 0) {
      coefficient *= 10n ** BigInt(-scale);
      scale = 0;
    }
    return { coefficient, scale };
  };

  const formatDecimal = (coefficient, scale) => {
    const digits = coefficient.toString().padStart(scale + 1, "0");
    if (!scale) return digits;
    return `${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
  };

  const filterEntries = (entries, selection) => {
    const { category, periodStart, periodEnd } = selection || {};
    if (!Array.isArray(entries) || !(category === "ALL" || categories.has(category)) ||
        !/^\d{4}-\d{2}-\d{2}$/.test(periodStart || "") ||
        !/^\d{4}-\d{2}-\d{2}$/.test(periodEnd || "") || periodStart > periodEnd) {
      return { status: "invalid_filter" };
    }

    const waterEntries = entries.filter((entry) => entry && entry.module === "water");
    const relevant = waterEntries.filter((entry) => {
      const payload = entry.payload;
      return payload && (category === "ALL" || payload.category === category || payload.category === "ALL") &&
        entry.period_start <= periodEnd && entry.period_end >= periodStart;
    });
    const exact = relevant.filter((entry) => entry.period_start === periodStart && entry.period_end === periodEnd);
    if (relevant.some((entry) => !exact.includes(entry))) return { status: "incompatible_period" };
    if (!exact.length) return { status: "empty" };
    if (exact.some((entry) => entry.payload.category === "ALL") && exact.some((entry) => entry.payload.category !== "ALL")) {
      return { status: "conflict" };
    }
    if (category !== "ALL" && exact.some((entry) => entry.payload.category === "ALL")) return { status: "conflict" };

    const seenIds = new Map();
    const seenCategories = new Set();
    const totals = new Map();
    let periodType = null;
    for (const entry of exact) {
      const payload = entry.payload;
      const amount = decimalParts(payload.quantity);
      if (!entry.id || !(categories.has(payload.category) || payload.category === "ALL") || payload.unit !== "L" || !amount ||
          !["daily", "monthly"].includes(payload.period_type)) {
        return { status: "unavailable" };
      }
      const previous = seenIds.get(entry.id);
      if (previous) {
        if (previous !== `${payload.category}|${payload.quantity}|${payload.unit}|${payload.period_type}`) return { status: "conflict" };
        continue;
      }
      if (seenCategories.has(payload.category) || (periodType && periodType !== payload.period_type)) {
        return { status: "conflict" };
      }
      seenIds.set(entry.id, `${payload.category}|${payload.quantity}|${payload.unit}|${payload.period_type}`);
      seenCategories.add(payload.category);
      periodType = payload.period_type;
      const current = totals.get(payload.category) || { coefficient: 0n, scale: 0 };
      const scale = Math.max(current.scale, amount.scale);
      const sum = current.coefficient * 10n ** BigInt(scale - current.scale) +
        amount.coefficient * 10n ** BigInt(scale - amount.scale);
      totals.set(payload.category, { coefficient: sum, scale });
    }

    let total = { coefficient: 0n, scale: 0 };
    for (const item of totals.values()) {
      const scale = Math.max(total.scale, item.scale);
      total = {
        coefficient: total.coefficient * 10n ** BigInt(scale - total.scale) +
          item.coefficient * 10n ** BigInt(scale - item.scale),
        scale,
      };
    }
    return {
      status: "available",
      total_litres: formatDecimal(total.coefficient, total.scale),
      by_category: Object.fromEntries([...totals.entries()].sort(([a], [b]) => a.localeCompare(b))
        .map(([key, item]) => [key, formatDecimal(item.coefficient, item.scale)])),
      entry_count: seenIds.size,
    };
  };

  window.EcoTrackWaterSummaryFilter = { filterEntries };
})();
