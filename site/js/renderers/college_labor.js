// Recent college graduates' job market by major (New York Fed).
// data: {majors: [{name, unemployment, underemployment, wage_early, wage_mid, grad_degree, rank}], overall, featured:
//        [{name, highlight}], majors_year, trends: {unemployment: {group: [[date, v]]}, underemployment: {...}}, release, url}
import { dayMs, el, legend, lineChart, seriesColor, cssVar } from "../util.js";
import { buttonGroup, uiState } from "../tabs.js";
import { periodFrom } from "./sentiment.js";

const PERIODS = [["5Y", 60], ["10Y", 120], ["20Y", 240], ["All", 1200]];
const COLS = [["unemployment", "Unemployed"], ["underemployment", "Underemployed"], ["wage_early", "Pay, age 22–27"],
  ["wage_mid", "Pay, age 35–45"]];
const GROUPS = ["Recent graduates", "College graduates", "Young workers", "All workers"];   // fixed colors
const pct = (v) => (v == null ? "—" : `${Number(v).toFixed(1)}%`);
const pay = (v) => (v == null ? "—" : `$${Math.round(v / 1000)}k`);
const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"}`;

/** Rows to show: featured majors in config order (or every major), sorted by a column when one is picked. */
export function pickRows(data, all, sort) {
  const by = new Map((data.majors || []).map((m) => [m.name, m]));
  const rows = all ? [...by.values()] : (data.featured || []).map((f) => by.get(f.name)).filter(Boolean);
  if (!sort) return rows;
  const v = (m) => (m[sort] == null ? -Infinity : m[sort]);
  return [...rows].sort((a, b) => v(b) - v(a));
}

function meter(v, max, color) {
  return el("span", { class: "meter" }, el("span", { class: "meter-fill",
    style: { width: `${Math.max(1, Math.min(100, (v / max) * 100))}%`, background: color } }));
}

function headline(data) {
  const names = (data.featured || []).filter((f) => f.highlight).map((f) => f.name);
  const o = data.overall || {};
  return names.map((n) => (data.majors || []).find((m) => m.name === n)).filter(Boolean).map((m) => el("div", {},
    el("div", { class: "stat-label" }, `${m.name} · recent graduates, ${data.majors_year || "latest"}`),
    el("div", { class: "stats" },
      el("div", { class: "stat" }, el("div", { class: "stat-label" }, "Unemployed"),
        el("div", { class: "stat-value num" }, pct(m.unemployment)),
        el("div", { class: "muted small" }, `${m.rank === 1 ? "highest" : `${ordinal(m.rank)} highest`} of ${data.majors.length} majors · all majors ${pct(o.unemployment)}`)),
      el("div", { class: "stat" }, el("div", { class: "stat-label" }, "Underemployed"),
        el("div", { class: "stat-value num" }, pct(m.underemployment)),
        el("div", { class: "muted small" }, `in a job that doesn't need a degree · all majors ${pct(o.underemployment)}`)),
      el("div", { class: "stat" }, el("div", { class: "stat-label" }, "Median pay, age 22–27"),
        el("div", { class: "stat-value num" }, pay(m.wage_early)),
        el("div", { class: "muted small" }, `all majors ${pay(o.wage_early)}`)),
      el("div", { class: "stat" }, el("div", { class: "stat-label" }, "Median pay, age 35–45"),
        el("div", { class: "stat-value num" }, pay(m.wage_mid)),
        el("div", { class: "muted small" }, `all majors ${pay(o.wage_mid)}`)))));
}

