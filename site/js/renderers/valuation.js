// S&P 500 forward and trailing P/E on one chart.
// data: {report: {date, price_date, forward: {value, avg5, avg10}, trailing: {...}}, estimate: {date, forward, trailing},
//        series: {forward: [[date, v]], trailing: [[date, v]]}, url}
import { dayMs, el, fmtDayY, legend, lineChart, seriesColor } from "../util.js";
import { buttonGroup, uiState } from "../tabs.js";
import { periodFrom } from "./sentiment.js";

const PERIODS = [["1Y", 12], ["3Y", 36], ["5Y", 60], ["10Y", 120]];
const KINDS = [["trailing", "Trailing P/E", "Price ÷ earnings of the past 12 months"],
  ["forward", "Forward P/E", "Price ÷ earnings analysts expect over the next 12 months"]];
const x1 = (v) => Number(v).toFixed(1);

/** "above" / "below" / "at" an average, compared as shown. */
export const versus = (v, avg) => (x1(v) === x1(avg) ? "at" : v > avg ? "above" : "below");

export function render(body, data, widget) {
  const { report, estimate: est, series = {} } = data;
  if (report) {
    body.append(el("div", { class: "stats" }, KINDS.filter(([k]) => report[k]).map(([k, label, what]) => {
      const r = report[k], v = est && est[k] != null ? est[k] : r.value;
      return el("div", { class: "stat", title: what },
        el("div", { class: "stat-label" }, label),
        el("div", { class: "stat-value num" }, x1(v), est ? el("span", { class: "tag" }, "est.") : null),
        r.avg10 != null ? el("div", { class: "small" }, `${versus(v, r.avg10)} its 10-year average of ${x1(r.avg10)}`) : null,
        el("div", { class: "muted small" }, [est ? `${fmtDayY(dayMs(est.date))} close` : null,
          `FactSet ${x1(r.value)} on ${fmtDayY(dayMs(report.price_date))}`,
          r.avg5 != null ? `5-year average ${x1(r.avg5)}` : null].filter(Boolean).join(" · ")));
    })));
  }
  const lines = KINDS.map(([k, label], i) => ({ label, color: seriesColor(i),
    points: [...(series[k] || []), ...(est && est[k] != null ? [[est.date, est[k]]] : [])] })).filter((s) => s.points.length);
  if (!lines.length) {
    body.append(el("p", { class: "muted" }, "No history to chart."));
    return;
  }
  const state = uiState(widget.id);
  let period = state.get("period", "10Y");
  if (!PERIODS.some(([p]) => p === period)) period = "10Y";
  const area = el("div", { class: "tab-panel" });
  const redraw = () => {
    if (window.Chart) area.querySelectorAll("canvas").forEach((c) => window.Chart.getChart(c)?.destroy());
    area.replaceChildren();
    const last = lines.map((s) => s.points[s.points.length - 1][0]).sort().pop();
    const first = lines.map((s) => s.points[0][0]).sort()[0];
    const from = [periodFrom(last, PERIODS.find(([p]) => p === period)[1]), first].sort().pop();
    lineChart(area, lines, { yFormat: x1, minMs: dayMs(from), maxMs: dayMs(last) });
    area.append(legend(lines));
  };
  body.append(el("div", { class: "tab-controls" }, el("span", { class: "muted small" }, "S&P 500, weekly"),
    buttonGroup(PERIODS.map(([p]) => ({ key: p, label: p })), period,
      (k) => { period = k; state.set("period", k); redraw(); }, { kind: "seg", label: "Period" })), area);
  redraw();
  body.append(el("p", { class: "muted small" },
    "From FactSet's weekly ", el("a", { href: data.url, target: "_blank", rel: "noopener noreferrer" }, "Earnings Insight"),
    " report. Values before December 18, 2026 were read off the charts in that report, so they can be off by about 0.2. ",
    est ? "est. = the earnings in the last report at the latest S&P 500 close." : ""));
}
