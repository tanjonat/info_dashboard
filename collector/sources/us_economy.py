"""U.S. inflation and unemployment: CPI, core CPI, core PCE, the unemployment rate and U-6, monthly.

Source: FRED (St. Louis Fed), which republishes the official BLS and BEA releases. If FRED can't be reached,
the BLS series come straight from the BLS API (no key; core PCE then keeps its last value).

Inflation is the 12-month % change. For the CPI it uses the index before seasonal adjustment, as the BLS
headline does; the month-over-month change uses the seasonally adjusted one. Months a release skipped
(October 2025: government shutdown) stay empty, and so does the 12-month change that needs them.

options:
  since: 2000-01          # start of the charts
"""
from __future__ import annotations

import csv
import io

from ..core import CollectError, Context, attempt, http_get
from . import source

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BLS = "https://api.bls.gov/publicAPI/v2/timeseries/data/{id}"
# FRED id -> BLS id (None: not a BLS series)
SERIES = {"CPIAUCNS": "CUUR0000SA0", "CPILFENS": "CUUR0000SA0L1E", "CPIAUCSL": "CUSR0000SA0",
          "CPILFESL": "CUSR0000SA0L1E", "PCEPILFE": None, "UNRATE": "LNS14000000", "U6RATE": "LNS13327709"}
# key, label, note, kind, index for the 12-month change (or the rate itself), index for the monthly change
METRICS = [
    ("cpi", "CPI inflation", "All consumer prices", "inflation", "CPIAUCNS", "CPIAUCSL"),
    ("core_cpi", "Core CPI", "Without food and energy", "inflation", "CPILFENS", "CPILFESL"),
    ("core_pce", "Core PCE", "The Fed's preferred core measure; its goal is 2%", "inflation", "PCEPILFE", "PCEPILFE"),
    ("unemployment", "Unemployment", "Share of the labor force looking for work (U-3)", "rate", "UNRATE", None),
    ("u6", "Underemployment (U-6)", "Plus part-timers who want full-time work and people who stopped looking",
     "rate", "U6RATE", None),
]


def parse_fred(text: str) -> dict[str, dict[str, float]]:
    """-> {'CPIAUCNS': {'2026-11': 336.04, ...}}; blank months are left out."""
    rows = csv.DictReader(io.StringIO(text))
    if "observation_date" not in (rows.fieldnames or []):
        raise CollectError("unexpected FRED response")
    out: dict[str, dict[str, float]] = {k: {} for k in rows.fieldnames if k != "observation_date"}
    for row in rows:
        for k in out:
            try:
                out[k][row["observation_date"][:7]] = float(row[k])
            except (TypeError, ValueError):
                continue
    return out


def parse_bls(data: dict) -> dict[str, float]:
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise CollectError(f"BLS: {'; '.join(data.get('message') or []) or data.get('status')}")
    out = {}
    for p in data["Results"]["series"][0]["data"]:
        if p["period"].startswith("M") and p["period"] != "M13":
            try:
                out[f"{p['year']}-{p['period'][1:]}"] = float(p["value"])
            except ValueError:                     # "-": not published
                continue
    return out


def _shift(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    k = y * 12 + m - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def change(index: dict[str, float], months: int) -> dict[str, float]:
    """% change over n months, for every month where both ends exist."""
    return {m: round((v / index[_shift(m, -months)] - 1) * 100, 2)
            for m, v in sorted(index.items()) if index.get(_shift(m, -months))}


@source("us_economy", view="us_economy")
def collect(ctx: Context) -> dict:
    since = str(ctx.options.get("since", "2000-01"))[:7]
    hist = ctx.history()
    got = attempt(ctx, "FRED", lambda: parse_fred(http_get(FRED, params={"id": ",".join(SERIES)}, timeout=60).text))
    if not got:
        got = {}
        for fred_id, bls_id in SERIES.items():
            if bls_id:
                r = attempt(ctx, f"BLS {bls_id}", lambda b=bls_id: parse_bls(http_get(BLS.format(id=b)).json()))
                if r:
                    got[fred_id] = r
    if not got:
        raise CollectError("; ".join(ctx.warnings))
    keep_from = _shift(since, -13)
    for name, pts in got.items():
        if name in SERIES:
            for m, v in pts.items():
                if m >= keep_from:
                    hist.upsert(f"{m}-01", name, v)

    metrics = []
    for key, label, note, kind, base, monthly in METRICS:
        raw = {d[:7]: v for d, v in hist.series(base)}
        vals = change(raw, 12) if kind == "inflation" else raw
        pts = [[f"{m}-01", v] for m, v in sorted(vals.items()) if m >= since]
        if not pts:
            ctx.warn(f"{label}: no data")
            continue
        month = pts[-1][0][:7]
        mom = change({d[:7]: v for d, v in hist.series(monthly)}, 1).get(month) if monthly else None
        metrics.append({
            "key": key, "label": label, "note": note, "kind": kind, "value": pts[-1][1], "month": month,
            "prev": pts[-2][1] if len(pts) > 1 else None, "prev_month": pts[-2][0][:7] if len(pts) > 1 else None,
            "year_ago": vals.get(_shift(month, -12)), "mom": mom, "points": pts})
    if not metrics:
        raise CollectError("no data")
    return {"metrics": metrics}