function table(data, state, redraw) {
  const all = state.get("all", false) === true, saved = state.get("sort", null);
  const sort = COLS.some(([k]) => k === saved) ? saved : null;
  const rows = pickRows(data, all, sort);
  const marked = new Set((data.featured || []).filter((f) => f.highlight).map((f) => f.name));
  const maxU = Math.max(10, ...data.majors.map((m) => m.unemployment || 0));
  const bars = { unemployment: [maxU, cssVar("--series-1")], underemployment: [100, cssVar("--series-2")] };
  const row = (m, cls) => el("tr", { class: cls },
    el("td", { class: "l" }, m.name),
    COLS.map(([k]) => el("td", { class: "num" }, k.startsWith("wage") ? pay(m[k]) : pct(m[k]),
      bars[k] && m[k] != null ? meter(m[k], ...bars[k]) : null)));
  const th = ([k, label]) => {
    const b = el("button", { type: "button", class: "th-sort", title: `Sort by ${label.toLowerCase()}`,
      "aria-pressed": String(sort === k) }, `${label}${sort === k ? " ▼" : ""}`);
    b.addEventListener("click", () => { state.set("sort", sort === k ? null : k); redraw(); });
    return el("th", {}, b);
  };
  const more = el("button", { type: "button", class: "ev-more" }, all ? "Show main majors only" : `Show all ${data.majors.length} majors`);
  more.addEventListener("click", () => { state.set("all", !all); redraw(); });
  return [el("div", { class: "table-wrap majors" }, el("table", { class: "quotes" },
    el("thead", {}, el("tr", {}, el("th", { class: "l" }, "Major"), COLS.map(th))),
    el("tbody", {}, data.overall ? row({ ...data.overall, name: "All majors" }, "major-all") : null,
      rows.map((m) => row(m, marked.has(m.name) ? "major-mark" : ""))))), more];
}

export function render(body, data, widget) {
  const trends = data.trends || {};
  const has = (k) => Object.values(trends[k] || {}).some((p) => p.length);
  const views = [(data.majors || []).length ? { key: "majors", label: "By major" } : null,
    has("unemployment") ? { key: "unemployment", label: "Unemployment trend" } : null,
    has("underemployment") ? { key: "underemployment", label: "Underemployment trend" } : null].filter(Boolean);
  if (!views.length) {
    body.append(el("p", { class: "muted" }, "No data."));
    return;
  }
  body.append(...headline(data));
  const state = uiState(widget.id);
  let view = state.get("view", views[0].key);
  if (!views.some((v) => v.key === view)) view = views[0].key;
  let period = state.get("period", "10Y");
  if (!PERIODS.some(([p]) => p === period)) period = "10Y";

  const area = el("div", { class: "tab-panel", role: "tabpanel" });
  const seg = buttonGroup(PERIODS.map(([p]) => ({ key: p, label: p })), period,
    (k) => { period = k; state.set("period", k); redraw(); }, { kind: "seg", label: "Period" });
  function redraw() {
    if (window.Chart) area.querySelectorAll("canvas").forEach((c) => window.Chart.getChart(c)?.destroy());
    area.replaceChildren();
    seg.style.visibility = view === "majors" ? "hidden" : "";
    if (view === "majors") {
      area.append(...table(data, state, redraw));
      return;
    }
    const lines = Object.entries(trends[view]).filter(([, p]) => p.length)
      .map(([name, points]) => ({ label: name, color: seriesColor(Math.max(0, GROUPS.indexOf(name))), points, i: GROUPS.indexOf(name) }))
      .sort((a, b) => a.i - b.i);
    const last = lines.map((s) => s.points[s.points.length - 1][0]).sort().pop();
    const first = lines.map((s) => s.points[0][0]).sort()[0];
    const from = [periodFrom(last, PERIODS.find(([p]) => p === period)[1]), first].sort().pop();
    lineChart(area, lines, { yFormat: pct, minMs: dayMs(from), maxMs: dayMs(last), monthly: true });
    area.append(legend(lines));
  }
  body.append(el("div", { class: "tab-controls" },
    buttonGroup(views, view, (k) => { view = k; state.set("view", k); redraw(); }, { kind: "tabs", label: "View" }), seg), area);
  redraw();

  body.append(el("p", { class: "muted small" },
    "Recent graduates are 22–27 with at least a bachelor's degree; underemployed means working in a job that typically doesn't " +
    "need one. Pay is for full-time workers with only a bachelor's. ",
    data.majors_year ? `The by-major figures are for ${data.majors_year} and are updated each February; ` : "",
    "the trends are quarterly and not split by major. There is no data science major in this survey: the closest are " +
    "Business Analytics and Information Systems. Source: ",
    el("a", { href: data.url, target: "_blank", rel: "noopener noreferrer" }, "Federal Reserve Bank of New York"),
    data.release ? ` (${data.release}).` : "."));
}
