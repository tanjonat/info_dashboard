// U.S. inflation and unemployment: latest readings as tiles, history as charts.
// data: {metrics: [{key, label, note, kind: "inflation"|"rate", value, month, prev, prev_month, year_ago, mom, points}]}
import { dayMs, el, fmtMonth, legend, lineChart, seriesColor } from "../util.js";
import { buttonGroup, uiState } from "../tabs.js";
import { periodFrom } from "./sentiment.js";

const PERIODS = [["2Y", 24], ["5Y", 60], ["10Y", 120], ["All", 1200]];
const VIEWS = [{ key: "inflation", label: "Inflation" }, { key: "rate", label: "Unemployment" }];
const month = (m) => fmtMonth(dayMs(`${m}-01`));
const pct = (v) => `${Number(v).toFixed(1)}%`;

/** "▲ 0.2 pts from Oct 2026" between two readings, rounded the way they are shown. */
export function moved(value, prev) {
  const d = Number((Number(value.toFixed(1)) - Number(prev.toFixed(1))).toFixed(1));
  return d === 0 ? "unchanged" : `${d > 0 ? "▲" : "▼"} ${Math.abs(d).toFixed(1)} pts`;
}

function tile(m) {
  return el("div", { class: "stat", title: m.note },
    el("div", { class: "stat-label" }, m.label),
    el("div", { class: "stat-value num" }, pct(m.value)),
    el("div", { class: "small" }, m.prev != null ? `${moved(m.value, m.prev)} from ${month(m.prev_month)}` : ""),
    el("div", { class: "muted small" }, [month(m.month), m.year_ago != null ? `year ago ${pct(m.year_ago)}` : null,
      m.mom != null ? `${m.mom >= 0 ? "+" : "−"}${Math.abs(m.mom).toFixed(1)}% on the month` : null].filter(Boolean).join(" · ")));
}

export function render(body, data, widget) {
  const metrics = data.metrics || [];
  if (!metrics.length) {
    body.append(el("p", { class: "muted" }, "No data."));
    return;
  }
  body.append(el("div", { class: "stats" }, metrics.map(tile)));

  const state = uiState(widget.id);
  const views = VIEWS.filter((v) => metrics.some((m) => m.kind === v.key));
  let view = state.get("view", views[0].key);
  if (!views.some((v) => v.key === view)) view = views[0].key;
  let period = state.get("period", "5Y");
  if (!PERIODS.some(([p]) => p === period)) period = "5Y";
  const area = el("div", { class: "tab-panel", role: "tabpanel" });
  const redraw = () => {
    if (window.Chart) area.querySelectorAll("canvas").forEach((c) => window.Chart.getChart(c)?.destroy());
    area.replaceChildren();
    const series = metrics.filter((m) => m.kind === view)
      .map((m, i) => ({ label: m.label, color: seriesColor(i), points: m.points }));
    const last = series.map((s) => s.points[s.points.length - 1][0]).sort().pop();
    const first = series.map((s) => s.points[0][0]).sort()[0];
    const from = [periodFrom(last, PERIODS.find(([p]) => p === period)[1]), first].sort().pop();
    lineChart(area, series, { yFormat: pct, minMs: dayMs(from), maxMs: dayMs(last), monthly: true });
    area.append(legend(series));
  };
  body.append(el("div", { class: "tab-controls" },
    buttonGroup(views, view, (k) => { view = k; state.set("view", k); redraw(); }, { kind: "tabs", label: "Chart" }),
    buttonGroup(PERIODS.map(([p]) => ({ key: p, label: p })), period,
      (k) => { period = k; state.set("period", k); redraw(); }, { kind: "seg", label: "Period" })), area);
  redraw();
  body.append(el("p", { class: "muted small" },
    "Inflation is the change in prices from a year earlier; core leaves out food and energy. Core PCE is the measure the Fed " +
    "watches most (goal: 2%). U-6 adds part-timers who want full-time work and people who stopped looking. " +
    "October 2025 was never surveyed (government shutdown), so the CPI lines skip October 2025 and October 2026. " +
    "Sources: BLS and BEA, via FRED."));
}
